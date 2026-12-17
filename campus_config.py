"""Load and validate application settings before connecting to the database."""
import json
import os
from pathlib import Path


def load_config(root, environ=None):
    env = os.environ if environ is None else environ
    root = Path(root)
    path = Path(env.get("CAMPUS_CONFIG", str(root / "campus_config.json")))
    if not path.is_absolute():
        path = root / path
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        def integer(section, key, low, high):
            value = data[section][key]
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{section}.{key} 必须是 {low}–{high} 的整数")
            return value

        def text(section, key):
            value = data[section][key]
            if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
                raise ValueError(f"{section}.{key} 必须是非空单行字符串")
            return value.strip()

        for variable, section, key in (("CAMPUS_DB", "database", "path"),
                ("CAMPUS_HOST", "server", "host"), ("CAMPUS_LOG_LEVEL", "logging", "level")):
            if variable in env:
                data[section][key] = env[variable]
        if "CAMPUS_PORT" in env:
            data["server"]["port"] = int(env["CAMPUS_PORT"])
        def absolute(value):
            p = Path(value)
            return str(p if p.is_absolute() else root / p)

        level = text("logging", "level").upper()
        if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError("logging.level 日志级别无效")
        cookie = text("session", "cookie_name")
        if not all(c.isascii() and (c.isalnum() or c in "_-") for c in cookie):
            raise ValueError("session.cookie_name 仅允许英文字母、数字、下划线和连字符")
        return dict(
            HOST=text("server", "host"), PORT=integer("server", "port", 1, 65535),
            DATABASE=absolute(text("database", "path")),
            DB_TIMEOUT=integer("database", "timeout_seconds", 1, 120),
            COOKIE_NAME=cookie, SESSION_LIFETIME=integer("session", "lifetime_seconds", 60, 31536000),
            MAX_CONTENT_LENGTH=integer("uploads", "default_max_bytes", 1024, 104857600),
            IMAGE_MAX_BYTES=integer("uploads", "image_max_bytes", 1024, 104857600),
            LOG_DIRECTORY=absolute(text("logging", "directory")), LOG_LEVEL=level,
            LOG_MAX_BYTES=integer("logging", "max_bytes", 1024, 104857600),
            LOG_BACKUP_COUNT=integer("logging", "backup_count", 1, 30))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"配置文件加载失败：{path}；请检查文件、字段类型和取值范围。{exc}") from exc
