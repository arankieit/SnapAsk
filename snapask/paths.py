"""路径与基础工具：数据目录、日志、控件存活判断。

从 ask_screen.py 抽出。约定：
- 程序目录（BASE_DIR）只放代码/资源
- 用户数据统一放 %APPDATA%\\SnapAsk，源码运行与 exe 共用
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    RES_DIR = BASE_DIR


def _data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
    d = Path(base) / "SnapAsk" if base else (Path.home() / ".snapask")
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        return BASE_DIR
    return d


DATA_DIR = _data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
LOG_PATH = DATA_DIR / "app.log"
STATS_PATH = DATA_DIR / "stats.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"


def log(msg: str) -> None:
    """追加一行带时间戳的日志（同时 print 到 stderr 便于调试）。"""
    try:
        from datetime import datetime
        stamp = datetime.now().strftime("%H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {msg}\n")
    except Exception:
        pass
    try:
        print(msg, file=sys.stderr)
    except Exception:
        pass


def alive(widget) -> bool:
    """控件是否还活着。"""
    try:
        return bool(widget is not None and widget.winfo_exists())
    except Exception:
        return False


def _migrate_old_data() -> None:
    """把旧版本放在程序目录旁的配置/统计/历史搬到数据目录（只搬一次）。"""
    import shutil
    for name in ("config.json", "stats.json", "history.jsonl"):
        old = BASE_DIR / name
        new = DATA_DIR / name
        if old.exists() and old != new and not new.exists():
            try:
                shutil.copy2(old, new)
                log(f"已迁移 {name} 到 {DATA_DIR}")
            except Exception:
                pass


_migrate_old_data()
