# 校园小站 & 班级留言板

Python Flask + SQLite 的 Web 课程项目，包含两个可独立运行的应用。

## 应用一：校园小站（学生校园服务平台）

- 文件：`campus_server.py`、`campus.html`、`templates/admin.html`
- 功能：学号注册登录、学习组队（创建/加入/退出/解散小组、组内讨论）、自习室（打卡、专注计时、排行）、课表任务（课程与任务管理、单双周、保存同步）、管理后台（用户与动态查询）
- 运行：`python campus_server.py`，浏览器访问 `http://127.0.0.1:5050`
- 首次运行自动创建 SQLite 数据库 `campus.sqlite3`（不上传仓库）
- 设置管理员：先注册账号，再执行 `python campus_server.py --admin 学号`

## 应用二：班级留言板

- 文件：`app.py`、`index.html`
- 功能：留言的增删改查（CRUD），数据保存在 SQLite `messages.db`
- 运行：`python app.py`，浏览器访问 `http://127.0.0.1:5000`

## 安装依赖

```
pip install -r requirements.txt
```

仅依赖 Flask，前端为原生 HTML/CSS/JavaScript，无需额外构建。

## 校园小站配置与运行日志

独立配置文件为 `campus_config.json`，通过 `campus_config.py` 加载并校验。
修改后重启服务器生效。无需改动 Python 业务代码。

| 配置组 | 参数与作用 |
| --- | --- |
| server | host 监听地址、port 端口，默认 127.0.0.1:5050 |
| database | path 数据库文件位置、timeout_seconds 等待数据库锁的秒数 |
| session | cookie_name 会话 Cookie 名、lifetime_seconds 会话有效秒数 |
| uploads | default_max_bytes 普通请求上限、image_max_bytes 图片等接口请求上限 |
| logging | directory 日志目录、level 日志级别、max_bytes 单文件上限、backup_count 备份数量 |

配置优先级：命令行 `--host` / `--port` > 环境变量 > JSON 文件。
支持 `CAMPUS_CONFIG` 指定另一份完整 JSON 配置，`CAMPUS_DB`、`CAMPUS_HOST`、
`CAMPUS_PORT`、`CAMPUS_LOG_LEVEL` 覆盖相应字段。相对路径均以程序目录为基准，
与启动时工作目录无关。修改数据库位置会切换数据库，不会自动迁移旧数据。
配置缺失、格式损坏或取值越界时直接提示错误并停止启动。

日志模块 `campus_logging.py` 使用 Python 标准库 `logging` 与
`RotatingFileHandler`，无需新增依赖。日志同时输出到控制台与
`logs/campus-进程号.log`，默认单文件 5 MiB，每个进程最多保留 3 个轮转备份。
多个服务器进程使用不同文件，避免同时轮转同一文件；历史进程日志需定期归档清理。

日志包含启动信息、请求编号、请求方法、路由模板、状态码、耗时与未处理异常堆栈。
正常请求记为 INFO，4xx 记为 WARNING，5xx 记为 ERROR。
请求日志不记录密码、Cookie、正文或查询参数。异常堆栈仅供开发者排查，
不要公开日志文件。响应头 X-Request-ID 可用于定位对应请求。
服务器内部错误向用户返回统一提示，超大请求返回 JSON 格式的 413 提示。
已有数据库用户操作记录继续保留，与运行日志分别承担业务审计和运行排查职责。
