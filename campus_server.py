import argparse
from datetime import date, datetime, timedelta, timezone
import json
import hashlib
import os
import re
import secrets
import sqlite3
from init_db import install_seed
import time
import webbrowser
from pathlib import Path

from flask import Flask, abort, g, jsonify, make_response, render_template, request
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.serving import make_server
from campus_config import load_config
from campus_logging import configure_logging

ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)
app.config.update(load_config(ROOT))
configure_logging(app)
COOKIE = app.config["COOKIE_NAME"]
LIFETIME = app.config["SESSION_LIFETIME"]


def database():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"], timeout=app.config["DB_TIMEOUT"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_database(error):
    if "db" in g:
        g.db.close()


def initialize():
    database().executescript("""
        CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
            password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student');
        CREATE TABLE IF NOT EXISTS forum_threads(
            id INTEGER PRIMARY KEY AUTOINCREMENT,author INTEGER NOT NULL REFERENCES accounts(id),
            title TEXT NOT NULL,body TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS forum_replies(
            id INTEGER PRIMARY KEY AUTOINCREMENT,thread INTEGER NOT NULL REFERENCES forum_threads(id),
            author INTEGER NOT NULL REFERENCES accounts(id),body TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS forum_replies_thread ON forum_replies(thread,id);
        CREATE TABLE IF NOT EXISTS activity(
            id INTEGER PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id),
            action TEXT NOT NULL, occurred INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS activity_account_time ON activity(account,occurred);
        CREATE TABLE IF NOT EXISTS planners(
            account INTEGER PRIMARY KEY REFERENCES accounts(id), term TEXT NOT NULL,
            items TEXT NOT NULL, revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS teams(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT NOT NULL,
            capacity INTEGER NOT NULL, owner INTEGER NOT NULL REFERENCES accounts(id));
        CREATE TABLE IF NOT EXISTS dishes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, canteen INTEGER NOT NULL, board TEXT NOT NULL,
            name TEXT NOT NULL, shop TEXT NOT NULL, owner INTEGER NOT NULL REFERENCES accounts(id));
        CREATE TABLE IF NOT EXISTS dish_entries(
            id INTEGER PRIMARY KEY, dish INTEGER NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
            account INTEGER NOT NULL REFERENCES accounts(id),score INTEGER NOT NULL,
            tag TEXT NOT NULL,photo TEXT NOT NULL,text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS dish_reactions(
            dish INTEGER NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
            account INTEGER NOT NULL REFERENCES accounts(id),kind TEXT NOT NULL,PRIMARY KEY(dish,account,kind));
        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES accounts(id),
            title TEXT NOT NULL, description TEXT NOT NULL, price REAL NOT NULL,
            category TEXT NOT NULL, photo TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '在售',
            created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS product_messages(
            id INTEGER PRIMARY KEY, product INTEGER NOT NULL REFERENCES products(id),
            buyer INTEGER NOT NULL REFERENCES accounts(id), sender INTEGER NOT NULL REFERENCES accounts(id),
            body TEXT NOT NULL, sent INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS product_messages_thread ON product_messages(product,buyer,id);
        CREATE TABLE IF NOT EXISTS team_posts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, team INTEGER REFERENCES teams(id) ON DELETE CASCADE,
            account INTEGER REFERENCES accounts(id), text TEXT NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS members(
            team INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
            account INTEGER NOT NULL REFERENCES accounts(id), PRIMARY KEY(team,account));
        CREATE TABLE IF NOT EXISTS study_days(
            team INTEGER, account INTEGER, day TEXT, minutes INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(team,account,day),
            FOREIGN KEY(team,account) REFERENCES members(team,account) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS focus_sessions(
            account INTEGER PRIMARY KEY, team INTEGER NOT NULL, ends INTEGER NOT NULL,
            minutes INTEGER NOT NULL, session_key TEXT UNIQUE NOT NULL,
            FOREIGN KEY(team,account) REFERENCES members(team,account) ON DELETE CASCADE);
    """)

    columns = {row["name"] for row in database().execute("PRAGMA table_info(teams)")}
    with database() as db:
        if "kind" not in columns:
            db.execute("ALTER TABLE teams ADD COLUMN kind TEXT NOT NULL DEFAULT '日常学习'")
        if "tags" not in columns:
            db.execute("ALTER TABLE teams ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
        db.execute("BEGIN IMMEDIATE")
        account_columns = {row["name"] for row in db.execute("PRAGMA table_info(accounts)")}
        if "identity" not in account_columns:
            db.execute("ALTER TABLE accounts ADD COLUMN identity TEXT")
        if "avatar" not in account_columns:
            db.execute("ALTER TABLE accounts ADD COLUMN avatar TEXT NOT NULL DEFAULT ''")
        if "admission_year" not in account_columns:
            db.execute("ALTER TABLE accounts ADD COLUMN admission_year INTEGER")
        for table in ("forum_threads","forum_replies"):
            columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            if "image" not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN image TEXT NOT NULL DEFAULT ''")


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account():
    return database().execute("""SELECT a.id,a.name,a.role,a.identity,a.admission_year,a.avatar FROM accounts a JOIN sessions s
        ON a.id=s.account WHERE token=? AND expires>?""",
        (token_hash(request.cookies.get(COOKIE, "")), int(time.time()))).fetchone()


def require_account():
    user = account()
    if user is None:
        abort(401, "请先登录")
    return user


def payload():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "请提交有效表单")
    return body


