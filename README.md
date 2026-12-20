# 校园小站 CampusHub

基于 Flask、SQLite 和原生 JavaScript 的校园服务平台，提供学习组队、专注自习、二手市场、食堂测评、校园论坛与个人课表。

## 启动

使用 Python 3.10 或更高版本。在项目根目录打开终端，Windows 用户可执行

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

其他平台安装依赖后运行 `python campus_server.py`。打开 http://127.0.0.1:5090/ 。直接打开 HTML 只会进入浏览器演示模式。

## 体验原有内容

首次启动会从 `data/campus_seed.sqlite3` 创建独立的运行库 `campus.sqlite3`。游客可查看 5 个队伍、7 件商品、16 道菜品及评价、2 篇帖子和 4 条回复。照片来自原有公开内容，部分已移除。署名、发布时间、地点等经过处理。评价仅供功能展示。

初始内容的署名账号无法登录。请自行注册学生账号体验发帖、加入小组、发布商品等功能。各电脑的修改独立保存。已有数据库不会被替换。

## 可选课表

注册后，使用下列命令将脱敏课程和任务导入自己的本地账号，把 20260001 换成注册学号，然后刷新网页。

```bash
python campus_server.py --planner 20260001
```

Windows 虚拟环境可用 `.\start-campus.cmd --planner 20260001`。只为尚无课表记录的学生导入，已有记录会保留。课程采用调整后的时间和教室，任务安排在导入次日。需要管理后台时可在本机执行 `python campus_server.py --admin 学号`。

## 数据边界

请只提交 data 目录下的初始库与课表，不要上传运行库、个人备份或日志。初始库不含真实登录账号、密码哈希、头像、会话、私信、组内聊天、操作历史、打卡或个人收藏。不要直接用个人运行库替换初始库。项目用于本地课程演示。
