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
    """数据目录优先级：环境变量 SNAPASK_DATA → 程序目录下的 data/ → %APPDATA%。

    默认放在程序目录，这样整个项目（含配置、历史、日志）都在同一块盘上，
    不额外占用 C 盘；从别的盘运行只读目录时自动退回 APPDATA。
    """
    env = os.environ.get("SNAPASK_DATA")
    candidates = []
    if env:
        candidates.append(Path(env))
    candidates.append(BASE_DIR / "data")
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
    if appdata:
        candidates.append(Path(appdata) / "SnapAsk")
    for d in candidates:
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".writable"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return d
        except Exception:
            continue
    return BASE_DIR


DATA_DIR = _data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
LOG_PATH = DATA_DIR / "app.log"
STATS_PATH = DATA_DIR / "stats.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"


LOG_MAX_BYTES = 512 * 1024


def _rotate_log() -> None:
    """日志超过 512KB 就轮转成 app.log.1（只留一份，避免无限增长）。"""
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_MAX_BYTES:
            backup = LOG_PATH.with_suffix(LOG_PATH.suffix + ".1")
            try:
                if backup.exists():
                    backup.unlink()
            except OSError:
                pass
            LOG_PATH.replace(backup)
    except Exception:
        pass


def log(msg: str) -> None:
    """追加一行带时间戳的日志（同时 print 到 stderr 便于调试）。"""
    try:
        from datetime import datetime
        stamp = datetime.now().strftime("%H:%M:%S")
        _rotate_log()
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
    """把旧位置的配置/统计/历史搬到数据目录（只搬一次）。

    会依次检查：APPDATA 下的 SnapAsk、程序目录根，把缺失的文件补过来。
    """
    import shutil
    legacy_dirs = []
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
    if appdata:
        legacy_dirs.append(Path(appdata) / "SnapAsk")
    legacy_dirs.append(BASE_DIR)
    for name in ("config.json", "stats.json", "history.jsonl", "app.log"):
        new = DATA_DIR / name
        if new.exists():
            continue
        for legacy in legacy_dirs:
            old = legacy / name
            if old.exists() and old.resolve() != new.resolve():
                try:
                    shutil.copy2(old, new)
                    log(f"已迁移 {name}：{legacy} → {DATA_DIR}")
                    break
                except Exception:
                    continue


_migrate_old_data()