def value(body, key, maximum):
    text = body.get(key)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= maximum:
        abort(400, "请检查输入的内容和长度")
    return text.strip()


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
def error_response(error):
    return jsonify(error=error.description), error.code


@app.errorhandler(413)
def upload_too_large(error):
    return jsonify(error="提交内容过大，请压缩图片后重试"), 413


@app.errorhandler(500)
def internal_error(error):
    # Flask records the exception traceback before invoking this handler.
    return jsonify(error="服务器暂时无法处理请求，请稍后重试"), 500


@app.before_request
def check_origin():
    g.request_started = time.perf_counter()
    g.request_id = secrets.token_hex(8)
    if request.path in ("/api/planner","/api/avatar","/api/forum") or request.path.startswith(("/api/products","/api/canteens","/api/forum/")):
        request.max_content_length = app.config["IMAGE_MAX_BYTES"]
    if request.method not in ("HEAD", "GET", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403, "请从本站提交")
        if not request.is_json:
            abort(400, "需要 JSON 表单")


@app.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    request_id = getattr(g, "request_id", "unknown")
    response.headers["X-Request-ID"] = request_id
    elapsed = (time.perf_counter() - getattr(g, "request_started", time.perf_counter())) * 1000
    level = 40 if response.status_code >= 500 else 30 if response.status_code >= 400 else 20
    # Log route templates, never query strings, bodies, passwords or session tokens.
    route = str(request.url_rule) if request.url_rule else "unmatched"
    app.logger.log(level, "request=%s method=%s route=%s status=%s duration_ms=%.1f",
                   request_id, request.method, route, response.status_code, elapsed)
    return response


def record_activity(account_id, action, timestamp=None):
    database().execute("INSERT INTO activity(account,action,occurred) VALUES(?,?,?)",
                       (account_id,action,int(time.time()) if timestamp is None else timestamp))


