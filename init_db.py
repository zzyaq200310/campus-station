"""首次运行时安装公开数据，已存在的数据库始终优先。"""
import os
from pathlib import Path
import shutil
import tempfile


def install_seed(target: Path):
    if target.exists():
        return
    seed = Path(__file__).resolve().parent / "data" / "campus_seed.sqlite3"
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "initial.sqlite3"
        shutil.copyfile(seed, staged)
        try:
            # 同一文件系统内原子创建，避免并发启动覆盖已写入的数据。
            if os.name == "nt":
                os.rename(staged, target)
            else:
                os.link(staged, target)
        except FileExistsError:
            pass

