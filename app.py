import sqlite3
from pathlib import Path
from contextlib import closing
from flask import Flask, request, jsonify, send_file

app = Flask(__name__)
app.config["DB"] = Path(__file__).with_name("messages.db")

@app.get("/")
@app.get("/new")
@app.get("/edit/<int:item>")
def page(item=None):
    return send_file("index.html")

@app.route("/api/messages", methods=["GET", "POST"])
@app.route("/api/messages/<int:item>", methods=["GET", "PUT", "DELETE"])
def messages(item=None):
    with closing(sqlite3.connect(app.config["DB"])) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT, body TEXT,
            created TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if item is not None:
            row = db.execute("SELECT * FROM messages WHERE id=?", (item,)).fetchone()
            if not row:
                return jsonify(error="留言已不存在"), 404
            if request.method == "DELETE":
                db.execute("DELETE FROM messages WHERE id=?", (item,))
                return "", 204
            if request.method in ("GET", "HEAD"):
                return jsonify(dict(row))
        elif request.method in ("GET", "HEAD"):
            return jsonify([dict(r) for r in db.execute("SELECT * FROM messages ORDER BY id DESC")])

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="请提交 JSON 对象"), 400
        for key, limit in [("author",20), ("body",500)]:
            value = data.get(key)
            if not isinstance(value,str) or not 1 <= len(value.strip()) <= limit:
                return jsonify(error="昵称需 1–20 字，留言需 1–500 字"), 400
            data[key] = value.strip()
        if item is None:
            item = db.execute("INSERT INTO messages(author,body) VALUES(:author,:body)", data).lastrowid
            status = 201
        else:
            db.execute("UPDATE messages SET author=?, body=? WHERE id=?", (data["author"],data["body"],item))
            status = 200
        return jsonify(dict(db.execute("SELECT * FROM messages WHERE id=?", (item,)).fetchone())), status

if __name__ == "__main__":
    app.run()