@app.get("/admin")
def admin_console():
    viewer = account()
    if not viewer or viewer["role"] != "admin":
        return render_template("admin.html", authorized=False), 403 if viewer else 401
    db = database()
    tab = "events" if request.args.get("tab") == "events" else "users"
    query = request.args.get("q", "").strip()[:64]
    page = min(1000000,max(1,request.args.get("page",1,type=int)))
    size = 25
    where = " WHERE instr(a.number,?)>0 OR instr(a.name,?)>0"
    if tab == "events":
        source = " FROM activity e JOIN accounts a ON a.id=e.account"
        columns = "a.number,a.name,e.action,e.occurred"
        order = " ORDER BY e.occurred DESC,e.id DESC"
    else:
        source = " FROM accounts a"
        columns = """a.number,a.name,a.role,
            (SELECT min(occurred) FROM activity WHERE account=a.id AND action='注册') AS registered,
            (SELECT max(occurred) FROM activity WHERE account=a.id) AS recent"""
        order = " ORDER BY a.id DESC"
    count = db.execute("SELECT count(*)"+source+where,(query,query)).fetchone()[0]
    pages = max(1,(count+size-1)//size)
    page = min(page,pages)
    rows = db.execute("SELECT "+columns+source+where+order+" LIMIT ? OFFSET ?",
                      (query,query,size,(page-1)*size)).fetchall()
    def display_time(stamp):
        return datetime.fromtimestamp(stamp,CAMPUS_ZONE).strftime("%Y-%m-%d %H:%M:%S") if stamp else "暂无记录"
    return render_template("admin.html",authorized=True,tab=tab,q=query,rows=rows,
                           count=count,page=page,pages=pages,display_time=display_time)


@app.get("/")
@app.get("/campus.html")
def home():
    html = (ROOT / "campus.html").read_text(encoding="utf-8")
    return html.replace("const connected = false", "const connected = true", 1)


@app.post("/api/<action>")
def authenticate(action):
    if action not in ("register", "login", "logout"):
        abort(404)
    db = database()
    body = payload()
    response = make_response(jsonify(ok=True))
    old = token_hash(request.cookies.get(COOKIE, ""))
    with db:
        if action == "logout":
            current = account()
            if current:
                record_activity(current["id"],"退出登录")
            db.execute("DELETE FROM sessions WHERE token=?", (old,))
            response.delete_cookie(COOKIE)
            return response
        number = value(body, "number", 20)
        password = body.get("password")
        if not re.fullmatch(r"[0-9]{4,20}", number) or not isinstance(password,str) or not 6 <= len(password) <= 64:
            abort(400, "学号需为 4 至 20 位数字，密码需为 6 至 64 位")
        if action == "register":
            identity = body.get("identity")
            year = body.get("admission_year")
            if identity not in ("本科生","研究生","博士生"):
                abort(400,"请选择身份")
            if type(year) is not int or not 1900 <= year <= date.today().year:
                abort(400,"请输入有效的四位入学年份")
            try:
                user_id = db.execute("""INSERT INTO accounts(number,name,password,identity,admission_year)
                    VALUES(?,?,?,?,?)""",(number,value(body,"name",12),generate_password_hash(password),identity,year)).lastrowid
            except sqlite3.IntegrityError:
                abort(409, "该学号已注册")
        else:
            user = db.execute("SELECT id,password FROM accounts WHERE number=?", (number,)).fetchone()
            if not user or not check_password_hash(user["password"], password):
                abort(401, "学号或密码错误")
            user_id = user["id"]
        record_activity(user_id,"注册" if action=="register" else "登录")
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE token=? OR expires<=?", (old, int(time.time())))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",(token_hash(token), user_id, int(time.time())+LIFETIME))
        response.set_cookie(COOKIE,token,max_age=LIFETIME,httponly=True,samesite="Lax",secure=request.is_secure)
    return response


@app.post("/api/avatar")
def change_avatar():
    user = require_account()
    image = payload().get("image")
    if not isinstance(image,str) or len(image)>140000 or not re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}",image):
        abort(400,"请选择有效的头像图片")
    with database() as db:
        db.execute("UPDATE accounts SET avatar=? WHERE id=?",(image,user["id"]))
    return jsonify(ok=True)


def forum_image(body):
    image = body.get("image","")
    if not isinstance(image,str) or len(image)>400000 or (image and not re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}",image)):
        abort(400,"请选择有效的图片")
    return image


def forum_page():
    return max(1,min(1000000,request.args.get("page",1,type=int)))


@app.route("/api/forum", methods=["GET","POST"])
def forum():
    db = database()
    if request.method == "POST":
        user = require_account()
        body = payload()
        with db:
            thread = db.execute("INSERT INTO forum_threads(author,title,body,created,image) VALUES(?,?,?,?,?)",
                (user["id"],value(body,"title",80),value(body,"text",2000),int(time.time()),forum_image(body))).lastrowid
            record_activity(user["id"],"发布校园讨论")
        return jsonify(id=thread),201
    page = forum_page()
    rows = db.execute("""SELECT t.id,t.title,t.created,a.name,
        (SELECT count(*) FROM forum_replies r WHERE r.thread=t.id) AS replies
        FROM forum_threads t JOIN accounts a ON a.id=t.author
        ORDER BY t.id DESC LIMIT 31 OFFSET ?""",((page-1)*30,)).fetchall()
    return jsonify(threads=[dict(row) for row in rows[:30]],more=len(rows)>30)


@app.route("/api/forum/<int:thread_id>", methods=["GET","POST"])
def forum_thread(thread_id):
    db = database()
    thread = db.execute("""SELECT t.id,t.title,t.body,t.created,t.author,t.image,a.name FROM forum_threads t
        JOIN accounts a ON a.id=t.author WHERE t.id=?""",(thread_id,)).fetchone()
    if not thread:
        abort(404,"帖子不存在")
    if request.method == "POST":
        user = require_account()
        body = payload()
        with db:
            db.execute("INSERT INTO forum_replies(thread,author,body,created,image) VALUES(?,?,?,?,?)",
                       (thread_id,user["id"],value(body,"text",1000),int(time.time()),forum_image(body)))
            record_activity(user["id"],"回复校园讨论")
        return jsonify(ok=True),201
    count = db.execute("SELECT count(*) FROM forum_replies WHERE thread=?",(thread_id,)).fetchone()[0]
    expanded = request.args.get("all") == "1"
    size = 30 if expanded else 3
    page = forum_page() if expanded else 1
    replies = db.execute("""SELECT r.id,r.body,r.created,r.image,r.author,a.name FROM forum_replies r
        JOIN accounts a ON a.id=r.author WHERE r.thread=? ORDER BY r.id DESC LIMIT ? OFFSET ?""",
        (thread_id,size,(page-1)*size)).fetchall()
    return jsonify(thread=dict(thread),replies=[dict(row) for row in replies],count=count,more=page*size<count)


@app.post("/api/forum/<int:thread_id>/edit")
@app.post("/api/forum/<int:thread_id>/replies/<int:reply_id>/edit")
def edit_forum_post(thread_id,reply_id=None):
    user = require_account()
    body = payload()
    db = database()
    with db:
        if reply_id is None:
            result = db.execute("""UPDATE forum_threads SET title=?,body=?,image=?
                WHERE id=? AND author=?""",
                (value(body,"title",80),value(body,"text",2000),forum_image(body),thread_id,user["id"]))
        else:
            result = db.execute("""UPDATE forum_replies SET body=?,image=?
                WHERE id=? AND thread=? AND author=?""",
                (value(body,"text",1000),forum_image(body),reply_id,thread_id,user["id"]))
        if result.rowcount != 1:
            abort(403,"仅作者可编辑这条内容")
        record_activity(user["id"],"编辑校园讨论" if reply_id is None else "编辑讨论回复")
    return jsonify(ok=True)


@app.get("/api/state")
def state():
    db = database()
    user = account()
    teams = {r["id"]:dict(r, members=[]) for r in db.execute("SELECT * FROM teams ORDER BY id DESC")}
    for r in db.execute("SELECT team,count(*) AS n FROM team_posts GROUP BY team"):
        if r["team"] in teams:
            teams[r["team"]]["post_count"] = r["n"]
    for r in db.execute("""SELECT m.team,a.id,a.name FROM members m JOIN accounts a ON a.id=m.account
                         JOIN teams t ON t.id=m.team ORDER BY m.account=t.owner DESC, m.rowid"""):
        if r["team"] in teams:
            teams[r["team"]]["members"].append(dict(id=r["id"],name=r["name"]))
    planner = db.execute("SELECT term,items,revision FROM planners WHERE account=?",(user["id"],)).fetchone() if user else None
    schedule = dict(term=planner["term"],items=json.loads(planner["items"]),revision=planner["revision"]) if planner else None
    products = [dict(row) for row in db.execute("""SELECT p.*,a.name AS seller FROM products p
                JOIN accounts a ON a.id=p.owner ORDER BY p.id DESC LIMIT 500""")]
    return jsonify(user=dict(user) if user else None,teams=list(teams.values()),planner=schedule,products=products)


def planner_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        abort(400, "日期格式无效")
    try:
        return date.fromisoformat(value)
    except ValueError:
        abort(400, "日期无效")


def validate_plan(row):
    if not isinstance(row, list) or not 5 <= len(row) <= 11:
        abort(400, "安排格式无效")
    kind, name, start, detail, weekday = row[:5]
    if kind not in ("课程","任务") or type(weekday) is not int or not 0 <= weekday <= 6:
        abort(400, "类型或星期无效")
    if not isinstance(name,str) or not 1 <= len(name.strip()) <= 80 or not isinstance(detail,str) or len(detail)>200:
        abort(400, "名称或备注长度无效")
    def clock(text):
        return isinstance(text,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",text)
    if not clock(start):
        abort(400, "时间格式无效")
    if len(row)>5 and type(row[5]) is not bool:
        abort(400, "完成状态无效")
    if len(row)>6 and row[6] not in ("","每周","单周","双周"):
        abort(400, "课程周期无效")
    if len(row)>7 and row[7] != "":
        planner_date(row[7])
    if len(row)>8 and row[8] != "" and (not clock(row[8]) or row[8]<=start):
        abort(400, "结束时间必须晚于上课时间")
    if len(row)>9 and row[9] not in ("普通","重要"):
        abort(400, "优先级无效")
    if len(row)>10 and (kind != "任务" or type(row[10]) is not int or row[10] not in (0,15,60,1440)):
        abort(400, "提醒时间无效")


@app.post("/api/planner")
def save_planner():
    user_id = require_account()["id"]
    body = payload()
    items, term, revision = body.get("items"), body.get("term"), body.get("revision")
    if type(revision) is not int or not isinstance(items,list) or len(items)>500:
        abort(400, "每个账号最多保存 500 项安排")
    if planner_date(term).weekday()!=0:
        abort(400, "开学日期请选择周一")
    for item in items:
        validate_plan(item)
    db = database()
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT revision FROM planners WHERE account=?", (user_id,)).fetchone()
        if revision != (previous[0] if previous else 0):
            abort(409, "另一页面已更新课表，请刷新后再修改")
        db.execute("INSERT OR REPLACE INTO planners VALUES(?,?,?,?)",
                   (user_id,term,json.dumps(items,ensure_ascii=False),revision+1))
        record_activity(user_id,"保存课表任务")
    return jsonify(revision=revision+1)


@app.post("/api/teams")
def create_team():
    user = require_account()
    if user["role"] != "student":
        abort(403, "仅学生可创建队伍")
    body = payload()
    kind = body.get("kind","日常学习")
    tags = body.get("tags","")
    if kind not in ("日常学习","竞赛","备考") or not isinstance(tags,str) or len(tags)>80:
        abort(400,"请检查类型与标签")
    capacity = body.get("capacity")
    if type(capacity) is not int or not 2 <= capacity <= 100:
        abort(400, "人数上限需在 2 至 100 之间")
    db = database()
    with db:
        team = db.execute("INSERT INTO teams(name,description,capacity,owner,kind,tags) VALUES(?,?,?,?,?,?)",
               (value(body,"name",60),value(body,"description",1000),capacity,user["id"],kind,tags)).lastrowid
        db.execute("INSERT INTO members VALUES(?,?)",(team,user["id"]))
        record_activity(user["id"],"创建队伍")
    return jsonify(id=team),201


@app.post("/api/teams/<int:team_id>/<action>")
def update_team(team_id,action):
    user = require_account()
    db = database()
    with db:
        db.execute("BEGIN IMMEDIATE")
        team = db.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
        if not team:
            abort(404, "队伍已解散")
        member = (team_id,user["id"])
        if action == "delete":
            if team["owner"] != user["id"] and user["role"] != "admin":
                abort(403, "仅队长或管理员可解散队伍")
            db.execute("DELETE FROM teams WHERE id=?", (team_id,))
            record_activity(user["id"],"解散队伍")
        elif action == "join" and user["role"] == "student":
            already = db.execute("SELECT 1 FROM members WHERE team=? AND account=?",member).fetchone()
            if not already:
                count = db.execute("SELECT count(*) FROM members WHERE team=?", (team_id,)).fetchone()[0]
                if count >= team["capacity"]:
                    abort(409,"队伍已满")
                db.execute("INSERT INTO members VALUES(?,?)",member)
                record_activity(user["id"],"加入队伍")
        elif action == "leave" and team["owner"] != user["id"]:
            if db.execute("DELETE FROM members WHERE team=? AND account=?",member).rowcount:
                record_activity(user["id"],"退出队伍")
        else:
            abort(403,"当前账号无法执行此操作")
    return jsonify(ok=True)



@app.route("/api/teams/<int:team_id>/discussion", methods=["GET","POST"])
def team_discussion(team_id):
    user = require_account()
    db = database()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM members WHERE team=? AND account=?",(team_id,user["id"])).fetchone():
            abort(403,"加入小组后可查看和参与讨论")
        if request.method=="POST":
            db.execute("INSERT INTO team_posts(team,account,text,created) VALUES(?,?,?,?)",
                       (team_id,user["id"],value(payload(),"text",1000),int(time.time())))
            record_activity(user["id"],"小组讨论")
        before = request.args.get("before",9223372036854775807,type=int)
        rows = db.execute("""SELECT p.id,a.name,p.text,p.created FROM team_posts p
            JOIN accounts a ON a.id=p.account WHERE team=? AND p.id<? ORDER BY p.id DESC LIMIT 50""",
            (team_id,before)).fetchall()
    return jsonify(posts=[dict(row) for row in rows],before=rows[-1]["id"] if len(rows)==50 else None)


@app.post("/api/products")
@app.post("/api/products/<int:product_id>")
def create_product(product_id=None):
    user = require_account()
    if user["role"] != "student":
        abort(403, "仅学生可发布")
    body = payload()
    price = body.get("price")
    if type(price) not in (float,int) or not 0 <= price <= 100000:
        abort(400, "价格需在 0 至 100000 元之间")
    category = body.get("category")
    if category not in ("教材","数码","生活用品","运动","其他"):
        abort(400, "请选择分类")
    photo = body.get("photo","")
    if not isinstance(photo,str) or len(photo)>400000 or not re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}",photo):
        abort(400, "图片格式或大小无效")
    db=database()
    with db:
        if product_id is not None:
            updated=db.execute("""UPDATE products SET title=?,description=?,price=?,category=?,photo=?
                WHERE id=? AND owner=?""",(value(body,"title",80),value(body,"description",500),
                price,category,photo,product_id,user["id"]))
            if not updated.rowcount:
                abort(403,"仅发布者可编辑")
            record_activity(user["id"],"编辑商品")
            return jsonify(id=product_id)
        product=db.execute("""INSERT INTO products(owner,title,description,price,category,photo,created)
            VALUES(?,?,?,?,?,?,?)""",(user["id"],value(body,"title",80),
            value(body,"description",500),price,category,photo,int(time.time()))).lastrowid
        record_activity(user["id"],"发布商品")
    return jsonify(id=product),201


@app.route("/api/products/<int:product_id>/chat", methods=["GET","POST"])
def product_chat(product_id):
    user = require_account()
    db = database()
    item = db.execute("SELECT owner,status FROM products WHERE id=?", (product_id,)).fetchone()
    if not item:
        abort(404, "商品不存在")
    me = user["id"]
    buyer = request.args.get("buyer", type=int) if me == item["owner"] else me
    threads = []
    if me == item["owner"]:
        threads = [dict(row) for row in db.execute("""SELECT a.id,a.name FROM accounts a
            JOIN product_messages m ON m.buyer=a.id WHERE m.product=?
            GROUP BY a.id ORDER BY MAX(m.id) DESC""", (product_id,))]
        if buyer is not None and not any(t["id"] == buyer for t in threads):
            abort(404, "会话不存在")
    if request.method == "POST":
        if buyer is None or item["status"] == "下架":
            abort(400, "当前无法发送消息")
        with db:
            db.execute("INSERT INTO product_messages(product,buyer,sender,body,sent) VALUES(?,?,?,?,?)",
                (product_id,buyer,me,value(payload(),"text",1000),int(time.time())))
    messages = db.execute("""SELECT id,sender,body,sent FROM product_messages
        WHERE product=? AND buyer=? ORDER BY id DESC LIMIT 100""",(product_id,buyer)).fetchall()
    return jsonify(threads=threads,messages=[dict(row) for row in reversed(messages)])


@app.post("/api/products/<int:product_id>/status")
def product_status(product_id):
    user=require_account()
    db=database()
    with db:
        item=db.execute("SELECT owner,status FROM products WHERE id=?",(product_id,)).fetchone()
        if not item:
            abort(404,"商品已下架")
        if item["owner"] != user["id"] and user["role"] != "admin":
            abort(403,"仅发布者或管理员可操作")
        status=payload().get("status")
        if status not in ("在售","已售出","下架"):
            abort(400,"商品状态无效")
        db.execute("UPDATE products SET status=? WHERE id=?",(status,product_id))
        record_activity(user["id"],"更新商品")
    return jsonify(ok=True)


@app.route("/api/canteens", methods=["GET","POST"])
def canteen_board():
    db = database()
    viewer = account()
    if request.method == "POST":
        user = require_account()
        body = payload()
        canteen = body.get("canteen")
        board = body.get("board")
        if type(canteen) is not int or not 1 <= canteen <= 8 or board not in ("红榜","黑榜"):
            abort(400,"请选择食堂与榜单")
        with db:
            dish = db.execute("INSERT INTO dishes(canteen,board,name,shop,owner) VALUES(?,?,?,?,?)",
                              (canteen,board,value(body,"name",80),value(body,"shop",80),user["id"])).lastrowid
            record_activity(user["id"],"添加菜品")
        return jsonify(id=dish),201
    dishes = {r["id"]:dict(r, reviews=[], comments=[], likes=0, liked=False, saved=False)
              for r in db.execute("SELECT * FROM dishes ORDER BY id DESC")}
    for row in db.execute("""SELECT e.*,a.name AS author FROM dish_entries e
                             JOIN accounts a ON a.id=e.account ORDER BY e.id DESC"""):
        dish = dishes.get(row["dish"])
        if dish:
            dish["reviews" if row["score"] else "comments"].append(dict(row))
    for row in db.execute("SELECT dish,account,kind FROM dish_reactions"):
        dish = dishes.get(row["dish"])
        if dish:
            if row["kind"] == "like":
                dish["likes"] += 1
            if viewer and row["account"] == viewer["id"]:
                dish["liked" if row["kind"] == "like" else "saved"] = True
    return jsonify(dishes=list(dishes.values()))


@app.post("/api/canteens/<int:dish_id>/<action>")
def update_dish(dish_id,action):
    user = require_account()
    db = database()
    body = payload()
    with db:
        db.execute("BEGIN IMMEDIATE")
        dish = db.execute("SELECT owner FROM dishes WHERE id=?", (dish_id,)).fetchone()
        if not dish:
            abort(404,"菜品已删除")
        if action == "edit":
            if dish["owner"] != user["id"] and user["role"] != "admin":
                abort(403,"仅发布者或管理员可编辑")
            board = body.get("board")
            if board not in ("红榜","黑榜"):
                abort(400,"请选择有效榜单")
            db.execute("UPDATE dishes SET name=?,shop=?,board=? WHERE id=?",
                       (value(body,"name",80),value(body,"shop",80),board,dish_id))
            record_activity(user["id"],"编辑菜品")
        elif action == "delete":
            if user["role"] != "admin" and dish["owner"] != user["id"]:
                abort(403,"仅添加者或管理员可删除")
            db.execute("DELETE FROM dishes WHERE id=?", (dish_id,))
        elif action in ("like","save"):
            identity = (dish_id,user["id"],action)
            removed = db.execute("DELETE FROM dish_reactions WHERE dish=? AND account=? AND kind=?",identity)
            if not removed.rowcount:
                db.execute("INSERT INTO dish_reactions VALUES(?,?,?)",identity)
        elif action in ("review","comment"):
            score,tag,photo = 0,"",""
            if action == "review":
                score,tag,photo = body.get("score"),body.get("tag"),body.get("photo","")
                if type(score) is not int or not 1 <= score <= 5:
                    abort(400,"请选择有效评分和标签")
                tag = value(body,"tag",16)
                if not isinstance(photo,str) or len(photo)>400000 or (photo and not re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}",photo)):
                    abort(400,"评价照片无效")
            db.execute("INSERT INTO dish_entries(dish,account,score,tag,photo,text) VALUES(?,?,?,?,?,?)",
                       (dish_id,user["id"],score,tag,photo,value(body,"text",500)))
            record_activity(user["id"],"发布食堂评价" if score else "评论菜品")
        else:
            abort(404)
    return jsonify(ok=True)


CAMPUS_ZONE = timezone(timedelta(hours=8))


def campus_day(timestamp):
    return datetime.fromtimestamp(timestamp, CAMPUS_ZONE).date().isoformat()


def settle_sessions(db, now, team_id, account_id):
    finished = db.execute("""SELECT * FROM focus_sessions WHERE ends<=?
        AND (team=? OR account=?)""", (now, team_id, account_id)).fetchall()
    for row in finished:
        db.execute("""INSERT INTO study_days VALUES (?,?,?,?)
            ON CONFLICT(team,account,day) DO UPDATE SET minutes=minutes+excluded.minutes""",
            (row["team"],row["account"],campus_day(row["ends"]),row["minutes"]))
        record_activity(row["account"],"完成专注",row["ends"])
        db.execute("DELETE FROM focus_sessions WHERE account=?", (row["account"],))


@app.route("/api/study/<int:team_id>", methods=["GET", "POST"])
def study_room(team_id):
    user_id = require_account()["id"]
    db = database()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM members WHERE team=? AND account=?", (team_id,user_id)).fetchone():
            abort(403, "仅队员可进入自习室")
        now = int(time.time())
        today = campus_day(now)
        settle_sessions(db, now, team_id, user_id)
        if request.method == "POST":
            body = payload()
            action = body.get("action")
            if action == "checkin":
                if db.execute("INSERT OR IGNORE INTO study_days(team,account,day) VALUES(?,?,?)",
                              (team_id,user_id,today)).rowcount:
                    record_activity(user_id,"自习打卡")
            elif action == "start":
                minutes = body.get("minutes")
                if type(minutes) is not int or not 1 <= minutes <= 180:
                    abort(400, "请输入 1 至 180 分钟")
                if db.execute("SELECT 1 FROM focus_sessions WHERE account=?", (user_id,)).fetchone():
                    abort(409, "已有进行中的专注计时，请先结束该次计时")
                db.execute("INSERT INTO focus_sessions VALUES(?,?,?,?,?)",
                           (user_id,team_id,now+minutes*60,minutes,secrets.token_hex(12)))
                record_activity(user_id,"开始专注")
            elif action == "cancel":
                if db.execute("DELETE FROM focus_sessions WHERE account=? AND team=? AND session_key=?",
                              (user_id,team_id,body.get("session"))).rowcount:
                    record_activity(user_id,"取消专注")
            else:
                abort(400, "未知自习操作")
        board = db.execute("""SELECT a.id,a.name,COUNT(d.day) AS days,
            COALESCE(SUM(d.minutes),0) AS minutes,COALESCE(MAX(d.day=?),0) AS checked
            FROM members m JOIN accounts a ON m.account=a.id
            LEFT JOIN study_days d ON d.team=m.team AND d.account=m.account
            WHERE m.team=? GROUP BY a.id ORDER BY days DESC, minutes DESC, a.id""",
            (today,team_id)).fetchall()
        active = db.execute("SELECT ends,session_key FROM focus_sessions WHERE team=? AND account=?",
                            (team_id,user_id)).fetchone()
        return jsonify(board=[dict(row) for row in board], now=now, active=dict(active) if active else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", help="启动后打开校园小站")
    parser.add_argument("--planner", metavar="学号", help="为已有学生导入课表，仅限空白账号")
    parser.add_argument("--admin", metavar="学号", help="提升已注册学生为管理员")
    parser.add_argument("--host", default=app.config["HOST"])
    parser.add_argument("--port", type=int, default=app.config["PORT"])
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1–65535 之间")
    install_seed(Path(app.config["DATABASE"]))
    with app.app_context():
        initialize()
        if args.planner:
            items = json.loads((ROOT / "data/planner.json").read_text(encoding="utf-8"))
            today = date.today()
            monday = today - timedelta(days=today.weekday())
            for row in items:
                if row[0] == "任务":
                    due = today + timedelta(days=1)
                    row[4] = due.isoweekday() % 7
                    row[7] = due.isoformat()
                validate_plan(row)
            with database() as db:
                changed = db.execute("""INSERT OR IGNORE INTO planners(account,term,items,revision)
                    SELECT id,?,?,1 FROM accounts WHERE number=? AND role='student' AND password<>'' """,
                    (monday.isoformat(), json.dumps(items,ensure_ascii=False),args.planner)).rowcount
            print("已导入课表" if changed else "未导入，请检查账号是否存在或已有课表")
            raise SystemExit(0 if changed else 1)
        if args.admin:
            with database() as db:
                changed = db.execute("UPDATE accounts SET role='admin' WHERE number=?", (args.admin,)).rowcount
            print("已设为管理员" if changed else "请先注册该学号")
            raise SystemExit(0 if changed else 1)
    app.logger.info("Server starting host=%s port=%s", args.host, args.port)
    try:
        with make_server(args.host, args.port, app, threaded=True) as server:
            host = {"0.0.0.0": "127.0.0.1", "::": "[::1]"}.get(args.host, args.host)
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            url = f"http://{host}:{server.server_port}/"
            print(f"校园小站已启动  {url}  按 Ctrl+C 停止服务", flush=True)
            if args.open:
                try:
                    webbrowser.open(url)
                except (OSError, webbrowser.Error):
                    app.logger.warning("请手动打开 %s", url)
            server.serve_forever()
    except Exception:
        app.logger.exception("Server startup or runtime failed")
        raise
