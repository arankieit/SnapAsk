#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
截问 SnapAsk · 截图提问
====================

按快捷键 -> 框选屏幕任意区域 -> 自动发给 DeepSeek 视觉模型分析
-> 弹出的窗口里流式显示回答，可继续追问。

用法
----
    pythonw ask_screen.py           # 后台常驻（推荐，无控制台窗口）
    python ask_screen.py            # 前台运行，便于看日志
    python ask_screen.py --capture  # 通知已在运行的实例立刻截图
    python ask_screen.py --quit     # 退出正在运行的实例

快捷键（可在 config.json 里改）
    框选提问      Ctrl + Alt + D
    整屏提问      Ctrl + Alt + Shift + D
    退出程序      Ctrl + Alt + Q

依赖：Pillow、requests（本机已装）；其余全部走 Windows 自带 API。
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import math
import os
import queue
import re
import struct
import sys
import subprocess
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageGrab, ImageTk
import tkinter as tk
from tkinter import font as tkfont, messagebox, simpledialog
from tkinter import ttk

# --------------------------------------------------------------------------
# 常量与配置
# --------------------------------------------------------------------------

APP_NAME = "截问 SnapAsk"
APP_VERSION = "1.1.2"
if getattr(sys, "frozen", False):
    # 打包成 exe：数据写在 exe 旁边，资源从解包目录读
    BASE_DIR = Path(sys.executable).resolve().parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    RES_DIR = BASE_DIR
from snapask.textutil import (     # noqa: E402  纯函数工具已拆到 snapask/textutil.py
    parse_json_loose, friendly_http_error, image_to_data_url,
    is_blank, mostly_same,
)

from snapask.paths import (           # noqa: E402  数据目录与日志已拆到 snapask/paths.py
    BASE_DIR, RES_DIR, DATA_DIR, CONFIG_PATH, LOG_PATH, STATS_PATH,
    HISTORY_PATH, log, alive,
)

USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)
DWM = ctypes.WinDLL("dwmapi")
SHELL32 = ctypes.WinDLL("shell32", use_last_error=True)
# GDI 区域组合常量（RGN_DIFF 用于"挖孔"）
RGN_AND, RGN_OR, RGN_XOR, RGN_DIFF, RGN_COPY = 1, 2, 3, 4, 5
# ChildWindowFromPointEx 的跳过选项
CWP_SKIPINVISIBLE = 0x0001
CWP_SKIPTRANSPARENT = 0x0004

GDI32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
GDI32.CreateRoundRectRgn.restype = wintypes.HANDLE

# 64 位下句柄/指针必须声明返回类型，否则会被截断成 int
USER32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
USER32.RegisterHotKey.restype = wintypes.BOOL
USER32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
USER32.UnregisterHotKey.restype = wintypes.BOOL
USER32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
USER32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
USER32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
USER32.GetMessageW.restype = wintypes.BOOL
USER32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
USER32.OpenClipboard.argtypes = [wintypes.HWND]
USER32.OpenClipboard.restype = wintypes.BOOL
USER32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
USER32.SetClipboardData.restype = wintypes.HANDLE
USER32.EmptyClipboard.restype = wintypes.BOOL
USER32.CloseClipboard.restype = wintypes.BOOL
USER32.GetClipboardData.argtypes = [wintypes.UINT]
USER32.GetClipboardData.restype = wintypes.HANDLE
USER32.GetDC.argtypes = [wintypes.HWND]
USER32.GetDC.restype = ctypes.c_void_p
USER32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
USER32.ReleaseDC.restype = ctypes.c_int
GDI32.GetDeviceCaps.argtypes = [ctypes.c_void_p, ctypes.c_int]
GDI32.GetDeviceCaps.restype = ctypes.c_int

USER32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
USER32.SetWindowRgn.restype = ctypes.c_int
USER32.GetForegroundWindow.restype = wintypes.HWND
USER32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
USER32.GetWindowThreadProcessId.restype = wintypes.DWORD
USER32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
USER32.BringWindowToTop.argtypes = [wintypes.HWND]
USER32.SetForegroundWindow.argtypes = [wintypes.HWND]
USER32.SetFocus.argtypes = [wintypes.HWND]
USER32.GetParent.argtypes = [wintypes.HWND]
USER32.GetParent.restype = wintypes.HWND

KERNEL32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
KERNEL32.CreateMutexW.restype = wintypes.HANDLE
KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
USER32.DestroyMenu.argtypes = [wintypes.HMENU]
USER32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
USER32.DestroyWindow.argtypes = [wintypes.HWND]
USER32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
KERNEL32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
KERNEL32.CreateEventW.restype = wintypes.HANDLE
KERNEL32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
KERNEL32.OpenEventW.restype = wintypes.HANDLE
KERNEL32.SetEvent.argtypes = [wintypes.HANDLE]
KERNEL32.SetEvent.restype = wintypes.BOOL
KERNEL32.ResetEvent.argtypes = [wintypes.HANDLE]
KERNEL32.ResetEvent.restype = wintypes.BOOL
KERNEL32.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD
]
KERNEL32.WaitForMultipleObjects.restype = wintypes.DWORD
KERNEL32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
KERNEL32.GlobalAlloc.restype = wintypes.HGLOBAL
KERNEL32.GlobalLock.argtypes = [wintypes.HGLOBAL]
KERNEL32.GlobalLock.restype = ctypes.c_void_p
KERNEL32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
KERNEL32.GlobalUnlock.restype = wintypes.BOOL

MUTEX_NAME = "Local\\DeepSeekSnapAsk.Instance"
QUIT_EVENT = "Local\\DeepSeekSnapAsk.Quit"
CAPTURE_EVENT = "Local\\DeepSeekSnapAsk.Capture"

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
MOD_NOREPEAT = 0x4000

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79

CF_DIB = 8
GMEM_MOVEABLE = 0x0002

DEFAULTS = {
    "hotkey": "ctrl+alt+s",
    "fullscreen_hotkey": "ctrl+alt+shift+s",
    "save_hotkey": "ctrl+alt+d",
    "quit_hotkey": "ctrl+alt+shift+q",
    "model": "deepseek-flash",
    "api_base": "https://api.deepseek.com",
    "api_key": "",
    "prompt": (
        "请分析这张截图。若其中包含文字、代码、报错、表格或图表，先准确提取关键内容，"
        "再解释其含义并给出结论和可执行建议。用中文回答，分点简洁，不要空洞复述。"
    ),
    "max_tokens": 2000,
    "copy_image": True,
    "always_on_top": True,
    "window_width": 940,
    "window_height": 700,
    "window_geometry": "",
    "magnifier": True,
    "capture_mode": "fast",
    "font_scale": 1.0,
    "translate_target": "自动",
    "attach_hotkey": "ctrl+alt+a",
    "ask_before_analyze": True,
    "ask_presets": ["这是什么意思？", "解释一下这段报错", "检查有没有错误", "总结成要点"],
    "attach_prompt": "结合前面的内容，说明这张截图。",
    "custom_chrome": True,
    "auto_fit": True,
    "typing_sound": False,
    "motion": True,
    "theme": "light",
    "clipboard_watch": True,
    "clipboard_text_watch": True,
    "privacy_mask": True,
    "longshot_max": 8,
    "askbar_idle_sec": 25,
    "image_max_px": 1400,
    "overlay_prewarm": True,
    "ollama_base": "http://127.0.0.1:11434",
    "ollama_model": "qwen2.5vl:7b",
    "ollama_fallback": True,
    "history_enabled": True,
    "persona": "正经",
    "personas": {
        "正经": "",
        "毒舌": "用一个爱吐槽但一针见血的老工程师口吻回答，可以犀利，但要点必须准确。",
        "夸夸": "用热情洋溢的夸夸风格回答，先肯定亮点再给建议，不要空话。",
        "文言文": "用简洁的文言文回答，必要时保留代码与英文术语。",
        "相声": "用相声捧哏逗哏的口气回答，一问一答，末尾要落到准确结论。",
        "猫娘": "用猫娘的口气回答，句尾偶尔带“喵”，但技术内容必须严谨。",
        "老教授": "用大学老教授讲课的口吻回答，循循善诱，先讲原理再讲做法。",
    },
}

# 配置的快捷键被别的软件占用时，按顺序尝试这些备选
HOTKEY_FALLBACKS = {
    "capture": ["ctrl+alt+s", "ctrl+shift+s", "ctrl+alt+z", "ctrl+alt+g", "ctrl+alt+f10"],
    "fullscreen": ["ctrl+alt+shift+s", "ctrl+shift+alt+z", "ctrl+alt+f10"],
    "quit": ["ctrl+alt+shift+q", "ctrl+alt+shift+x"],
    "attach": ["ctrl+alt+a", "ctrl+shift+a", "ctrl+alt+f2"],
    "save": ["ctrl+alt+d", "ctrl+alt+shift+d", "ctrl+alt+f3"],
}

# 取自 Harness 浅色主题 token（--dsw-alias-*）：白底、墨色文字、发丝线、品牌蓝
from snapask.theme import (           # noqa: E402  配色与缩放已拆到 snapask/theme.py
    C, THEME_LIGHT, THEME_DARK, S, F, set_font_scale, set_theme,
    on_theme_change,
)

from snapask.achievements import ACHIEVEMENTS, achievement_progress  # noqa: E402  成就定义
from snapask.privacy import SENSITIVE_RULES, sensitive_hits, redact_sensitive  # noqa: E402  敏感信息

import snapask.theme as theme          # noqa: E402

DEFAULT_HINT = ("拖动框选区域　·　双击整屏　·　"
                "Ctrl+Shift+L 滚动长截图　·　右键 / Esc 取消")
FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Cascadia Mono"
def setup_named_fonts() -> None:
    """把 Tk 的命名字体统一成界面字体（输入法预编辑文字用的是 TkDefaultFont）。"""
    try:
        for name, size in (("TkDefaultFont", 14), ("TkTextFont", 14),
                           ("TkMenuFont", 13), ("TkHeadingFont", 13),
                           ("TkCaptionFont", 13), ("TkSmallCaptionFont", 12),
                           ("TkIconFont", 13), ("TkTooltipFont", 12)):
            try:
                tkfont.nametofont(name).configure(family=FONT_UI, size=F(size))
            except tk.TclError:
                continue
    except Exception:
        pass


def enable_dpi_awareness() -> None:
    """让 Tk 坐标 == 物理像素，否则高 DPI 下框选会错位。"""
    try:
        USER32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    try:
        theme._SCALE = None          # 设了 DPI 感知后重新探测缩放
    except Exception:
        pass


# --------------------------------------------------------------------------
# 配置与 API Key
# --------------------------------------------------------------------------

def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")))
        except Exception:
            log("config.json 解析失败，使用默认配置")
    else:
        try:
            CONFIG_PATH.write_text(
                json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    """写配置：先留一份 .bak；新配置里 key 为空时保留磁盘上已有的 key。"""
    try:
        old = {}
        backup = CONFIG_PATH.with_name(CONFIG_PATH.name + ".bak")
        try:
            if CONFIG_PATH.exists():
                backup.write_bytes(CONFIG_PATH.read_bytes())
                old = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            old = {}
        data = cfg
        old_key = str((old or {}).get("api_key") or "").strip() if isinstance(old, dict) else ""
        new_key = str(cfg.get("api_key") or "").strip()
        if old_key and not new_key:
            data = dict(cfg)
            data["api_key"] = old_key
            log("config: 新配置 api_key 为空，保留磁盘上的已有 Key")
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except OSError:
        log("写入 config.json 失败")


def desktop_dir() -> Path:
    """真实桌面目录（兼容 OneDrive 重定向/改位置）；取不到就退回 ~/Desktop。"""
    try:
        buf = ctypes.create_unicode_buffer(260)
        if SHELL32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            p = Path(buf.value)
            try:
                p.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            return p
    except Exception:
        pass
    p = Path.home() / "Desktop"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p


def resolve_api_key(cfg: dict) -> str:
    """config.api_key -> 环境变量 -> 本机 DSH 已存的 DEEPSEEK_API_KEY。"""
    if cfg.get("api_key"):
        return cfg["api_key"].strip()
    env = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env:
        return env
    cred = Path.home() / ".dsh" / ".credentials.yaml"
    if cred.exists():
        try:
            m = re.search(r"^\s*DEEPSEEK_API_KEY:\s*(\S+)\s*$", cred.read_text(encoding="utf-8"), re.M)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    return ""


# --------------------------------------------------------------------------
# Win32 小工具
# --------------------------------------------------------------------------

def parse_hotkey(spec: str):
    """'ctrl+alt+shift+d' -> (mods, vk)"""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    mods = 0
    vk = None
    for p in parts:
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p == "alt":
            mods |= MOD_ALT
        elif p == "shift":
            mods |= MOD_SHIFT
        elif p in ("win", "super", "meta"):
            mods |= MOD_WIN
        elif re.fullmatch(r"f([1-9]|1[0-2])", p):
            vk = 0x70 + int(p[1:]) - 1
        elif len(p) == 1 and p.isalpha():
            vk = ord(p.upper())
        elif len(p) == 1 and p.isdigit():
            vk = ord(p)
        elif p == "space":
            vk = 0x20
        else:
            raise ValueError(f"无法识别的按键: {p}")
    if vk is None:
        raise ValueError("快捷键缺少主键")
    return mods, vk


def acquire_instance() -> bool:
    global _mutex
    handle = KERNEL32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        KERNEL32.CloseHandle(handle)
        return False
    _mutex = handle
    return True


def restart_app(app, entry: str) -> None:
    """Launch a waiting successor before releasing this instance."""
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command.append(str(Path(entry).resolve()))
    try:
        subprocess.Popen(command + ["--restart"], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
    except OSError:
        log("重启失败：\n" + traceback.format_exc())
        app.toast("重启失败，详见 app.log", error=True)
        return
    app.quit()


def acquire_after_restart() -> bool:
    # Close each failed mutex handle so the departing instance can release it.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if acquire_instance():
            return True
        time.sleep(.15)
    log("重启超时：旧实例尚未退出")
    return False


def signal_event(name: str) -> None:
    h = KERNEL32.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
    if h:
        KERNEL32.SetEvent(h)
        KERNEL32.CloseHandle(h)


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


try:
    USER32.MonitorFromPoint.restype = wintypes.HANDLE
    USER32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    USER32.GetMonitorInfoW.argtypes = [wintypes.HANDLE,
                                       ctypes.POINTER(_MONITORINFO)]
    USER32.CreateWindowExW.restype = wintypes.HWND
    USER32.CreatePopupMenu.restype = wintypes.HMENU
    USER32.TrackPopupMenu.restype = ctypes.c_int
    USER32.LoadImageW.restype = wintypes.HANDLE
    USER32.LoadIconW.restype = wintypes.HANDLE
    USER32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    USER32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    USER32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t,
                                   wintypes.LPCWSTR]
    USER32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      ctypes.c_void_p]
    SHELL32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    SHELL32.Shell_NotifyIconW.restype = wintypes.BOOL
except Exception:
    pass


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HANDLE),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", wintypes.BYTE * 16),
        ("hBalloonIcon", wintypes.HANDLE),
    ]


def _integrity_level() -> str:
    """返回当前进程的完整性级别（Medium / High…），用于诊断托盘权限问题。"""
    try:
        import ctypes.wintypes as _wt
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = KERNEL32
        k32.GetCurrentProcess.restype = _wt.HANDLE
        k32.OpenProcessToken.argtypes = [_wt.HANDLE, _wt.DWORD,
                                         ctypes.POINTER(_wt.HANDLE)]
        tok = _wt.HANDLE()
        if not k32.OpenProcessToken(k32.GetCurrentProcess(), 0x0008,
                                    ctypes.byref(tok)):
            return "?"
        size = _wt.DWORD(0)
        adv.GetTokenInformation(tok, 25, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(max(16, size.value))
        if not adv.GetTokenInformation(tok, 25, buf, size.value,
                                       ctypes.byref(size)):
            return "?"
        # TOKEN_MANDATORY_LABEL = { PSID Sid; DWORD Attributes; }
        sid_addr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        if not sid_addr:
            return "?"
        raw = ctypes.string_at(sid_addr, 32)
        count = raw[1]
        off = 8 + 4 * max(0, count - 1)
        rid = int.from_bytes(raw[off:off + 4], "little")
        return {0x1000: "Low", 0x2000: "Medium", 0x3000: "High",
                0x4000: "System"}.get(rid, hex(rid))
    except Exception:
        return "?"


class TrayIcon:
    """任务栏托盘图标：左键截图，右键菜单（截图/全屏/历史/设置/退出）。"""

    WM_TRAY = 0x8001
    CMD_CAPTURE, CMD_FULL, CMD_HISTORY, CMD_SETTINGS, CMD_QUIT = 1, 2, 3, 4, 5
    CMD_THEME, CMD_STARTUP = 6, 7
    CMD_RESTART, CMD_DATA, CMD_ACHIEVEMENTS = 8, 9, 10

    def __init__(self, tip: str, on_command):
        self.on_command = on_command
        self.hwnd = None
        self._tid = 0
        self._thread = None
        self._tip = tip
        self.ok = False
        try:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        except Exception:
            log("托盘线程启动失败：\n" + traceback.format_exc())

    # ---------- 内部 ----------
    def _run(self) -> None:
        try:
            self._tid = KERNEL32.GetCurrentThreadId()
            ex = 0
            # 用真实的隐藏窗口（不是 message-only），托盘 API 对前者更友好
            self.hwnd = USER32.CreateWindowExW(
                ex, "STATIC", "SnapAskTray", 0x80000000, 0, 0, 0, 0, None,
                None, None, None)
            if not self.hwnd:
                log("托盘窗口创建失败")
                return
            # Explorer may send notifications synchronously, bypassing GetMessage.
            # Forward them to our queue and show the menu outside the callback.
            comctl = ctypes.WinDLL("comctl32")
            proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
            comctl.SetWindowSubclass.argtypes = [wintypes.HWND, proc_type, ctypes.c_size_t, ctypes.c_size_t]
            comctl.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            comctl.DefSubclassProc.restype = ctypes.c_ssize_t

            @proc_type
            def notify(hwnd, message, wp, lp, subclass, ref):
                if message == self.WM_TRAY:
                    USER32.PostThreadMessageW(self._tid, message, wp, lp)
                    return 0
                return comctl.DefSubclassProc(hwnd, message, wp, lp)

            if not comctl.SetWindowSubclass(self.hwnd, notify, 1, 0):
                log("托盘窗口子类化失败，使用队列通知")
            icon = 0
            for path in (RES_DIR / "icon.ico", BASE_DIR / "icon.ico"):
                try:
                    if path.exists():
                        icon = USER32.LoadImageW(None, str(path), 1, 0, 0, 0x10)
                        if icon:
                            break
                except Exception:
                    log("加载托盘图标失败：\n" + traceback.format_exc())
            if not icon:
                try:
                    icon = USER32.LoadIconW(None, ctypes.c_void_p(32512))
                except Exception:
                    icon = 0
            log(f"托盘图标句柄: {icon}")

            self._nid = _NOTIFYICONDATAW()
            self._nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            self._nid.hWnd = self.hwnd
            self._nid.uID = 1
            self._nid.uFlags = 0x1 | 0x2 | 0x4          # MESSAGE | ICON | TIP
            self._nid.uCallbackMessage = self.WM_TRAY
            self._nid.hIcon = icon
            try:
                self._nid.szTip = self._tip[:120]
            except Exception:
                pass
            log(f"进程完整性级别: {_integrity_level()}")
            self.ok = False
            for attempt in range(4):
                self.ok = bool(SHELL32.Shell_NotifyIconW(0, ctypes.byref(self._nid)))
                if self.ok:
                    break
                log(f"托盘添加失败（第 {attempt + 1} 次），错误码 {ctypes.get_last_error()}")
                time.sleep(0.4)
            log(f"托盘图标已添加: {self.ok}")
            if not self.ok:
                # 有时 Explorer 的托盘还没准备好，稍后再试一次
                for delay in (5000, 15000):
                    time.sleep(delay / 1000.0)
                    if SHELL32.Shell_NotifyIconW(0, ctypes.byref(self._nid)):
                        self.ok = True
                        log("托盘图标补挂成功")
                        break

            msg = wintypes.MSG()
            while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self.WM_TRAY:
                    low = msg.lParam & 0xFFFF
                    if low == 0x0202:                # WM_LBUTTONUP
                        self._emit("capture")
                    elif low in (0x0205, 0x007B):    # WM_RBUTTONUP / WM_CONTEXTMENU
                        self._menu()
                else:
                    USER32.DispatchMessageW(ctypes.byref(msg))
            try:
                SHELL32.Shell_NotifyIconW(2, ctypes.byref(self._nid))   # NIM_DELETE
            except Exception:
                pass
        except Exception:
            log("托盘线程异常：\n" + traceback.format_exc())
        finally:
            if self.hwnd:
                USER32.DestroyWindow(self.hwnd)
                self.hwnd = None

    def _emit(self, cmd: str) -> None:
        try:
            self.on_command(cmd)
        except Exception:
            log("托盘命令失败：\n" + traceback.format_exc())

    def _menu(self) -> None:
        menu = None
        try:
            USER32.SetForegroundWindow(self.hwnd)
            menu = USER32.CreatePopupMenu()
            if not menu:
                raise ctypes.WinError(ctypes.get_last_error())
            shortcut = getattr(self, "capture_key", "")
            capture = "框选截图" + ("\t" + shortcut.upper() if shortcut else "")
            is_dark = bool(getattr(self, "is_dark", False))
            startup_on = bool(getattr(self, "startup_on", False))
            for text, cid in ((capture, self.CMD_CAPTURE),
                              ("全屏截图", self.CMD_FULL),
                              ("", 0),
                              ("对话历史", self.CMD_HISTORY),
                              ("我的成就", self.CMD_ACHIEVEMENTS),
                              ("打开数据目录", self.CMD_DATA),
                              ("设置", self.CMD_SETTINGS),
                              ("", 0),
                              ("切换到浅色主题" if is_dark else "切换到深色主题",
                               self.CMD_THEME),
                              ("开机启动", self.CMD_STARTUP),
                              ("", 0),
                              ("重启 SnapAsk", self.CMD_RESTART),
                              ("退出 SnapAsk", self.CMD_QUIT)):
                if cid == 0:
                    USER32.AppendMenuW(menu, 0x800, 0, None)     # MF_SEPARATOR
                elif cid == self.CMD_STARTUP:
                    # MF_CHECKED = 0x8
                    USER32.AppendMenuW(menu, 0x8 if startup_on else 0, cid, text)
                else:
                    USER32.AppendMenuW(menu, 0, cid, text)
            pt = wintypes.POINT()
            USER32.GetCursorPos(ctypes.byref(pt))
            cmd = USER32.TrackPopupMenu(menu, 0x100 | 0x2, pt.x, pt.y, 0,
                                        self.hwnd, None)
            USER32.PostMessageW(self.hwnd, 0, 0, 0)
            mapping = {self.CMD_CAPTURE: "capture", self.CMD_FULL: "fullscreen",
                       self.CMD_HISTORY: "history", self.CMD_SETTINGS: "settings",
                       self.CMD_QUIT: "quit", self.CMD_THEME: "theme",
                       self.CMD_STARTUP: "startup", self.CMD_RESTART: "restart",
                       self.CMD_DATA: "data", self.CMD_ACHIEVEMENTS: "achievements"}
            if cmd in mapping:
                self._emit(mapping[cmd])
        except Exception:
            log("托盘菜单失败：\n" + traceback.format_exc())
        finally:
            if menu:
                USER32.DestroyMenu(menu)

    def destroy(self) -> None:
        try:
            if self.hwnd:
                USER32.PostMessageW(self.hwnd, 0x0012, 0, 0)   # WM_QUIT
        except Exception:
            pass
        self.ok = False
class HotkeyThread(threading.Thread):
    """独立线程跑 RegisterHotKey + 消息循环。"""

    def __init__(self, bindings, out_q: queue.Queue):
        super().__init__(daemon=True)
        self.bindings = bindings  # [(id, mods, vk, label)]
        self.q = out_q
        self.tid = None

    def run(self) -> None:
        self.tid = KERNEL32.GetCurrentThreadId()
        try:
            self._loop()
        except Exception:
            log("热键线程异常退出：\n" + traceback.format_exc())

    def _loop(self) -> None:
        for hid, mods, vk, label in self.bindings:
            if not USER32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk):
                self.q.put(("hotkey_fail", label))
        msg = wintypes.MSG()
        while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                self.q.put(("hotkey", msg.wParam))
        for hid, *_ in self.bindings:
            USER32.UnregisterHotKey(None, hid)

    def stop(self) -> None:
        if self.tid:
            USER32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


def clipboard_get_text() -> str | None:
    """没有纯文本时返回空串，暂时无法打开剪贴板时返回 None 以便重试。"""
    try:
        if not USER32.OpenClipboard(None):
            return None
        try:
            handle = USER32.GetClipboardData(13)      # CF_UNICODETEXT
            if not handle:
                return ""
            ptr = KERNEL32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr) or ""
            finally:
                KERNEL32.GlobalUnlock(handle)
        finally:
            USER32.CloseClipboard()
    except Exception:
        return ""


def text_to_image(text: str, max_chars: int = 4000) -> "Image.Image":
    """把复制来的纯文本排成一张白底图片，走截图提问/翻译流程。"""
    text = (text or "").strip()[:max_chars]
    font = None
    for name in ("msyh.ttc", "simhei.ttf", "simsun.ttc"):
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            try:
                font = ImageFont.truetype(str(path), max(14, S(19)))
                break
            except Exception:
                font = None
    if font is None:
        font = ImageFont.load_default()
    width = S(880)
    margin = S(24)
    line_h = max(20, S(29))
    blank = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = []
    for para in text.splitlines():
        if not para.strip():
            lines.append("")
            continue
        cur = ""
        for ch in para:
            try:
                too_long = blank.textlength(cur + ch, font=font) > width
            except Exception:
                too_long = len(cur) > 80
            if too_long and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
    if not lines:
        lines = [""]
    lines = lines[:60]
    height = margin * 2 + line_h * len(lines)
    img = Image.new("RGB", (width + margin * 2, height), "#ffffff")
    draw = ImageDraw.Draw(img)
    y = margin
    for line in lines:
        if line:
            draw.text((margin, y), line, font=font, fill="#1b1f24")
        y += line_h
    return img


def copy_image_to_clipboard(img: Image.Image) -> None:
    """把 PIL 图片放进剪贴板（CF_DIB，自下而上 32 位）。"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    raw = rgb.tobytes()
    rows = []
    for y in range(h - 1, -1, -1):
        line = raw[y * w * 3:(y + 1) * w * 3]
        px = bytearray(w * 4)
        px[0::4] = line[2::3]
        px[1::4] = line[1::3]
        px[2::4] = line[0::3]
        px[3::4] = b"\xff" * w
        rows.append(bytes(px))
    pixels = b"".join(rows)
    header = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    data = header + pixels

    hmem = KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    ptr = KERNEL32.GlobalLock(hmem)
    ctypes.memmove(ptr, data, len(data))
    KERNEL32.GlobalUnlock(hmem)
    if USER32.OpenClipboard(None):
        USER32.EmptyClipboard()
        USER32.SetClipboardData(CF_DIB, hmem)
        USER32.CloseClipboard()


# --------------------------------------------------------------------------
# DeepSeek 客户端
# --------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class OllamaClient:
    """本地 ollama 兜底：断网或没配 Key 时也能用（需要本地已装模型）。"""

    def __init__(self, base: str, model: str):
        self.base = (base or "http://127.0.0.1:11434").rstrip("/")
        self.model = model or "qwen2.5vl:7b"
        self.key = "local"
        self.max_tokens = 2048

    @staticmethod
    def _to_ollama(messages) -> list:
        out = []
        for m in messages:
            content = m.get("content")
            if isinstance(content, str):
                out.append({"role": m["role"], "content": content})
                continue
            texts, images = [], []
            for part in content or []:
                if part.get("type") == "text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    if url.startswith("data:") and "," in url:
                        images.append(url.split(",", 1)[1])
            item = {"role": m["role"], "content": "\n".join(texts)}
            if images:
                item["images"] = images
            out.append(item)
        return out

    def chat_stream(self, messages, on_delta, cancel):
        payload = {"model": self.model, "messages": self._to_ollama(messages),
                   "stream": True}
        try:
            with requests.post(f"{self.base}/api/chat", json=payload,
                               stream=True, timeout=(10, 300)) as resp:
                if resp.status_code != 200:
                    raise ApiError(f"本地模型返回 HTTP {resp.status_code}")
                usage = {}
                for raw in resp.iter_lines(decode_unicode=True):
                    if cancel is not None and cancel.is_set():
                        break
                    if not raw:
                        continue
                    try:
                        obj = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    piece = (obj.get("message") or {}).get("content") or ""
                    if piece:
                        on_delta(piece)
                    if obj.get("done"):
                        usage = {"total_tokens": obj.get("eval_count", 0)}
                        break
                return "", usage
        except requests.RequestException as exc:
            raise ApiError(f"本地模型连接失败：{exc}（确认 ollama serve 已启动）")

    def list_models(self) -> list:
        try:
            resp = requests.get(f"{self.base}/api/tags", timeout=1.5)
            if resp.status_code == 200:
                return [m.get("name") for m in resp.json().get("models", [])
                        if m.get("name")]
        except Exception:
            pass
        return []


def ollama_available(base: str) -> bool:
    try:
        return requests.get(f"{(base or 'http://127.0.0.1:11434').rstrip('/')}/api/tags",
                            timeout=0.6).status_code == 200
    except Exception:
        return False


class DeepSeekClient:
    def __init__(self, key: str, base: str, model: str, max_tokens: int):
        self.key = key
        self.base = base.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens

    def chat_stream(self, messages, on_delta, cancel: threading.Event):
        """流式请求，返回 (完整文本, usage dict)。"""
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self.max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        text_parts: list[str] = []
        usage = {}
        try:
            with requests.post(
                f"{self.base}/chat/completions",
                headers=headers,
                json=payload,
                stream=True,
                timeout=(15, 180),
            ) as resp:
                if resp.status_code != 200:
                    raise ApiError(friendly_http_error(resp), resp.status_code)
                for line in resp.iter_lines(decode_unicode=True):
                    if cancel.is_set():
                        break
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("usage"):
                        usage = obj["usage"]
                    for ch in obj.get("choices") or []:
                        delta = ch.get("delta") or {}
                        piece = delta.get("content")
                        if piece:
                            text_parts.append(piece)
                            on_delta(piece)
        except requests.Timeout:
            raise ApiError("请求超时 —— 检查网络/代理，或把 image_max_px 调小")
        except requests.RequestException as e:
            msg = str(e)
            if "reset" in msg.lower() or "aborted" in msg.lower():
                raise ApiError("连接被重置 —— 代理/防火墙可能拦截了 api.deepseek.com")
            raise ApiError(f"网络错误：{msg}")
        return "".join(text_parts), usage


    def list_models(self) -> list:
        try:
            resp = requests.get(f"{self.base}/models",
                                headers={"Authorization": f"Bearer {self.key}"},
                                timeout=6)
            if resp.status_code == 200:
                data = resp.json().get("data") or []
                ids = [str(m.get("id")) for m in data if m.get("id")]
                if ids:
                    return ids
        except Exception:
            log("获取模型列表失败：\n" + traceback.format_exc())
        return []

    def json_completion(self, messages, max_tokens: int = 1200) -> dict:
        """非流式 + JSON 输出，用于翻译这类结构化小任务。"""
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.key}",
                   "Content-Type": "application/json"}
        try:
            resp = requests.post(f"{self.base}/chat/completions", headers=headers,
                                 json=payload, timeout=(15, 60))
        except requests.Timeout:
            raise ApiError("翻译超时，请稍后重试")
        except requests.RequestException as e:
            raise ApiError(f"网络错误：{e}")
        if resp.status_code == 400:
            # 有些部署不支持 response_format，退回普通输出
            payload.pop("response_format", None)
            resp = requests.post(f"{self.base}/chat/completions", headers=headers,
                                 json=payload, timeout=(15, 60))
        if resp.status_code != 200:
            raise ApiError(friendly_http_error(resp), resp.status_code)
        try:
            content = resp.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError):
            raise ApiError("返回格式异常")
        return parse_json_loose(content)

    def ocr_image(self, image):
        """识别文字；图里有数学公式时同时给出 LaTeX。返回 dict。"""
        prompt = (
            "识别图片中的全部文字，按原有换行原样输出；如果图中包含数学公式，"
            "把公式在文字中的位置写成占位符 [公式1]、[公式2]…，并给出对应的 LaTeX。"
            "只输出 JSON，不要任何解释，字段固定为："
            '{"text": "识别到的文字（公式位置用 [公式N] 占位）", '
            '"formulas": [{"index": 1, "latex": "LaTeX 代码"}]}'
            "；没有公式时 formulas 给空数组。"
        )
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_to_data_url(image),
                                                "detail": "original"}},
        ]
        data = self.json_completion([{"role": "user", "content": content}],
                                    max_tokens=1600)
        text = str(data.get("text") or "").strip()
        if not text:
            raise ApiError("没有识别到文字")
        formulas = []
        for item in (data.get("formulas") or []):
            try:
                latex = str(item.get("latex") or "").strip()
                if latex:
                    formulas.append(latex)
            except Exception:
                continue
        return {"text": text, "formulas": formulas}

    def translate_image(self, image, target: str = "") -> dict:
        target = (target or "").strip()
        auto = target in ("", "自动", "auto", "Auto")
        if auto:
            rule = "原文是中文就翻成英文，其他语言一律翻成中文。"
        else:
            rule = f"一律翻译成{target}（即使原文已经是{target}，也要给出更自然的{target}表达）。"
        prompt = (
            "你是翻译工具。第一步：识别图片中的全部文字，保留原有换行与标点；"
            f"第二步：翻译它——{rule}"
            "只输出 JSON，不要任何解释，字段固定为："
            '{"lang": "原文语言（中文/英文/日文…）", "original": "识别出的原文", '
            '"translation": "译文"}'
        )
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_to_data_url(image),
                                                "detail": "original"}},
        ]
        data = self.json_completion([{"role": "user", "content": content}], max_tokens=800)
        original = str(data.get("original") or "").strip()
        translation = str(data.get("translation") or "").strip()
        if not translation:
            raise ApiError("没有拿到译文，换个区域再试")
        return {"lang": str(data.get("lang") or "").strip() or "原文",
                "original": original, "translation": translation}


def punch_hole(hwnd, w: int, h: int, cut=None) -> None:
    """把窗口区域挖掉 cut（窗口坐标），让选区里透出未压暗的桌面。"""
    try:
        full = GDI32.CreateRectRgn(0, 0, int(w), int(h))
        if cut:
            x1, y1, x2, y2 = [int(v) for v in cut]
            x1 = max(0, x1 + 1)
            y1 = max(0, y1 + 1)
            x2 = min(int(w), x2 - 1)
            y2 = min(int(h), y2 - 1)
            if x2 - x1 > 2 and y2 - y1 > 2:
                inner = GDI32.CreateRectRgn(x1, y1, x2, y2)
                GDI32.CombineRgn(full, full, inner, RGN_DIFF)
                GDI32.DeleteObject(inner)
        USER32.SetWindowRgn(hwnd, full, True)
    except Exception:
        log("挖孔失败：\n" + traceback.format_exc())


_ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _enum_windows() -> list:
    out = []

    def cb(hwnd, _lp):
        out.append(hwnd)
        return True

    USER32.EnumWindows(_ENUM_PROC(cb), 0)
    return out


def deepest_window_at(x: int, y: int, exclude=()) -> tuple | None:
    """返回 (hwnd, rect)：屏幕坐标 (x,y) 处最上层的可见窗口，尽量下钻到子控件。"""
    try:
        for hwnd in _enum_windows():
            if hwnd in exclude:
                continue
            if not USER32.IsWindowVisible(hwnd) or USER32.IsIconic(hwnd):
                continue
            r = wintypes.RECT()
            if not USER32.GetWindowRect(hwnd, ctypes.byref(r)):
                continue
            if not (r.left <= x < r.right and r.top <= y < r.bottom):
                continue
            if r.right - r.left < 4 or r.bottom - r.top < 4:
                continue
            cur = hwnd
            for _ in range(6):
                pt = wintypes.POINT(x, y)
                USER32.ScreenToClient(cur, ctypes.byref(pt))
                child = USER32.ChildWindowFromPointEx(
                    cur, pt, CWP_SKIPINVISIBLE | CWP_SKIPTRANSPARENT)
                if not child or child == cur:
                    break
                cur = child
            rr = wintypes.RECT()
            USER32.GetWindowRect(cur, ctypes.byref(rr))
            if rr.right - rr.left < 4 or rr.bottom - rr.top < 4:
                continue
            return cur, (rr.left, rr.top, rr.right, rr.bottom)
    except Exception:
        log(traceback.format_exc())
    return None


class CaptureOverlay(tk.Toplevel):
    """全屏冻结画面 + 框选。窗口常驻复用，只在启动时创建一次。"""

    def __init__(self, master):
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#000000")

        self.vx = USER32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        self.vy = USER32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        self.vw = USER32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        self.vh = USER32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        self.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")

        cv = tk.Canvas(self, width=self.vw, height=self.vh, highlightthickness=0,
                       bd=0, bg="#000000", cursor="crosshair")
        cv.pack(fill="both", expand=True)
        self.canvas = cv

        # 悬停高亮：整个窗口/控件的外框
        self.hover_fill = cv.create_rectangle(0, 0, 0, 0, outline="",
                                              fill=C["accent"], stipple="gray12",
                                              state="hidden")
        self.hover_rect = cv.create_rectangle(0, 0, 0, 0, outline=C["accent"],
                                              width=S(2), state="hidden")
        self.hover_bg = cv.create_rectangle(0, 0, 0, 0, outline="", fill="#0f1115",
                                            stipple="gray50", state="hidden")
        self.hover_text = cv.create_text(0, 0, text="", anchor="nw", fill="#ffffff",
                                         font=(FONT_UI, F(11)), state="hidden")

        self.image = Image.new("RGB", (self.vw, self.vh), "#000000")
        self.photo = ImageTk.PhotoImage(self.image)
        self.image_item = cv.create_image(0, 0, image=self.photo, anchor="nw")

        self.clear_item = cv.create_image(0, 0, anchor="nw", state="hidden")
        self._clear_photo = None
        self._clear_rect = None
        self._dim_photo = None
        self._alpha = None
        self.dims = [
            cv.create_rectangle(0, 0, 0, 0, fill="#000000", outline="", stipple="gray50")
            for _ in range(4)
        ]
        cv.coords(self.dims[0], 0, 0, self.vw, self.vh)

        self.ch_v = cv.create_line(0, 0, 0, 0, fill=C["accent"], width=1, state="hidden")
        self.ch_h = cv.create_line(0, 0, 0, 0, fill=C["accent"], width=1, state="hidden")

        self.sel_white = cv.create_rectangle(0, 0, 0, 0, outline="#ffffff", width=1,
                                             state="hidden")
        self.sel = cv.create_rectangle(0, 0, 0, 0, outline=C["accent"],
                                       width=max(2, S(2)), state="hidden")
        self.handles = [
            cv.create_rectangle(0, 0, 0, 0, fill="#ffffff", outline=C["accent"],
                                width=1, state="hidden")
            for _ in range(4)
        ]

        self.badge = round_rect(cv, 0, 0, 0, 0, S(7), fill="#0f1115", outline="",
                                state="hidden")
        self.badge_text = cv.create_text(0, 0, text="", anchor="nw", state="hidden",
                                         fill="#ffffff", font=(FONT_UI, F(12)))
        self._badge_size = ""
        self._badge_dim = (S(90), S(20))

        self.hint_text = cv.create_text(self.vw // 2, S(46), text=DEFAULT_HINT,
                                        fill=C["text"], font=(FONT_UI, F(13)),
                                        anchor="center")
        self.hint_pill = round_rect(cv, 0, 0, 0, 0, S(14), fill="#ffffff",
                                    outline=C["border"])
        self._layout_hint()

        self.loupe_size = S(104)
        self.loupe = [round_rect(cv, 0, 0, 0, 0, S(12), fill="#ffffff",
                                 outline=C["border"], state="hidden")]
        self.loupe_img = cv.create_image(0, 0, anchor="nw", state="hidden")
        self.loupe_v = cv.create_line(0, 0, 0, 0, fill=C["accent"], width=1, state="hidden")
        self.loupe_h = cv.create_line(0, 0, 0, 0, fill=C["accent"], width=1, state="hidden")
        self._loupe_photo = None

        self.start = None
        self.dragging = False
        self.magnifier_on = True
        self.guides_on = False      # 十字参考线不画：系统原生 crosshair 才跟手
        self._dim_mode = False
        self._mx = self.vw // 2
        self._my = self.vh // 2
        self._pending = None
        self._on_done = None
        self._on_cancel = None
        self._active = False

        cv.bind("<Motion>", self._on_motion)
        cv.bind("<ButtonPress-1>", self._on_press)
        cv.bind("<B1-Motion>", self._on_drag)
        cv.bind("<ButtonRelease-1>", self._on_release)
        cv.bind("<Button-3>", lambda e: self._cancel())
        cv.bind("<Double-Button-1>", self._select_all)
        self.bind("<Escape>", lambda e: self._cancel())
        self.bind("<Control-Shift-L>", lambda e: self._longshot())

    # ---------------- 复用：显示 / 收起 ----------------
    def show_dim(self, on_done, on_cancel, hint=None, on_longshot=None) -> None:
        """不预抓屏：整窗半透明压暗，松手后再按选区抓图。"""
        self._dim_mode = True
        self.image = None
        self.magnifier_on = False
        self._on_done = on_done
        self._on_cancel = on_cancel
        self.on_longshot = on_longshot
        self._active = True
        self.start = None
        self.dragging = False
        self._badge_size = ""

        cv = self.canvas
        cv.itemconfigure(self.image_item, state="hidden")
        for item in self.dims:
            cv.itemconfigure(item, state="hidden")
        cv.itemconfigure(self.hint_text, text=hint or DEFAULT_HINT)
        self._layout_hint()
        for item in (self.ch_v, self.ch_h, self.sel, self.sel_white, self.badge,
                     self.badge_text, *self.handles,
                     self.loupe[0], self.loupe_img, self.loupe_v, self.loupe_h):
            cv.itemconfigure(item, state="hidden")

        self.set_click_through(False)
        if self._alpha != 0.45:
            self.attributes("-alpha", 0.45)
            self._alpha = 0.45
        try:
            self.update_idletasks()      # 先把首帧画完，避免出现"半成品"的一帧
        except tk.TclError:
            pass
        try:
            px, py = self.winfo_pointerxy()
            self._mx, self._my = px - self.vx, py - self.vy
        except tk.TclError:
            pass
        self.deiconify()
        self.lift()
        self.focus_force()
        self._apply()

    def show(self, image, on_done, on_cancel, magnifier=True, hint=None,
             on_longshot=None) -> None:
        self._dim_mode = False
        self.set_click_through(False)
        if self._alpha != 1.0:
            self.attributes("-alpha", 1.0)
            self._alpha = 1.0
        self.canvas.itemconfigure(self.image_item, state="normal")
        for item in self.dims:
            self.canvas.itemconfigure(item, state="normal")
        self.image = image
        self.magnifier_on = magnifier
        self._on_done = on_done
        self._on_cancel = on_cancel
        self.on_longshot = on_longshot
        self._active = True
        self.start = None
        self.dragging = False
        self._badge_size = ""
        self._hover_bbox = None
        self._hover_pt = None
        self._hover_last = None
        self._hover_t = 0.0
        try:
            self.canvas.itemconfigure(self.hover_rect, state="hidden")
            self.canvas.itemconfigure(self.hover_text, state="hidden")
        except tk.TclError:
            pass

        t_a = time.perf_counter()
        self.photo = ImageTk.PhotoImage(image)
        try:
            from PIL import ImageEnhance
            dimmed = ImageEnhance.Brightness(image).enhance(0.45)
            self._dim_photo = ImageTk.PhotoImage(dimmed)
        except Exception:
            self._dim_photo = self.photo
        self.canvas.itemconfigure(self.image_item,
                                  image=self._dim_photo or self.photo)
        for item in self.dims:
            self.canvas.itemconfigure(item, fill="", outline="")
        self.canvas.itemconfigure(self.clear_item, state="hidden")
        t_b = time.perf_counter()

        self.canvas.itemconfigure(self.hint_text, text=hint or DEFAULT_HINT)
        self._layout_hint()

        cv = self.canvas
        for item in (self.ch_v, self.ch_h, self.sel, self.sel_white, self.badge,
                     self.badge_text, *self.handles):
            cv.itemconfigure(item, state="hidden")
        for item in (self.loupe[0], self.loupe_img, self.loupe_v, self.loupe_h):
            cv.itemconfigure(item, state="hidden")
        cv.coords(self.dims[0], 0, 0, self.vw, self.vh)
        for item in self.dims[1:]:
            cv.coords(item, 0, 0, 0, 0)

        try:
            px, py = self.winfo_pointerxy()
            self._mx, self._my = px - self.vx, py - self.vy
        except tk.TclError:
            pass

        self.deiconify()
        self.lift()
        t_c = time.perf_counter()
        self.focus_force()
        self._apply()
        log("遮罩分段: 图像=%.0fms 映射=%.0fms 前台+首帧=%.0fms" % (
            (t_b - t_a) * 1000, (t_c - t_b) * 1000, (time.perf_counter() - t_c) * 1000))

    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000

    def _hwnd(self) -> int:
        try:
            return USER32.GetParent(self.winfo_id()) or self.winfo_id()
        except tk.TclError:
            return 0

    def set_click_through(self, on: bool) -> None:
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            ex = USER32.GetWindowLongW(hwnd, -20)
            if on:
                ex |= (self.WS_EX_LAYERED | self.WS_EX_TRANSPARENT
                       | self.WS_EX_TOOLWINDOW | self.WS_EX_NOACTIVATE)
            else:
                ex &= ~self.WS_EX_TRANSPARENT
            USER32.SetWindowLongW(hwnd, -20, ex)
        except Exception:
            log("切换穿透失败：\n" + traceback.format_exc())

    def prewarm(self) -> None:
        """提前把全屏遮罩映射出来（全透明 + 鼠标穿透），避免每次截图重新上屏造成撕裂。"""
        try:
            self.attributes("-alpha", 0.0)
            self._alpha = 0.0
            self.deiconify()
            self.update_idletasks()
            self.set_click_through(True)
            self.update_idletasks()
            self._prewarmed = True
        except Exception:
            log("遮罩预热失败：\n" + traceback.format_exc())

    def _layout_hint(self) -> None:
        cv = self.canvas
        box = cv.bbox(self.hint_text)
        if box:
            cv.coords(self.hint_pill, *_round_pts(box[0] - S(20), box[1] - S(11),
                                                  box[2] + S(20), box[3] + S(11), S(14)))
            cv.tag_lower(self.hint_pill, self.hint_text)

    def _hide_self(self) -> None:
        try:
            self.canvas.itemconfigure(self.clear_item, state="hidden")
            self._clear_rect = None
        except tk.TclError:
            pass
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            punch_hole(hwnd, self.vw, self.vh, None)
            USER32.ReleaseCapture()
        except Exception:
            pass
        self._active = False
        self._on_done = None
        self._on_cancel = None
        if self._pending is not None:
            try:
                self.after_cancel(self._pending)
            except tk.TclError:
                pass
            self._pending = None
        try:
            if getattr(self, "_prewarmed", False):
                self.attributes("-alpha", 0.0)
                self._alpha = 0.0
                self.set_click_through(True)
            else:
                self.withdraw()
        except tk.TclError:
            pass


    # ---------------- 交互 ----------------
    def _schedule(self) -> None:
        if self._pending is None:
            self._pending = self.after(12, self._apply)

    def _on_motion(self, e) -> None:
        self._mx, self._my = e.x, e.y
        self._schedule()

    def _apply(self) -> None:
        self._pending = None
        if not self._active or not alive(self):
            return
        if self.dragging and self.start:
            self._apply_drag(self._mx, self._my)
        else:
            self._draw_crosshair(self._mx, self._my)
            self._update_hover(self._mx, self._my)
            self._update_loupe(self._mx, self._my)

    def _show_clear(self, x1, y1, x2, y2) -> None:
        """把选区内恢复成原本亮度，做出 Windows 截图那种「内亮外暗」。"""
        if self.image is None:
            return                    # 快速模式没有冻结画面，靠挖孔实现内亮外暗
        try:
            w, h = int(x2 - x1), int(y2 - y1)
            if w < 3 or h < 3:
                self.canvas.itemconfigure(self.clear_item, state="hidden")
                self._clear_rect = None
                return
            rect = (x1, y1, x2, y2)
            last = self._clear_rect
            if last and abs(last[2] - x2) < 2 and abs(last[3] - y2) < 2 \
                    and abs(last[0] - x1) < 2 and abs(last[1] - y1) < 2:
                return
            now = time.perf_counter()
            if last and now - getattr(self, "_clear_t", 0) < 0.035:
                # 位置先跟上，图像稍后更新
                self.canvas.coords(self.clear_item, x1, y1)
                return
            self._clear_t = now
            crop = self.image.crop((int(x1), int(y1), int(x1) + w, int(y1) + h))
            self._clear_photo = ImageTk.PhotoImage(crop)
            self._clear_rect = rect
            self.canvas.itemconfigure(self.clear_item, image=self._clear_photo,
                                      state="normal")
            self.canvas.coords(self.clear_item, x1, y1)
        except Exception:
            log("清晰区域绘制失败：\n" + traceback.format_exc())

    def _draw_crosshair(self, x, y) -> None:
        cv = self.canvas
        if not getattr(self, "guides_on", False):
            # 默认不画全屏引导线：靠系统原生 crosshair 光标（硬件合成，绝对跟手）
            if not getattr(self, "_guides_hidden", False):
                self._guides_hidden = True
                cv.itemconfigure(self.ch_v, state="hidden")
                cv.itemconfigure(self.ch_h, state="hidden")
            return
        self._guides_hidden = False
        if getattr(self, "_ch_last", None) != (x, y):
            self._ch_last = (x, y)
            cv.coords(self.ch_v, x, 0, x, self.vh)
            cv.coords(self.ch_h, 0, y, self.vw, y)
            cv.itemconfigure(self.ch_v, state="normal")
            cv.itemconfigure(self.ch_h, state="normal")

    def _update_hover(self, x, y) -> None:
        """鼠标悬停时高亮光标下的窗口或控件，单击直接选中。"""
        cv = self.canvas
        if not self._active or self._dim_mode:
            cv.itemconfigure(self.hover_rect, state="hidden")
            cv.itemconfigure(self.hover_text, state="hidden")
            self._hover_bbox = None
            return
        if self._hover_last and abs(self._hover_last[0] - x) < 3 \
                and abs(self._hover_last[1] - y) < 3:
            return
        now = time.perf_counter()
        if getattr(self, "_hover_t", 0) and now - self._hover_t < 0.05:
            return
        self._hover_t = now
        self._hover_last = (x, y)
        exclude = set()
        try:
            raw = self.winfo_id()
            exclude = {raw, USER32.GetParent(raw) or raw}
        except tk.TclError:
            pass
        found = deepest_window_at(self.vx + x, self.vy + y, exclude)
        if not found:
            for item in (self.hover_fill, self.hover_rect, self.hover_bg,
                         self.hover_text):
                cv.itemconfigure(item, state="hidden")
            self._hover_bbox = None
            return
        _hwnd, (l, t, r, b) = found
        x1, y1 = l - self.vx, t - self.vy
        x2, y2 = r - self.vx, b - self.vy
        self._hover_bbox = (max(0, x1), max(0, y1), min(self.vw, x2), min(self.vh, y2))
        cv.coords(self.hover_fill, *self._hover_bbox)
        cv.coords(self.hover_rect, *self._hover_bbox)
        cv.itemconfigure(self.hover_fill, state="normal")
        cv.itemconfigure(self.hover_rect, state="normal")
        label = f"{x2 - x1} × {y2 - y1}"
        cv.itemconfigure(self.hover_text, text=label, state="normal")
        bx, by = self._hover_bbox[0] + S(6), self._hover_bbox[1] + S(6)
        cv.coords(self.hover_text, bx, by)
        bb = cv.bbox(self.hover_text) or (bx, by, bx + 60, by + 18)
        cv.coords(self.hover_bg, bb[0] - S(5), bb[1] - S(3),
                  bb[2] + S(5), bb[3] + S(3))
        cv.itemconfigure(self.hover_bg, state="normal")
        cv.tag_lower(self.hover_bg, self.hover_text)
        cv.tag_lower(self.hover_fill, self.hover_rect)

    def _update_loupe(self, x, y) -> None:
        if not self.magnifier_on:
            return
        # 放大镜不用每帧都刷新：节流 70ms 且位移小于 3px 时跳过，
        # 图像用 PhotoImage.paste 复用同一个 Tk 对象（新建对象才是卡顿主因）
        now = time.perf_counter()
        last = getattr(self, "_loupe_last", None)
        if last and abs(last[0] - x) < 3 and abs(last[1] - y) < 3:
            return
        if last and now - getattr(self, "_loupe_t", 0) < 0.07:
            return
        self._loupe_t = now
        self._loupe_last = (x, y)

        cv = self.canvas
        size = self.loupe_size
        src = S(15)
        img = self.image
        x0 = max(0, min(img.width - src, x - src // 2))
        y0 = max(0, min(img.height - src, y - src // 2))
        try:
            crop = img.crop((x0, y0, x0 + src, y0 + src)).resize(
                (size, size), Image.NEAREST)
        except Exception:
            return
        if self._loupe_photo is None:
            self._loupe_photo = ImageTk.PhotoImage(crop)
        else:
            try:
                self._loupe_photo.paste(crop)
            except Exception:
                self._loupe_photo = ImageTk.PhotoImage(crop)

        ox = x + S(30)
        oy = y + S(30)
        if ox + size > self.vw - S(12):
            ox = x - size - S(30)
        if oy + size > self.vh - S(12):
            oy = y - size - S(30)
        ox = max(S(8), min(ox, self.vw - size - S(8)))
        oy = max(S(8), min(oy, self.vh - size - S(8)))

        cv.coords(self.loupe[0], ox, oy, ox + size, oy + size)
        cv.coords(self.loupe_img, ox, oy)
        cv.itemconfigure(self.loupe_img, image=self._loupe_photo, state="normal")
        mid = size // 2
        cv.coords(self.loupe_v, ox + mid, oy, ox + mid, oy + size)
        cv.coords(self.loupe_h, ox, oy + mid, ox + size, oy + mid)
        cv.itemconfigure(self.loupe[0], state="normal")
        cv.itemconfigure(self.loupe_v, state="normal")
        cv.itemconfigure(self.loupe_h, state="normal")
        cv.tag_lower(self.loupe[0], self.loupe_img)
        cv.tag_raise(self.loupe_img, self.loupe[0])
        cv.tag_raise(self.loupe_v, self.loupe_img)
        cv.tag_raise(self.loupe_h, self.loupe_v)

    def _on_press(self, e) -> None:
        if not self._active:
            return
        self.start = (e.x, e.y)
        self.dragging = True
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            USER32.SetCapture(hwnd)
        except Exception:
            pass
        cv = self.canvas
        cv.itemconfigure(self.ch_v, state="hidden")
        cv.itemconfigure(self.ch_h, state="hidden")
        for item in (self.hover_fill, self.hover_rect, self.hover_bg,
                     self.hover_text):
            cv.itemconfigure(item, state="hidden")
        for item in (self.loupe[0], self.loupe_img, self.loupe_v, self.loupe_h):
            cv.itemconfigure(item, state="hidden")
        for item in (self.sel, self.sel_white):
            cv.itemconfigure(item, state="normal")
        cv.coords(self.sel, e.x, e.y, e.x, e.y)
        cv.coords(self.sel_white, e.x, e.y, e.x, e.y)

    def _on_drag(self, e) -> None:
        if not self.start:
            return
        self._mx, self._my = e.x, e.y
        self._schedule()

    def _apply_drag(self, x, y) -> None:
        x0, y0 = self.start
        x1, y1 = min(x0, x), min(y0, y)
        x2, y2 = max(x0, x), max(y0, y)
        cv = self.canvas
        self._show_clear(x1, y1, x2, y2)
        cv.coords(self.sel, x1, y1, x2, y2)
        cv.coords(self.sel_white, x1 - 1, y1 - 1, x2 + 1, y2 + 1)

        W, H = self.vw, self.vh
        if self._dim_mode:
            return self._apply_drag_dim(x1, y1, x2, y2)
        cv.coords(self.dims[0], 0, 0, W, y1)
        cv.coords(self.dims[1], 0, y2, W, H)
        cv.coords(self.dims[2], 0, y1, x1, y2)
        cv.coords(self.dims[3], x2, y1, W, y2)

        hs = S(4)
        for item, (hx, hy) in zip(self.handles, ((x1, y1), (x2, y1), (x1, y2), (x2, y2))):
            cv.coords(item, hx - hs, hy - hs, hx + hs, hy + hs)
            cv.itemconfigure(item, state="normal")

        label = f"{x2 - x1} × {y2 - y1}"
        if label != self._badge_size:
            self._badge_size = label
            cv.itemconfigure(self.badge_text, text=label, anchor="nw")
            cv.coords(self.badge_text, 0, 0)
            bb = cv.bbox(self.badge_text)
            if bb:
                self._badge_dim = (bb[2] - bb[0], bb[3] - bb[1])
        tw, th = self._badge_dim
        padx, pady = S(10), S(6)
        bx = min(max(S(8), x2 - tw - padx), max(S(8), W - tw - padx * 2 - S(8)))
        by = y1 - th - pady * 2 - S(10)
        if by < S(8):
            by = y2 + S(10)
        cv.coords(self.badge_text, bx + padx, by + pady)
        cv.coords(self.badge, *_round_pts(bx, by, bx + tw + padx * 2,
                                          by + th + pady * 2, S(7)))
        for item in (self.badge, self.badge_text):
            cv.itemconfigure(item, state="normal")
        cv.tag_lower(self.badge, self.badge_text)

    def _apply_drag_dim(self, x1, y1, x2, y2) -> None:
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            punch_hole(hwnd, self.vw, self.vh, (x1, y1, x2, y2))
        except Exception:
            pass
        cv = self.canvas
        hs = S(4)
        for item, (hx, hy) in zip(self.handles, ((x1, y1), (x2, y1), (x1, y2), (x2, y2))):
            cv.coords(item, hx - hs, hy - hs, hx + hs, hy + hs)
            cv.itemconfigure(item, state="normal")
        label = f"{x2 - x1} × {y2 - y1}"
        if label != self._badge_size:
            self._badge_size = label
            cv.itemconfigure(self.badge_text, text=label, anchor="nw")
            cv.coords(self.badge_text, 0, 0)
            bb = cv.bbox(self.badge_text)
            if bb:
                self._badge_dim = (bb[2] - bb[0], bb[3] - bb[1])
        tw, th = self._badge_dim
        padx, pady = S(10), S(6)
        bx = min(max(S(8), x2 - tw - padx), max(S(8), self.vw - tw - padx * 2 - S(8)))
        by = y1 - th - pady * 2 - S(10)
        if by < S(8):
            by = y2 + S(10)
        cv.coords(self.badge_text, bx + padx, by + pady)
        cv.coords(self.badge, *_round_pts(bx, by, bx + tw + padx * 2,
                                          by + th + pady * 2, S(7)))
        for item in (self.badge, self.badge_text):
            cv.itemconfigure(item, state="normal")
        cv.tag_lower(self.badge, self.badge_text)

    def _on_release(self, e) -> None:
        if not self.start:
            return
        x0, y0 = self.start
        x1, y1 = min(x0, e.x), min(y0, e.y)
        x2, y2 = max(x0, e.x), max(y0, e.y)
        if x2 - x1 < S(6) or y2 - y1 < S(6):
            if self._hover_bbox:
                bbox = self._hover_bbox
                cb = self._on_done
                self._hide_self()
                if cb:
                    cb(bbox)
                return
            self._cancel()
            return
        bbox = (max(0, x1), max(0, y1), min(self.vw, x2), min(self.vh, y2))
        cb = self._on_done
        self._hide_self()
        if cb:
            cb(bbox)

    def _longshot(self) -> None:
        """按当前拖拽选区 / 悬停窗口 / 整屏 三选一交给长截图流程。"""
        if not self._active:
            return
        if self.dragging and self.start:
            x0, y0 = self.start
            x1, y1 = min(x0, self._mx), min(y0, self._my)
            x2, y2 = max(x0, self._mx), max(y0, self._my)
            bbox = (x1, y1, x2, y2) if x2 - x1 > S(20) and y2 - y1 > S(20) else None
        else:
            bbox = None
        bbox = bbox or self._hover_bbox or (0, 0, self.vw, self.vh)
        cb = getattr(self, "on_longshot", None)
        self._hide_self()
        if cb:
            cb(bbox)

    def _select_all(self, e) -> None:
        cb = self._on_done
        self._hide_self()
        if cb:
            cb((0, 0, self.vw, self.vh))

    def _cancel(self) -> None:
        cb = self._on_cancel
        self._hide_self()
        if cb:
            cb()


def _round_pts(x1, y1, x2, y2, r, steps=6):
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    for cx, cy, a0 in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0),
                       (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.extend([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`\n]+`|(?<!\*)\*(?!\*)[^*\n]+\*(?!\*))")


class MiniScroll(tk.Canvas):
    """细滚动条，替代原生 Scrollbar，视觉更接近 Harness。"""

    def __init__(self, master, command):
        super().__init__(master, width=S(9), bg=C["window"], highlightthickness=0, bd=0)
        self._command = command
        self.first, self.last = 0.0, 1.0
        self._drag = None
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self._redraw()

    def _span(self):
        h = max(1, self.winfo_height())
        top, bottom = self.first * h, self.last * h
        min_h = S(26)
        if bottom - top < min_h:
            mid = (top + bottom) / 2
            top, bottom = mid - min_h / 2, mid + min_h / 2
        return max(2.0, min(top, h - min_h)), min(h - 2, bottom)

    def _redraw(self):
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        t, b = self._span()
        round_rect(self, S(2), t, S(7), b, S(2.5), fill="#dcdfe4", outline="", tags="thumb")

    def _press(self, e):
        if self.last - self.first >= 0.999:
            return
        t, b = self._span()
        if t <= e.y <= b:
            self._drag = (e.y, self.first)
        else:
            h = max(1, self.winfo_height())
            self._command("moveto", max(0.0, min(1.0, e.y / h)))

    def _move(self, e):
        if not self._drag:
            return
        h = max(1, self.winfo_height())
        self._command("moveto", max(0.0, min(1.0, self._drag[1] + (e.y - self._drag[0]) / h)))


class CodeCard(tk.Canvas):
    """圆角底的代码块：Canvas 画抗锯齿圆角背景，内嵌只读文本。"""

    def __init__(self, master, code: str, width: int):
        mono = tkfont.Font(family=FONT_MONO, size=F(14))
        lh = max(1, mono.metrics("linespace"))
        padx, pady = S(16), S(12)
        avail = max(S(80), width - padx * 2)
        rows = 0
        for line in (code.split("\n") or [""]):
            wpx = mono.measure(line) if line else 0
            rows += max(1, -(-wpx // avail))
        height = max(lh + pady * 2, rows * lh + pady * 2)

        super().__init__(master, width=width, height=height, bg=C["window"],
                         highlightthickness=0, bd=0)
        self._bg_photo = rounded_photo(width, height, S(14), C["code_bg"], C["border"])
        self.create_image(0, 0, image=self._bg_photo, anchor="nw")

        self.body = tk.Text(
            self, bg=C["code_bg"], fg=C["text"], bd=0, highlightthickness=0,
            font=(FONT_MONO, F(14)), wrap="word", padx=0, pady=0, cursor="arrow",
            selectbackground="#ccdaff", selectforeground=C["text"],
        )
        self.create_window(padx, pady, anchor="nw", window=self.body,
                           width=width - padx * 2, height=height - pady * 2)
        self.body.insert("1.0", code)
        self.body.configure(state="disabled")
        self.body.bind("<MouseWheel>", self._wheel)

        self._code = code
        self.btn_copy = PillButton(self, "", self._copy_code, bg=C["panel2"],
                                   canvas_bg=C["code_bg"], outline=C["border"],
                                   hover=C["hover"], fg=C["dim"], padx=0,
                                   height=S(22), radius=S(11), min_width=S(22),
                                   image=copy_icon(S(12)))
        try:
            ToolTip(self.btn_copy, "复制代码")
        except Exception:
            pass
        self.create_window(width - S(10), S(8), anchor="ne", window=self.btn_copy)

    def _copy_code(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self._code)
        try:
            self.btn_copy.itemconfigure(self.btn_copy._bg_item,
                                        image=self.btn_copy._img_hover)
            self.after(900, lambda: self.btn_copy.itemconfigure(
                self.btn_copy._bg_item, image=self.btn_copy._img))
        except tk.TclError:
            pass

    def _wheel(self, event):
        outer = getattr(self, "outer_text", None)
        if outer is not None:
            outer.yview_scroll(int(-event.delta / 120), "units")
        return "break"


class MarkdownView(tk.Frame):
    def __init__(self, master, **kw):
        super().__init__(master, bg=C["window"], **kw)
        self.text = tk.Text(
            self, bg=C["window"], fg=C["text"], bd=0, highlightthickness=0, height=6,
            wrap="word", padx=S(28), pady=S(14), insertwidth=0,
            font=(FONT_UI, F(16)), spacing1=S(4), spacing3=S(9),
            selectbackground="#ccdaff", selectforeground=C["text"],
            inactiveselectbackground="#dbe4ff",
        )
        self.sb = MiniScroll(self, self.text.yview)
        self.sb.pack(side="right", fill="y", padx=(0, S(8)), pady=S(10))
        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=self.sb.set)
        self.text.bind("<MouseWheel>", self._on_wheel)

        self.use_cards = True
        self._at_bottom = True
        self.text.bind("<Button-1>", lambda e: self.after(30, self._check_bottom),
                       add="+")
        self._last_md = ""
        self._has_cards = False
        self._resize_job = None
        self.text.bind("<Configure>", self._on_text_configure, add="+")

        self._tags()
        self.text.configure(state="disabled")

    def _check_bottom(self) -> None:
        try:
            self._at_bottom = self.text.yview()[1] > 0.985
        except tk.TclError:
            pass

    def is_at_bottom(self) -> bool:
        try:
            return self.text.yview()[1] > 0.985
        except tk.TclError:
            return True

    def scroll_to_bottom(self) -> None:
        try:
            self.text.yview_moveto(1.0)
            self._at_bottom = True
        except tk.TclError:
            pass

    def _on_text_configure(self, _e=None) -> None:
        if not self._has_cards:
            return
        if self._resize_job:
            try:
                self.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        self._resize_job = self.after(220, self._rerender)

    def _rerender(self) -> None:
        self._resize_job = None
        self.render(self._last_md)

    def _code_width(self) -> int:
        w = self.text.winfo_width()
        if w <= 10:
            w = S(680)
        return max(S(240), w - S(28) * 2 - S(26))

    def _on_wheel(self, e):
        self.text.yview_scroll(int(-e.delta / 120), "units")
        return "break"

    def _tags(self) -> None:
        t = self.text
        m = S(28)
        t.tag_configure("h1", font=(FONT_UI, F(22), "bold"), foreground=C["text"],
                        spacing1=S(14), spacing3=S(7), lmargin1=m - S(6), lmargin2=m - S(6))
        t.tag_configure("h2", font=(FONT_UI, F(19), "bold"), foreground=C["text"],
                        spacing1=S(12), spacing3=S(5), lmargin1=m - S(6), lmargin2=m - S(6))
        t.tag_configure("h3", font=(FONT_UI, F(17), "bold"), foreground=C["text"],
                        spacing1=S(9), spacing3=S(4), lmargin1=m - S(6), lmargin2=m - S(6))
        t.tag_configure("bold", font=(FONT_UI, F(16), "bold"), foreground=C["text"])
        t.tag_configure("italic", font=(FONT_UI, F(16), "italic"), foreground=C["dim"])
        t.tag_configure("code", font=(FONT_MONO, F(14)), background=C["code_bg"],
                        foreground=C["text"], lmargin1=m - S(6), lmargin2=m - S(6),
                        rmargin=S(24), spacing1=S(3), spacing3=S(3))
        t.tag_configure("inline_code", font=(FONT_MONO, F(14)), background=C["panel2"],
                        foreground="#2f3540")
        t.tag_configure("bullet", lmargin1=S(10), lmargin2=S(28), spacing1=S(1),
                        wrap="char")
        t.tag_configure("quote", foreground=C["dim"], lmargin1=m, lmargin2=m + S(6))
        t.tag_configure("quote_mark", foreground=C["dimmer"])
        t.tag_configure("hr", foreground=C["border"])
        t.tag_configure("dim", foreground=C["dim"])
        t.tag_configure("tblhead", font=(FONT_MONO, F(14), "bold"), foreground=C["text"],
                        lmargin1=m - S(6), lmargin2=m - S(6), spacing1=S(8), spacing3=S(3))
        t.tag_configure("tbl", font=(FONT_MONO, F(14)), foreground=C["text"],
                        lmargin1=m - S(6), lmargin2=m - S(6), spacing3=S(2))
        t.tag_configure("user", foreground=C["accent"], font=(FONT_UI, F(16), "bold"))

    def _render_table(self, rows) -> None:
        """把 markdown 表格渲染成对齐的等宽文本块。"""
        cells = []
        for r in rows:
            if re.fullmatch(r"\|[\s:|-]+\|", r) or set(r) <= set("|-: "):
                continue
            parts = [c.strip() for c in r.strip().strip("|").split("|")]
            cells.append(parts)
        if not cells:
            return
        width = max(len(c) for c in cells)
        for idx, parts in enumerate(cells):
            parts = parts + [""] * (width - len(parts))
            tag = "tblhead" if idx == 0 else "tbl"
            self._inline("  │  ".join(parts), tag)
            self.text.insert("end", "\n", tag)
        self.text.insert("end", "\n")

    def _inline(self, s: str, base: str = "") -> None:
        pos = 0
        for m in INLINE_RE.finditer(s):
            if m.start() > pos:
                self.text.insert("end", s[pos:m.start()], base)
            tok = m.group(0)
            if tok.startswith("**"):
                self.text.insert("end", tok[2:-2], (base, "bold") if base else "bold")
            elif tok.startswith("`"):
                self.text.insert("end", tok[1:-1], (base, "inline_code") if base else "inline_code")
            else:
                self.text.insert("end", tok[1:-1], (base, "italic") if base else "italic")
            pos = m.end()
        if pos < len(s):
            self.text.insert("end", s[pos:], base)

    @staticmethod
    def _tidy(md: str) -> str:
        """规整列表：合并孤立序号行、吞掉列表间空行、接回孤立标点。"""
        lines = md.replace("\r\n", "\n").split("\n")
        merged = []
        i = 0
        while i < len(lines):
            ln = lines[i].rstrip()
            if re.fullmatch(r"\s*(\d+[.)]|[-*•+])\s*", ln) and i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if nxt:
                    merged.append(ln.rstrip() + " " + nxt)
                    i += 2
                    continue
            if re.fullmatch(r"[。，、；：！？.,;:）)]+", ln.strip()) and merged:
                merged[-1] = merged[-1] + ln.strip()
                i += 1
                continue
            merged.append(ln)
            i += 1

        out = []
        for idx, ln in enumerate(merged):
            if ln.strip():
                out.append(ln)
                continue
            prev_item = bool(out and re.match(r"^\s*(\d+[.)]|[-*•+])\s+", out[-1]))
            nxt = ""
            for j in range(idx + 1, len(merged)):
                if merged[j].strip():
                    nxt = merged[j]
                    break
            next_item = bool(re.match(r"^\s*(\d+[.)]|[-*•+])\s+", nxt))
            if prev_item and next_item:
                continue
            if out and not out[-1].strip():
                continue          # 连续空行只留一个
            out.append("")
        return "\n".join(out)

    # 流式期间的纯文本追加：只在末尾没出现结构性标记时才走，
    # 结束时会再完整渲染一次，保证格式正确。
    _STRUCT_RE = re.compile(
        r"\n\s*(?:```|#{1,6}\s|[-*•]\s|\d+[.)]\s|\||>|==+$)", re.M)

    def _try_append(self, md: str) -> bool:
        prev = getattr(self, "_last_md", "")
        if not prev or not md.startswith(prev):
            return False
        tail = md[len(prev):]
        if not tail or self._STRUCT_RE.search(tail):
            return False
        # 尾部第一行也可能正好是结构性标记（前面那个换行已经在上一次的 prev 里）
        if re.match(r"\s*(?:```|#{1,6}\s|[-*•]\s|\d+[.)]\s|\||>)", tail):
            return False
        # 代码块没闭合、或尾部含行内标记时，纯文本追加会破坏样式，交给完整渲染
        if md.count("```") % 2:
            return False
        if any(ch in tail for ch in "`*|#"):
            return False
        try:
            t = self.text
            at_bottom = t.yview()[1] >= 0.999
            t.configure(state="normal")
            t.insert("end", tail, "body")
            t.configure(state="disabled")
            self._last_md = md
            if at_bottom:
                t.yview_moveto(1.0)
            return True
        except tk.TclError:
            return False

    def render(self, md: str) -> None:
        md = self._tidy(md)
        if getattr(self, "_streaming", False) and self._try_append(md):
            return
        self._last_md = md
        t = self.text
        try:
            y0 = t.yview()[0]
            at_bottom = t.dlineinfo("end-1c") is not None or t.yview()[1] >= 0.999
        except tk.TclError:
            y0, at_bottom = 0.0, True
        t.configure(state="normal")
        t.delete("1.0", "end")
        if md:
            lines = md.split("\n")
            i = 0
            while i < len(lines):
                line = lines[i]
                if line.strip().startswith("```"):
                    i += 1
                    block = []
                    while i < len(lines) and not lines[i].strip().startswith("```"):
                        block.append(lines[i])
                        i += 1
                    i += 1
                    code = "\n".join(block)
                    if t.get("end-2c", "end-1c") != "\n":
                        t.insert("end", "\n")
                    card = None
                    if self.use_cards and code.strip():
                        try:
                            card = CodeCard(t, code, self._code_width())
                            card.outer_text = t
                            self._has_cards = True
                        except Exception:
                            log(traceback.format_exc())
                            card = None
                    if card is not None:
                        t.window_create("end", window=card)
                    else:
                        for b in block or [""]:
                            t.insert("end", b + "\n", "code")
                    t.insert("end", "\n")
                    continue
                s = line.rstrip()
                # 有些模型把「1.」单独一行，接上下一行再渲染
                if re.fullmatch(r"\s*([-*•]|\d+[.)])", s) and i + 1 < len(lines):
                    s = s + " " + lines[i + 1].strip()
                    i += 1
                deco = s.strip().replace(" ", "")
                if (len(deco) >= 6
                        and set(deco) <= set("█■▉▊▋▌▍▎▏━═─▔▁▂▃▄▅▆▇=＿_#*~")
                        and len(set(deco)) <= 3):
                    # 模型偶尔用整排方块字符当分隔线，直接渲染会变成一条黑条
                    t.insert("end", "─" * 40 + "\n", "hr")
                    i += 1
                    continue
                if not s.strip():
                    t.insert("end", "\n")
                elif s.startswith("### "):
                    t.insert("end", s[4:].strip() + "\n", "h3")
                elif s.startswith("## "):
                    t.insert("end", s[3:].strip() + "\n", "h2")
                elif s.startswith("# "):
                    t.insert("end", s[2:].strip() + "\n", "h1")
                elif s.lstrip().startswith("|") and s.count("|") >= 2:
                    rows = []
                    while i < len(lines) and lines[i].lstrip().startswith("|"):
                        rows.append(lines[i].strip())
                        i += 1
                    self._render_table(rows)
                    continue
                elif s.startswith("> "):
                    t.insert("end", "▎ ", "quote_mark")
                    self._inline(s[2:], "quote")
                    t.insert("end", "\n")
                elif s.strip() in ("---", "***", "___"):
                    t.insert("end", "─" * 40 + "\n", "hr")
                elif re.match(r"^\s*([-*•]|\d+[.)])\s+", s):
                    m = re.match(r"^(\s*)([-*•]|\d+[.)])\s+(.*)$", s)
                    indent = "  " * (len(m.group(1)) // 2)
                    mark = m.group(2)
                    bullet = "• " if not mark[0].isdigit() else mark + " "
                    t.insert("end", indent + bullet, "bullet")
                    self._inline(m.group(3), "bullet")
                    t.insert("end", "\n")
                else:
                    self._inline(s)
                    t.insert("end", "\n")
                i += 1
        t.configure(state="disabled")
        if at_bottom:
            t.see("end")
        else:
            t.yview_moveto(y0)
        try:
            self.sb.set(*t.yview())
        except tk.TclError:
            pass


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    """精确圆角矩形：按角度采样四个角，r 等于边长一半时就是正圆。"""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    steps = 8
    pts = []
    for cx, cy, a0 in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0),
                       (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.extend([cx + r * math.cos(a), cy + r * math.sin(a)])
    return cv.create_polygon(pts, smooth=False, **kw)


def set_rounded_region(win, radius: int = 14) -> None:
    """把无边框窗口裁成圆角（Windows 原生 SetWindowRgn）。"""
    try:
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        hwnd = win.winfo_id()
        for target in (USER32.GetParent(hwnd) or hwnd, hwnd):
            rgn = GDI32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
            if rgn:
                USER32.SetWindowRgn(target, rgn, True)
    except Exception:
        log("圆角裁剪失败：\n" + traceback.format_exc())


_PHOTO_CACHE: dict = {}


_FONT_CACHE: dict = {}


def tk_font(font):
    """缓存 tkfont.Font 实例（每次新建 Font 都要和 Tk 通信，很贵）。"""
    key = tuple(font) if isinstance(font, (tuple, list)) else str(font)
    hit = _FONT_CACHE.get(key)
    if hit is None:
        try:
            hit = tkfont.Font(font=font)
        except tk.TclError:
            return tkfont.Font(font=font)
        _FONT_CACHE[key] = hit
    return hit


def rounded_photo(w: int, h: int, r: int, fill: str, outline: str | None = None) -> "ImageTk.PhotoImage":
    """用 4x 超采样渲染圆角矩形，得到抗锯齿边缘（Tk 的 canvas 多边形没有抗锯齿）。"""
    key = ("rr", w, h, r, fill, outline)
    hit = _PHOTO_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    img = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    inset = ss // 2
    d.rounded_rectangle((inset, inset, w * ss - inset - 1, h * ss - inset - 1),
                        radius=r * ss, fill=fill, outline=outline,
                        width=ss if outline else 0)
    img = img.resize((w, h), Image.LANCZOS)
    photo = ImageTk.PhotoImage(img)
    _PHOTO_CACHE[key] = photo
    return photo


def stop_photo(size: int, fill: str) -> "ImageTk.PhotoImage":
    """发送键的"停止"形态：圆形底 + 白色圆角方块。"""
    key = ("stopbtn", size, fill)
    hit = _PHOTO_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    d = size * ss
    img = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    dr.ellipse((0, 0, d - 1, d - 1), fill=fill)
    side = d * 0.30
    box = ((d - side) / 2, (d - side) / 2, (d + side) / 2, (d + side) / 2)
    dr.rounded_rectangle(box, radius=d * 0.075, fill="#ffffff")
    photo = ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))
    _PHOTO_CACHE[key] = photo
    return photo


def send_photo(size: int, fill: str) -> "ImageTk.PhotoImage":
    """圆形发送按钮：抗锯齿圆 + 按比例绘制的箭头。"""
    key = ("send", size, fill)
    hit = _PHOTO_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    d = size * ss
    img = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    dr.ellipse((0, 0, d - 1, d - 1), fill=fill)

    cx = cy = d / 2
    half = d * 0.175          # 箭杆半长
    stroke = max(2, int(round(d * 0.055)))
    r = stroke / 2
    head_dx = d * 0.125       # 箭头半宽
    head_dy = d * 0.115       # 箭头高度
    top = cy - half

    def dot(x, y):
        dr.ellipse((x - r, y - r, x + r, y + r), fill="#ffffff")

    dr.line((cx, top, cx, cy + half), fill="#ffffff", width=stroke)
    dot(cx, top)
    dot(cx, cy + half)
    for sx in (-1, 1):
        x2, y2 = cx + sx * head_dx, top + head_dy
        dr.line((cx, top, x2, y2), fill="#ffffff", width=stroke)
        dot(x2, y2)

    img = img.resize((size, size), Image.LANCZOS)
    photo = ImageTk.PhotoImage(img)
    _PHOTO_CACHE[key] = photo
    return photo


_ICON_CACHE = {}


def _clear_theme_caches() -> None:
    try:
        _PHOTO_CACHE.clear()
    except Exception:
        pass
    try:
        _ICON_CACHE.clear()
    except Exception:
        pass


on_theme_change(_clear_theme_caches)


def copy_icon(size: int, color: str | None = None) -> Image.Image:
    """Harness 同款复制图标：两个错开的圆角方块，后面的被前面的挡住。"""
    color = color or C["dim"]
    key = ("copy", size, color)
    hit = _ICON_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    S = size * ss
    stroke = max(2, int(S * 0.085))
    radius = int(S * 0.16)
    inset = S * 0.10
    gap = S * 0.20
    front = (inset, inset + gap, inset + S - gap - inset * 2, S - inset)
    back = (inset + gap, inset, S - inset, S - inset - gap)

    back_img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(back_img).rounded_rectangle(back, radius=radius,
                                               outline=color, width=stroke)
    cover = Image.new("L", (S, S), 0)
    ImageDraw.Draw(cover).rounded_rectangle(front, radius=radius, fill=255)
    alpha = ImageChops.subtract(back_img.getchannel("A"), cover)
    back_img.putalpha(alpha)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.alpha_composite(back_img)
    ImageDraw.Draw(img).rounded_rectangle(front, radius=radius,
                                          outline=color, width=stroke)
    img = img.resize((size, size), Image.LANCZOS)
    _ICON_CACHE[key] = img
    return img


def arrow_geometry(p1, p2, width: float):
    """返回 (杆起点, 杆终点, 尖端, 左翼, 右翼)。"""
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length < 1:
        return None
    ux, uy = dx / length, dy / length
    head = max(width * 4.2, 12.0)
    head = min(head, length * 0.55)
    half = 0.42
    bx, by = x2 - ux * head, y2 - uy * head
    nx, ny = -uy, ux
    return ((x1, y1), (bx, by), (x2, y2),
            (bx + nx * head * half, by + ny * head * half),
            (bx - nx * head * half, by - ny * head * half))


def draw_arrow_aa(base: Image.Image, p1, p2, color: str = "#ff3b30",
                  width: int = 3, ss: int = 4) -> Image.Image:
    """在图上画一支抗锯齿箭头：杆用圆头线、头用实心三角，超采样后缩放。"""
    try:
        geo = arrow_geometry(p1, p2, width)
        if geo is None:
            return base
        start_p, shaft_end, tip, left, right = geo
        layer = Image.new("RGBA", (base.width * ss, base.height * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        wpx = max(1, int(round(width * ss)))
        d.line([(start_p[0] * ss, start_p[1] * ss),
                (shaft_end[0] * ss, shaft_end[1] * ss)],
               fill=color, width=wpx, joint="curve")
        d.ellipse((start_p[0] * ss - wpx / 2, start_p[1] * ss - wpx / 2,
                   start_p[0] * ss + wpx / 2, start_p[1] * ss + wpx / 2), fill=color)
        d.polygon([(tip[0] * ss, tip[1] * ss), (left[0] * ss, left[1] * ss),
                   (right[0] * ss, right[1] * ss)], fill=color)
        layer = layer.resize(base.size, Image.LANCZOS)
        out = base.convert("RGBA")
        out.alpha_composite(layer)
        return out.convert("RGB")
    except Exception:
        log("箭头绘制失败：\n" + traceback.format_exc())
        return base


def pencil_image(size: int, color: str) -> Image.Image:
    """统一的手绘风画笔图标：45° 笔身 + 笔尖 + 木质分界线。"""
    ss = 4
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    w = max(2, int(round(S * 0.075)))
    ux, uy = 0.7071, -0.7071          # 笔身方向（右上）
    px, py = 0.7071, 0.7071           # 垂直方向
    tip = (S * 0.14, S * 0.86)
    hw = S * 0.088
    L0, L1 = S * 0.24, S * 0.96

    def at(t, s=0.0):
        return (tip[0] + ux * t + px * s, tip[1] + uy * t + py * s)

    nib_l, nib_r = at(L0, hw), at(L0, -hw)
    top_l, top_r = at(L1, hw), at(L1, -hw)
    d.line([nib_l, top_l], fill=color, width=w)
    d.line([nib_r, top_r], fill=color, width=w)
    d.line([top_l, top_r], fill=color, width=w)
    d.line([nib_l, nib_r], fill=color, width=w)
    d.polygon([tip, nib_l, nib_r], fill=color)
    return img.resize((size, size), Image.LANCZOS)


def window_glyph(kind: str, size: int, color: str | None = None) -> Image.Image:
    """标题栏用的最小化 / 最大化 / 关闭图标，统一光学尺寸与线宽。"""
    color = color or C["dim"]
    key = ("wglyph", kind, size, color)
    hit = _ICON_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    width = max(2, int(round(S * 0.085)))
    pad = S * 0.17
    if kind == "close":
        d.line((pad, pad, S - pad, S - pad), fill=color, width=width)
        d.line((pad, S - pad, S - pad, pad), fill=color, width=width)
    elif kind == "max":
        d.rounded_rectangle((pad, pad, S - pad - 1, S - pad - 1),
                            radius=S * 0.14, outline=color, width=width)
    elif kind == "pencil":
        return pencil_image(size, color)
    elif kind == "gear":
        c = S / 2
        r_out, r_in = S * 0.34, S * 0.17
        for k in range(8):
            a = math.radians(k * 45)
            d.line((c + r_out * 0.72 * math.cos(a), c + r_out * 0.72 * math.sin(a),
                    c + r_out * 1.02 * math.cos(a), c + r_out * 1.02 * math.sin(a)),
                   fill=color, width=max(2, int(S * 0.10)))
        d.ellipse((c - r_out, c - r_out, c + r_out, c + r_out),
                  outline=color, width=max(2, int(S * 0.085)))
        d.ellipse((c - r_in, c - r_in, c + r_in, c + r_in),
                  outline=color, width=max(2, int(S * 0.075)))
    elif kind == "stop":
        pad = S * 0.26
        d.rounded_rectangle((pad, pad, S - pad, S - pad), radius=S * 0.10,
                            fill=color)
    elif kind == "down":
        w2 = max(2, int(S * 0.085))
        c = S / 2
        arm = S * 0.20
        d.line((c - arm, c - arm * 0.45, c, c + arm * 0.55), fill=color, width=w2)
        d.line((c + arm, c - arm * 0.45, c, c + arm * 0.55), fill=color, width=w2)
    elif kind == "history":
        w2 = max(2, int(S * 0.075))
        c = S / 2
        r = S * 0.33
        d.ellipse((c - r, c - r, c + r, c + r), outline=color, width=w2)
        d.line((c, c - r * 0.55, c, c), fill=color, width=w2)
        d.line((c, c, c + r * 0.55, c + r * 0.25), fill=color, width=w2)
    elif kind == "longshot":
        w2 = max(2, int(S * 0.075))
        d.rounded_rectangle((S * 0.17, S * 0.08, S * 0.83, S * 0.55),
                            radius=S * 0.10, outline=color, width=w2)
        d.line((S * 0.31, S * 0.22, S * 0.69, S * 0.22), fill=color, width=max(2, int(w2 * 0.8)))
        d.line((S * 0.31, S * 0.35, S * 0.58, S * 0.35), fill=color, width=max(2, int(w2 * 0.8)))
        d.line((S * 0.50, S * 0.63, S * 0.50, S * 0.93), fill=color, width=w2)
        d.line((S * 0.36, S * 0.80, S * 0.50, S * 0.93), fill=color, width=w2)
        d.line((S * 0.64, S * 0.80, S * 0.50, S * 0.93), fill=color, width=w2)
    elif kind == "plus":
        arm = S * 0.30
        c = S / 2
        d.line((c - arm, c, c + arm, c), fill=color, width=width)
        d.line((c, c - arm, c, c + arm), fill=color, width=width)
    elif kind == "restore":
        off = S * 0.10
        d.rounded_rectangle((pad + off, pad, S - pad - 1, S - pad - 1 - off),
                            radius=S * 0.12, outline=color, width=width)
        d.rounded_rectangle((pad, pad + off, S - pad - 1 - off, S - pad - 1),
                            radius=S * 0.12, outline=color, width=width)
    else:
        y = S / 2
        d.line((pad, y, S - pad, y), fill=color, width=width)
    img = img.resize((size, size), Image.LANCZOS)
    _ICON_CACHE[key] = img
    return img


def refresh_icon(size: int, color: str | None = None) -> Image.Image:
    """按给定 SVG 绘制的刷新箭头：缺口圆环 + 右上角的 L 形箭头。"""
    color = color or C["dim"]
    key = ("refresh", size, color)
    hit = _ICON_CACHE.get(key)
    if hit is not None:
        return hit
    import math
    ss = 4
    S = size * ss
    k = S / 48.0
    width = max(2, int(round(4 * k)))
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 圆环：从 45° 顺时针画到 339°，缺口留在右侧
    d.arc((6 * k, 6 * k, 42 * k, 42 * k), start=45, end=339, fill=color, width=width)

    def cap(px: float, py: float) -> None:
        d.ellipse((px - width / 2, py - width / 2, px + width / 2, py + width / 2),
                  fill=color)

    r_eff = 18 * k - width / 2          # PIL 的 arc 描边是向内画的
    for deg in (45, 339):
        th = math.radians(deg)
        cap(24 * k + r_eff * math.cos(th), 24 * k + r_eff * math.sin(th))

    # 箭头：M42 8 V17 H33
    d.line([(42 * k, 8 * k), (42 * k, 17 * k), (33 * k, 17 * k)],
           fill=color, width=width, joint="curve")
    cap(42 * k, 8 * k)
    cap(33 * k, 17 * k)

    img = img.resize((size, size), Image.LANCZOS)
    _ICON_CACHE[key] = img
    return img


class PillButton(tk.Canvas):
    """Harness 风格的小圆角按钮：背景是抗锯齿位图，文字用 Tk 原生字形。"""

    def __init__(self, master, text, command, *, bg="#ffffff", hover="#f1f3f5",
                 fg="#61666b", hover_fg=None, font=None, padx=10, height=28,
                 radius=11, min_width=0, bold=False, icon="", image=None,
                 outline=None, canvas_bg=None):
        font = font or (FONT_UI, -12, "bold" if bold else "normal")
        f = tk_font(font)
        width = max(min_width, f.measure(text) + padx * 2) if text else min_width
        if canvas_bg is None:
            try:
                canvas_bg = master.cget("bg")
            except tk.TclError:
                canvas_bg = C["window"]
        super().__init__(master, width=width, height=height, bg=canvas_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._bg, self._hover, self._fg = bg, hover, fg
        self._outline = outline
        self._hover_fg = hover_fg or fg
        self._bw, self._bh, self._br = width, height, radius
        self._img = rounded_photo(width, height, radius, bg, outline)
        self._img_hover = rounded_photo(width, height, radius, hover, outline)
        self._bg_item = self.create_image(0, 0, image=self._img, anchor="nw")
        self._is_icon = image is not None
        if image is not None:
            self._photo = ImageTk.PhotoImage(image)
            self._text = self.create_image(width / 2, height / 2,
                                           image=self._photo)
        else:
            self._text = self.create_text(width / 2, height / 2, text=text,
                                          fill=fg, font=font)
            # 用文字墨迹的包围盒做光学居中（不同字体的行高上下留白不对称）
            try:
                bb = self.bbox(self._text)
                if bb:
                    cx = (bb[0] + bb[2]) / 2.0
                    cy = (bb[1] + bb[3]) / 2.0
                    self.move(self._text, width / 2.0 - cx,
                              height / 2.0 - cy - S(1))
            except tk.TclError:
                pass
        self._command = command
        self._pressed = False
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        # 在“松开”时触发命令：避免点按钮把设置窗打开时鼠标还按着，
        # 新窗口马上拖不动（要等鼠标松开/再按一次才生效）。
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_press(self, _e):
        self._pressed = True

    def _on_release(self, e):
        if not getattr(self, "_pressed", False):
            return
        self._pressed = False
        try:
            inside = (0 <= e.x < self.winfo_width()
                      and 0 <= e.y < self.winfo_height())
        except tk.TclError:
            inside = False
        if inside:
            self._command()

    def set_style(self, bg: str | None = None, fg: str | None = None,
                  hover: str | None = None, outline: str | None = None,
                  hover_fg: str | None = None) -> None:
        """运行中换配色（描边/底色/文字），用于状态切换。"""
        self._bg = bg or self._bg
        self._hover = hover or self._hover
        self._outline = outline
        self._fg = fg or self._fg
        if hover_fg:
            self._hover_fg = hover_fg
        try:
            self._img = rounded_photo(self._bw, self._bh, self._br, self._bg,
                                      self._outline)
            self._img_hover = rounded_photo(self._bw, self._bh, self._br,
                                            self._hover, self._outline)
            self.itemconfigure(self._bg_item, image=self._img)
            if not self._is_icon:
                self.itemconfigure(self._text, fill=self._fg)
        except tk.TclError:
            pass

    def _on_enter(self, _e):
        self.itemconfigure(self._bg_item, image=self._img_hover)
        if self._is_icon:
            return
        self.itemconfigure(self._text, fill=self._hover_fg)

    def _on_leave(self, _e):
        self.itemconfigure(self._bg_item, image=self._img)
        if self._is_icon:
            return
        self.itemconfigure(self._text, fill=self._fg)

    def set_active(self, active: bool) -> None:
        self._fg = C["accent"] if active else C["secondary"]
        self.itemconfigure(self._text, fill=self._fg)


class ToggleSwitch(tk.Canvas):
    """iOS 风格的滑动开关：胶囊轨道 + 白色圆钮，点击切换并带滑动动画。"""

    def __init__(self, master, value: bool = False, command=None):
        self._sw, self._sh = S(44), S(24)
        try:
            parent_bg = master.cget("bg")
        except tk.TclError:
            parent_bg = C["window"]
        super().__init__(master, width=self._sw, height=self._sh, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._on = bool(value)
        self._pos = 1.0 if self._on else 0.0
        self._cmd = command
        r = self._sh // 2
        self._track_on = rounded_photo(self._sw, self._sh, r, C["accent"])
        self._track_off = rounded_photo(self._sw, self._sh, r, "#d7dbe0")
        self._track = self.create_image(0, 0, anchor="nw",
                                        image=self._track_on if self._on
                                        else self._track_off)
        d = self._sh - S(4)
        knob = Image.new("RGBA", (d * 4, d * 4), (0, 0, 0, 0))
        dr = ImageDraw.Draw(knob)
        dr.ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=(255, 255, 255, 255))
        self._knob_photo = ImageTk.PhotoImage(knob.resize((d, d), Image.LANCZOS))
        self._d = d
        self._knob = self.create_image(self._knob_x(), S(2), anchor="nw",
                                       image=self._knob_photo)
        self.bind("<Button-1>", self._click)
        self.configure(takefocus=1, highlightthickness=0)
        self.bind("<space>", self._key_toggle)
        self.bind("<Return>", self._key_toggle)
        self.bind("<FocusIn>", lambda e: self._focus_ring(True))
        self.bind("<FocusOut>", lambda e: self._focus_ring(False))

    def _key_toggle(self, _e=None) -> str:
        self._click()
        return "break"

    def _focus_ring(self, on: bool) -> None:
        try:
            self.configure(highlightthickness=S(2) if on else 0,
                           highlightbackground=C["accent"],
                           highlightcolor=C["accent"])
        except tk.TclError:
            pass

    def _knob_x(self) -> int:
        span = self._sw - self._d - S(4)
        return int(S(2) + span * self._pos)

    def set(self, value: bool, animate: bool = True) -> None:
        target = 1.0 if value else 0.0
        if target == self._pos and value == self._on:
            return
        self._on = bool(value)
        try:
            self.itemconfigure(self._track, image=self._track_on if value
                               else self._track_off)
        except tk.TclError:
            return
        if not animate:
            self._pos = target
            self.coords(self._knob, self._knob_x(), S(2))
            return
        self._animate(target)

    def _animate(self, target: float, step: int = 0) -> None:
        steps = 6
        if not alive(self):
            return
        self._pos += (target - self._pos) * 0.45
        try:
            self.coords(self._knob, self._knob_x(), S(2))
        except tk.TclError:
            return
        if step < steps and abs(target - self._pos) > 0.01:
            self.after(16, lambda: self._animate(target, step + 1))
        else:
            self._pos = target
            self.coords(self._knob, self._knob_x(), S(2))

    def _click(self, _e=None) -> None:
        self.set(not self._on)
        if self._cmd:
            self._cmd()


class SendButton(tk.Canvas):
    """圆形发送键，位图渲染避免锯齿。"""

    def __init__(self, master, command, size=42):
        try:
            canvas_bg = master.cget("bg")
        except tk.TclError:
            canvas_bg = C["window"]
        super().__init__(master, width=size, height=size, bg=canvas_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._size = size
        self._command = command
        self._busy = False
        self._normal = send_photo(size, C["accent"])
        self._hover = send_photo(size, C["accent_hover"])
        self._stop = stop_photo(size, "#7fb0ff")
        self._stop_hover = stop_photo(size, "#6aa1ff")
        self._item = self.create_image(0, 0, image=self._normal, anchor="nw")
        self.bind("<Enter>", lambda e: self.itemconfigure(
            self._item, image=self._hover if not self._busy else self._stop_hover))
        self.bind("<Leave>", lambda e: self.itemconfigure(
            self._item, image=self._normal if not self._busy else self._stop))
        self.bind("<Button-1>", lambda e: self._command())

    def set_busy(self, busy: bool) -> None:
        """生成中把发送键换成"停止"形态。"""
        self._busy = bool(busy)
        try:
            self.itemconfigure(self._item,
                               image=self._stop if busy else self._normal)
        except tk.TclError:
            pass


def make_draggable(win, *_ignored) -> None:
    """无边框窗口拖动：按住窗内任意非交互区域即可拖走。

    交互控件（按钮画布、输入框、开关、文本）不参与拖动，保证点击照常生效。
    移动合并成每帧一次，避免拖动时卡顿。
    """
    interactive = (tk.Canvas, tk.Entry, tk.Text, ttk.Scrollbar, tk.Spinbox,
                   tk.Listbox)
    state = {"off": None, "target": None, "job": None, "moved": False}

    def is_interactive(widget) -> bool:
        # 只看控件本身和它的直接父级：
        # - 按钮/开关是 Canvas，直接命中
        # - RoundedField 里的 Entry 父级是 Canvas，也算交互
        # 不能一路往上找，否则设置面板的内容都在滚动 Canvas 里，
        # 任何标签都会被子孙关系误判成交互控件。
        if isinstance(widget, interactive):
            return True
        parent = getattr(widget, "master", None)
        return isinstance(parent, interactive)

    def press(e):
        if is_interactive(e.widget):
            state["off"] = None
            return
        try:
            state["off"] = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())
            state["target"] = None
            state["moved"] = False
            win.lift()
        except tk.TclError:
            state["off"] = None

    def motion(e):
        off = state.get("off")
        if not off:
            return
        state["moved"] = True
        state["target"] = (int(e.x_root - off[0]), int(e.y_root - off[1]))
        if state.get("job") is None:
            state["job"] = win.after(0, apply)

    def apply():
        state["job"] = None
        t = state.get("target")
        if not t:
            return
        try:
            win.geometry(f"+{t[0]}+{t[1]}")
        except tk.TclError:
            pass

    def release(_e=None):
        state["off"] = None
        if state.get("job") is None:
            apply()
        cb = getattr(win, "_on_move_done", None)
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    win.bind("<ButtonPress-1>", press, add="+")
    win.bind("<B1-Motion>", motion, add="+")
    win.bind("<ButtonRelease-1>", release, add="+")


def remember_position(win, app, key: str) -> None:
    """恢复上次窗口位置，并在拖动结束/关闭时写回 config.json。"""
    cfg = getattr(app, "cfg", None)
    if cfg is None:
        return
    pos = (cfg.get("win_pos") or {}).get(key)
    if isinstance(pos, (list, tuple)) and len(pos) == 2:
        try:
            x, y = int(pos[0]), int(pos[1])
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            if -S(40) <= x <= sw - S(120) and -S(40) <= y <= sh - S(80):
                win.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass

    def save() -> None:
        try:
            d = dict(cfg.get("win_pos") or {})
            d[key] = [int(win.winfo_x()), int(win.winfo_y())]
            cfg["win_pos"] = d
            save_config(cfg)
        except Exception:
            pass

    win._on_move_done = save
    win.bind("<Destroy>", lambda e: save() if e.widget is win else None, add="+")

    # 去抖：Configure 变化 600ms 后也存一次（覆盖键盘/程序改位置的情况）
    def later(_e=None):
        job = getattr(win, "_pos_job", None)
        if job:
            try:
                win.after_cancel(job)
            except tk.TclError:
                pass
        try:
            win._pos_job = win.after(600, save)
        except tk.TclError:
            pass

    win.bind("<Configure>", later, add="+")


def force_foreground(win) -> None:
    """把无边框/后台窗口真正切到前台，规避 SetForegroundWindow 的限制。"""
    try:
        hwnd = win.winfo_id()
        parent = USER32.GetParent(hwnd) or hwnd
        fg = USER32.GetForegroundWindow()
        if fg == parent:
            return
        cur = KERNEL32.GetCurrentThreadId()
        tgt = USER32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if tgt and tgt != cur:
            attached = bool(USER32.AttachThreadInput(cur, tgt, True))
        USER32.BringWindowToTop(parent)
        USER32.SetForegroundWindow(parent)
        USER32.SetFocus(parent)
        if attached:
            USER32.AttachThreadInput(cur, tgt, False)
    except Exception:
        log("前台化失败：\n" + traceback.format_exc())


def colorref(hexrgb: str) -> int:
    r = int(hexrgb[1:3], 16)
    g = int(hexrgb[3:5], 16)
    b = int(hexrgb[5:7], 16)
    return r | (g << 8) | (b << 16)


def set_native_chrome(win) -> None:
    """把 Windows 原生标题栏染成 Harness 的白底浅线样式。"""
    try:
        win.update_idletasks()
        hwnd = win.winfo_id()
        parent = USER32.GetParent(hwnd) or hwnd
        # 只染标题栏文字与背景
        for attr, color in ((35, C["window"]), (36, C["text"])):
            val = ctypes.c_int(colorref(color))
            DWM.DwmSetWindowAttribute(parent, attr, ctypes.byref(val), 4)
        # 34 = 边框颜色；染成纯白，让那圈"幽灵边框"和白底融为一体
        none = ctypes.c_int(colorref(C["window"]))
        DWM.DwmSetWindowAttribute(parent, 34, ctypes.byref(none), 4)
        corner = ctypes.c_int(2)  # DWMWCP_ROUND
        DWM.DwmSetWindowAttribute(parent, 33, ctypes.byref(corner), 4)
        # 系统主题跟随浅色
        dark = ctypes.c_int(0)
        DWM.DwmSetWindowAttribute(parent, 20, ctypes.byref(dark), 4)
    except Exception:
        log("原生标题栏样式设置失败：\n" + traceback.format_exc())


def make_app_icon(size: int = 64) -> Image.Image:
    """优先用 icon.png（灯泡+放大镜），缺失时退回内置绘制的图标。"""
    try:
        path = RES_DIR / "icon.png"
        if path.exists():
            return Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)
    except Exception:
        log("读取 icon.png 失败：\n" + traceback.format_exc())
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((1, 1, size - 2, size - 2), radius=size // 4, fill=C["accent"])
    inset = size // 4
    d.rectangle((inset, inset, size - inset, size - inset), outline="white",
                width=max(2, size // 18))
    d.ellipse((size // 2 - size // 12, size // 2 - size // 12,
               size // 2 + size // 12, size // 2 + size // 12), fill="white")
    return img


try:
    from ctypes import wintypes as _wt
    USER32.GetDC.argtypes = [_wt.HWND]
    USER32.GetDC.restype = _wt.HDC
    USER32.ReleaseDC.argtypes = [_wt.HWND, _wt.HDC]
    USER32.CreateWindowExW.argtypes = [
        _wt.DWORD, _wt.LPCWSTR, _wt.LPCWSTR, _wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        _wt.HWND, _wt.HMENU, _wt.HINSTANCE, _wt.LPVOID]
    USER32.CreateWindowExW.restype = _wt.HWND
    USER32.SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, _wt.UINT]
    USER32.ShowWindow.argtypes = [_wt.HWND, ctypes.c_int]
    USER32.DestroyWindow.argtypes = [_wt.HWND]
    USER32.UpdateLayeredWindow.argtypes = [
        _wt.HWND, _wt.HDC, ctypes.POINTER(_wt.POINT),
        ctypes.POINTER(_wt.SIZE), _wt.HDC, ctypes.POINTER(_wt.POINT),
        _wt.DWORD, ctypes.POINTER(ctypes.c_ulong), _wt.DWORD]
    USER32.UpdateLayeredWindow.restype = _wt.BOOL
    GDI32.CreateCompatibleDC.argtypes = [_wt.HDC]
    GDI32.CreateCompatibleDC.restype = _wt.HDC
    GDI32.CreateDIBSection.argtypes = [_wt.HDC, ctypes.c_void_p, _wt.UINT,
                                       ctypes.POINTER(ctypes.c_void_p),
                                       _wt.HANDLE, _wt.DWORD]
    GDI32.CreateDIBSection.restype = _wt.HBITMAP
    GDI32.SelectObject.argtypes = [_wt.HDC, _wt.HGDIOBJ]
    GDI32.SelectObject.restype = _wt.HGDIOBJ
    GDI32.DeleteObject.argtypes = [_wt.HGDIOBJ]
    GDI32.DeleteDC.argtypes = [_wt.HDC]
except Exception:
    log("投影 API 声明失败：\n" + traceback.format_exc())

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
ULW_ALPHA = 0x00000002
AC_SRC_OVER, AC_SRC_ALPHA = 0x00, 0x01


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 3)]


try:
    USER32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
        ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
        wintypes.DWORD, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
    USER32.UpdateLayeredWindow.restype = wintypes.BOOL
except Exception:
    log("投影 API 重声明失败：\n" + traceback.format_exc())


class LayeredShadow:
    """独立的分层窗口画“四面对称”的投影，主窗口关掉 DWM 投影后使用。"""

    def __init__(self, radius: int = 12, spread: int = 22, alpha: int = 90):
        self.spread = spread
        self.radius = radius
        self.alpha = alpha
        self.hwnd = None
        self._size = (0, 0)
        self._owner = None
        try:
            ex = (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
                  | WS_EX_NOACTIVATE)
            self.hwnd = USER32.CreateWindowExW(
                ex, "Static", "", WS_POPUP, 0, 0, 10, 10, None, None, None, None)
            if self.hwnd:
                USER32.ShowWindow(self.hwnd, 8)   # SW_SHOWNA
        except Exception:
            log("创建投影窗口失败：\n" + traceback.format_exc())
            self.hwnd = None

    def _build(self, w: int, h: int):
        m = self.spread
        W, H = w + m * 2, h + m * 2
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle((m, m, m + w, m + h),
                                               radius=self.radius, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(m * 0.55))
        return mask

    def sync(self, owner_hwnd: int, x: int, y: int, w: int, h: int) -> None:
        if not self.hwnd or w < 8 or h < 8:
            return
        try:
            self._owner = owner_hwnd
            m = self.spread
            W, H = w + m * 2, h + m * 2
            if (w, h) != self._size:
                mask = self._build(w, h)
                a = mask.point(lambda v: v * self.alpha // 255)
                data = bytearray(W * H * 4)
                # 预乘 alpha 的纯黑：BGR 全 0，A 为阴影强度
                data[3::4] = bytes(a.tobytes())
                bmi = _BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = W
                bmi.bmiHeader.biHeight = -H
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = 0
                screen = USER32.GetDC(None)
                mem = GDI32.CreateCompatibleDC(screen)
                bits = ctypes.c_void_p()
                bmp = GDI32.CreateDIBSection(mem, ctypes.byref(bmi), 0,
                                             ctypes.byref(bits), None, 0)
                ctypes.memmove(bits, bytes(data), len(data))
                GDI32.SelectObject(mem, bmp)
                src = wintypes.POINT(0, 0)
                dst = wintypes.POINT(x - m, y - m)
                size = wintypes.SIZE(W, H)
                blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
                USER32.UpdateLayeredWindow(
                    self.hwnd, screen, ctypes.byref(dst), ctypes.byref(size),
                    mem, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA)
                GDI32.DeleteObject(bmp)
                GDI32.DeleteDC(mem)
                USER32.ReleaseDC(None, screen)
                self._size = (w, h)
            # 位置与层级：紧贴在主窗口下面
            SWP_NOSIZE, SWP_NOMOVE = 0x0001, 0x0002
            SWP_NOACTIVATE, SWP_NOSENDCHANGING = 0x0010, 0x0400
            USER32.SetWindowPos(self.hwnd, owner_hwnd, x - m, y - m, 0, 0,
                                SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING)
            if (w, h) != self._size:
                pass
        except Exception:
            log("更新投影失败：\n" + traceback.format_exc())

    def destroy(self) -> None:
        try:
            if self.hwnd:
                USER32.DestroyWindow(self.hwnd)
        except Exception:
            pass
        self.hwnd = None


def enable_custom_shadow(win, radius: int = 12, spread: int = 22, alpha: int = 90):
    """给无边框窗口挂一层对称投影，并关掉 DWM 自带的方向性投影。"""
    if getattr(win, "_shadow", None) is not None:
        try:
            win._shadow.sync(USER32.GetParent(win.winfo_id()) or win.winfo_id(),
                             win.winfo_rootx(), win.winfo_rooty(),
                             win.winfo_width(), win.winfo_height())
        except Exception:
            pass
        return win._shadow
    try:
        hwnd = USER32.GetParent(win.winfo_id()) or win.winfo_id()
        policy = ctypes.c_int(1)          # DWMNCRP_DISABLED
        DWM.DwmSetWindowAttribute(hwnd, 2, ctypes.byref(policy), 4)
        shadow = LayeredShadow(radius=radius, spread=spread, alpha=alpha)
        if not shadow.hwnd:
            return None
        win._shadow = shadow
        hwnd_ref = hwnd

        def update(_e=None):
            if not alive(win):
                return
            try:
                if getattr(win, "_drag_active", False):
                    if not getattr(win, "_shadow_off", False):
                        USER32.ShowWindow(shadow.hwnd, 0)      # SW_HIDE
                        win._shadow_off = True
                    return
                if getattr(win, "_shadow_off", False):
                    USER32.ShowWindow(shadow.hwnd, 8)          # SW_SHOWNA
                    win._shadow_off = False
                shadow.sync(hwnd_ref, win.winfo_rootx(), win.winfo_rooty(),
                            win.winfo_width(), win.winfo_height())
            except tk.TclError:
                pass

        win.bind("<Configure>", update, add="+")
        win.bind("<Destroy>", lambda e: shadow.destroy() if e.widget is win else None,
                 add="+")
        win.after(40, update)
        win.after(300, update)
        return shadow
    except Exception:
        log("启用自绘投影失败：\n" + traceback.format_exc())
        return None


def apply_popup_chrome(win) -> None:
    """圆角 + 系统投影，用于提问条、划词工具条这类无边框小窗。"""
    try:
        hwnd = USER32.GetParent(win.winfo_id()) or win.winfo_id()
        corner = ctypes.c_int(2)              # DWMWCP_ROUND
        DWM.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), 4)
        dark = ctypes.c_int(0)
        DWM.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
        border = ctypes.c_int(colorref(C["window"]))
        DWM.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), 4)
        GCL_STYLE, CS_DROPSHADOW = -26, 0x00020000
        style = USER32.GetClassLongW(hwnd, GCL_STYLE)
        if not style & CS_DROPSHADOW:
            USER32.SetClassLongW(hwnd, GCL_STYLE, style | CS_DROPSHADOW)
    except Exception:
        log("弹窗圆角设置失败：\n" + traceback.format_exc())


_OPEN_MENU = None


def close_menu() -> None:
    global _OPEN_MENU
    try:
        if _OPEN_MENU is not None and _OPEN_MENU.winfo_exists():
            _OPEN_MENU.destroy()
    except Exception:
        pass
    _OPEN_MENU = None


def popup_menu(anchor, items, current, on_pick) -> "tk.Toplevel":
    """圆角下拉菜单；对同一个按钮再点一次就是收起。"""
    global _OPEN_MENU
    try:
        if _OPEN_MENU is not None and _OPEN_MENU.winfo_exists():
            same = getattr(_OPEN_MENU, "_anchor", None) is anchor
            _OPEN_MENU.destroy()
            _OPEN_MENU = None
            if same:
                return None
    except Exception:
        _OPEN_MENU = None
    top = tk.Toplevel(anchor)
    top.withdraw()
    top.overrideredirect(True)
    top.attributes("-topmost", True)
    top.configure(bg=C["border"])
    card = tk.Frame(top, bg=C["window"])
    card.pack(padx=1, pady=1)
    for name in items:
        active = name == current
        btn = PillButton(card, name, lambda n=name: (top.destroy(), on_pick(n)),
                         bg=C["accent_soft"] if active else C["window"],
                         hover="#dfe6ff" if active else C["hover"],
                         fg=C["accent"] if active else C["dim"],
                         font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                         radius=S(14), min_width=S(168))
        btn.pack(fill="x", padx=S(4), pady=S(2))
    top.update_idletasks()
    w, h = top.winfo_reqwidth(), top.winfo_reqheight()
    sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
    x = anchor.winfo_rootx()
    y = anchor.winfo_rooty() + anchor.winfo_height() + S(6)
    x = max(S(8), min(x, sw - w - S(8)))
    if y + h > sh - S(8):
        y = anchor.winfo_rooty() - h - S(6)
    top.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
    top.deiconify()
    top.lift()
    top._anchor = anchor
    _OPEN_MENU = top
    top.bind("<Escape>", lambda e: close_menu())
    top.bind("<FocusOut>", lambda e: top.after(120, close_menu))
    top.after(20, lambda: apply_popup_chrome(top))
    return top


_PINNED: list = []


def _point_seg_dist(px, py, x1, y1, x2, y2) -> float:
    """点到线段的距离。"""
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    cx, cy = x1 + t * dx, y1 + t * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


def tool_icon(kind: str, size: int, color: str = "#61666b"):
    """标注工具图标：矩形 / 箭头 / 文字 / 马赛克 / 模糊 / 画笔 / 橡皮。"""
    if kind == "pen":
        return pencil_image(size, color)
    ss = 4
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = S / 16.0
    w = max(2, int(round(1.6 * u)))
    if kind == "speaker":
        d.polygon([(3.0 * u, 6.2 * u), (6.0 * u, 6.2 * u), (9.6 * u, 2.8 * u),
                   (9.6 * u, 13.2 * u), (6.0 * u, 9.8 * u), (3.0 * u, 9.8 * u)],
                  fill=color)
        d.arc((9.0 * u, 5.0 * u, 14.5 * u, 11.0 * u), -60, 120, fill=color,
              width=w)
        d.arc((10.5 * u, 3.2 * u, 17.5 * u, 12.8 * u), -55, 110, fill=color,
              width=w)
        return img.resize((size, size), Image.LANCZOS)
    if kind == "crop":
        d.line((4.2 * u, 2.0 * u, 4.2 * u, 11.8 * u), fill=color, width=w)
        d.line((2.0 * u, 4.2 * u, 11.8 * u, 4.2 * u), fill=color, width=w)
        d.line((11.8 * u, 4.2 * u, 11.8 * u, 14.0 * u), fill=color, width=w)
        d.line((4.2 * u, 11.8 * u, 14.0 * u, 11.8 * u), fill=color, width=w)
        return img.resize((size, size), Image.LANCZOS)
    if kind == "rect":
        d.rounded_rectangle((3.0 * u, 3.6 * u, 13.0 * u, 12.4 * u),
                            radius=1.9 * u, outline=color, width=w)
    elif kind == "arrow":
        d.line((3.0 * u, 13.0 * u, 12.2 * u, 3.8 * u), fill=color, width=w)
        d.line((12.2 * u, 3.8 * u, 8.2 * u, 4.6 * u), fill=color, width=w)
        d.line((12.2 * u, 3.8 * u, 11.4 * u, 7.8 * u), fill=color, width=w)
    elif kind == "text":
        d.line((3.6 * u, 4.2 * u, 12.4 * u, 4.2 * u), fill=color, width=w)
        d.line((8.0 * u, 4.2 * u, 8.0 * u, 12.6 * u), fill=color, width=w)
    elif kind == "mosaic":
        cell, gap = 3.2 * u, 1.0 * u
        for i in range(3):
            for j in range(3):
                x0 = 2.6 * u + i * (cell + gap)
                y0 = 2.6 * u + j * (cell + gap)
                if (i + j) % 2 == 0:
                    d.rectangle((x0, y0, x0 + cell, y0 + cell), fill=color)
                else:
                    d.rectangle((x0, y0, x0 + cell, y0 + cell), outline=color,
                                width=max(1, w // 2))
    elif kind == "blur":
        c = 8.0 * u
        for r, alpha, wid in ((6.2, 90, 1.1), (4.4, 160, 1.2), (2.6, 255, 1.3)):
            layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            ld.ellipse((c - r * u, c - r * u, c + r * u, c + r * u),
                       outline=color, width=max(1, int(round(wid * u))))
            if alpha < 255:
                a = layer.split()[3].point(lambda v: v * alpha // 255)
                layer.putalpha(a)
            img = Image.alpha_composite(img, layer)
            d = ImageDraw.Draw(img)
    else:  # eraser：斜置橡皮块 + 分界线 + 台面
        ux, uy = 0.7071, -0.7071
        px, py = 0.7071, 0.7071
        base = (3.0 * u, 11.4 * u)
        hw = 0.145 * S
        L0, L1 = 0.10 * S, 0.62 * S

        def at(t, s2=0.0):
            return (base[0] + ux * t + px * s2, base[1] + uy * t + py * s2)

        a1, a2 = at(L0, hw), at(L0, -hw)
        b1, b2 = at(L1, hw), at(L1, -hw)
        d.line([a1, b1], fill=color, width=w)
        d.line([a2, b2], fill=color, width=w)
        d.line([b1, b2], fill=color, width=w)
        d.line([a1, a2], fill=color, width=w)
        c1, c2 = at(L1 * 0.55, hw), at(L1 * 0.55, -hw)
        d.line([c1, c2], fill=color, width=w)
        d.line((2.4 * u, 13.6 * u, 13.2 * u, 13.6 * u), fill=color, width=w)
    return img.resize((size, size), Image.LANCZOS)


class AnnotateWindow(tk.Toplevel):
    """标注窗口：矩形 / 箭头 / 文字 / 马赛克 / 模糊，完成后回传新图。"""

    TOOLS = (("rect", "矩形", "rect"), ("arrow", "箭头", "arrow"),
             ("mosaic", "马赛克", "mosaic"), ("blur", "模糊", "blur"),
             ("pen", "画笔", "pen"), ("eraser", "橡皮", "eraser"),
             ("crop", "裁切", "crop"))

    def __init__(self, master, image: Image.Image, on_done):
        super().__init__(master)
        self.on_done = on_done
        self.base = image.copy()
        self.shapes: list = []
        self._undo: list = []
        self.tool = "rect"
        self._start = None
        self._live = None

        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.scale = min(1.0, (sw * 0.8) / self.base.width,
                         (sh * 0.72) / self.base.height)
        disp_w = max(80, int(self.base.width * self.scale))
        disp_h = max(60, int(self.base.height * self.scale))

        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(10), pady=S(10))

        tools = tk.Frame(body, bg=C["window"])
        tools.pack(fill="x", pady=(0, S(10)))

        tk.Frame(body, bg=C["hairline"], height=1).pack(fill="x")
        self.btns = {}
        for key, label, glyph in self.TOOLS:
            if glyph:
                b = PillButton(tools, "", lambda k=key: self._set_tool(k),
                               bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                               padx=0, height=S(28), radius=S(14),
                               min_width=S(36),
                               image=tool_icon(glyph, S(15), "#61666b"))
                b._icon_photo = ImageTk.PhotoImage(
                    tool_icon(glyph, S(15), C["accent"]))
            else:
                b = PillButton(tools, label, lambda k=key: self._set_tool(k),
                               bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                               font=(FONT_UI, F(11)), padx=S(11), height=S(28),
                               radius=S(14))
                b._icon_photo = None
            ToolTip(b, (label + ("（自由绘制）" if key == "pen" else
                                 "（擦掉标注）" if key == "eraser" else "")))
            b._img_norm = b._img
            b._img_hover_norm = b._img_hover
            b._img_sel = rounded_photo(b._bw, b._bh, b._br, C["accent_soft"])
            b.pack(side="left", padx=(0, S(6)))
            self.btns[key] = b
        PillButton(tools, "完成", self._done, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(12)),
                   padx=S(14), height=S(28), radius=S(14)).pack(side="right",
                                                               padx=(S(6), 0))
        PillButton(tools, "取消", self.destroy, bg=C["window"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(10), height=S(28), radius=S(14)).pack(side="right",
                                                               padx=(S(6), 0))
        PillButton(tools, "撤销", self._do_undo, bg=C["window"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(10), height=S(28), radius=S(14)).pack(side="right",
                                                               padx=(S(16), 0))

        self.canvas = tk.Canvas(body, width=disp_w, height=disp_h,
                                bg=C["panel2"], highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, pady=(S(10), 0))
        self._photo = None
        self._refresh_base()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover_cursor)

        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 30)}")
        self._set_tool("rect")
        self.deiconify()
        self.lift()
        self.after(30, lambda: apply_popup_chrome(self))
        self.bind("<Escape>", lambda e: self._close_window())

    # ---------- 画布 ----------
    def _refresh_base(self) -> None:
        img = self.base
        if self.scale < 1:
            img = img.resize((int(img.width * self.scale),
                              int(img.height * self.scale)), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(img)
        self.canvas.delete("base")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw", tags="base")
        self.canvas.tag_lower("base")

    def _drag_cursor(self, moving: bool) -> None:
        try:
            self.canvas.configure(cursor="fleur" if moving else
                                  ("dotbox" if self.tool == "eraser" else "crosshair"))
        except tk.TclError:
            pass

    def _hover_cursor(self, event) -> None:
        if getattr(self, "_move_idx", -1) >= 0 or self.dragging if hasattr(self, "dragging") else False:
            return
        hit = self._hit_shape(event.x, event.y) >= 0 and self.tool != "eraser"
        self._drag_cursor(False) if not hit else None
        if hit:
            try:
                self.canvas.configure(cursor="fleur")
            except tk.TclError:
                pass

    def _kill_prompt(self) -> None:
        try:
            if getattr(self, "_prompt", None) is not None:
                self._prompt.destroy()
                self._prompt = None
        except tk.TclError:
            pass

    def _close_window(self) -> None:
        self._kill_prompt()
        self.destroy()

    def _prewarm_prompt(self) -> None:
        if getattr(self, "_prompt", None) is not None:
            return
        try:
            self._prompt = TextPrompt(self.master, "标注文字", "输入要写的文字…")
            self._prompt.withdraw()
        except Exception:
            log("预热输入窗失败：\n" + traceback.format_exc())

    def _set_tool(self, key: str) -> None:
        self.tool = key
        try:
            self.canvas.configure(cursor="dotbox" if key == "eraser" else "crosshair")
        except (tk.TclError, AttributeError):
            pass
        for k, b in self.btns.items():
            sel = (k == key)
            b._img = b._img_sel if sel else b._img_norm
            b._img_hover = b._img_sel if sel else b._img_hover_norm
            try:
                b.itemconfigure(b._bg_item, image=b._img)
                if b._icon_photo is not None:
                    b.itemconfigure(b._text,
                                    image=b._icon_photo if sel else b._photo)
                else:
                    b.itemconfigure(b._text,
                                    fill=C["accent"] if sel else C["dim"],
                                    font=(FONT_UI, F(11), "bold") if sel
                                    else (FONT_UI, F(11)))
            except tk.TclError:
                pass

    def _hit_shape(self, x: float, y: float) -> int:
        """返回光标下最上层图形的下标，没有则 -1。"""
        tol = S(9)
        for i in range(len(self.shapes) - 1, -1, -1):
            s = self.shapes[i]
            kind = s[0]
            if kind == "rect":
                x1, y1, x2, y2 = s[1]
                lx, hx = min(x1, x2) - tol, max(x1, x2) + tol
                ly, hy = min(y1, y2) - tol, max(y1, y2) + tol
                inx = lx <= x <= hx
                iny = ly <= y <= hy
                near = (abs(x - lx) <= tol or abs(x - hx) <= tol or
                        abs(y - ly) <= tol or abs(y - hy) <= tol)
                if inx and iny and near:
                    return i
            elif kind == "arrow":
                x1, y1, x2, y2 = s[1]
                if (abs(x - x1) <= tol and abs(y - y1) <= tol) or \
                        (abs(x - x2) <= tol and abs(y - y2) <= tol):
                    return i
                if _point_seg_dist(x, y, x1, y1, x2, y2) <= tol * 1.4:
                    return i
            elif kind == "text":
                tx, ty, txt = s[1]
                w = S(13) * max(1, len(str(txt)))
                if tx - tol <= x <= tx + w and ty - tol <= y <= ty + S(22):
                    return i
            elif kind == "pen":
                if any(abs(px - x) <= tol and abs(py - y) <= tol for px, py in s[1]):
                    return i
        return -1

    def _snapshot(self) -> None:
        try:
            cw = int(self.canvas.cget("width"))
            ch = int(self.canvas.cget("height"))
        except Exception:
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        # 记录底图、图形、缩放和画布尺寸：裁切会改 scale/画布/窗口，撤销时要一起回去
        self._undo.append((self.base.copy(), list(self.shapes),
                           self.scale, cw, ch))
        if len(self._undo) > 20:
            self._undo.pop(0)

    def _do_undo(self) -> None:
        if not self._undo:
            return
        entry = self._undo.pop()
        if len(entry) == 2:                 # 兼容旧格式
            self.base, self.shapes = entry
        else:
            self.base, self.shapes, self.scale, cw, ch = entry
            try:
                self.canvas.configure(width=cw, height=ch)
            except tk.TclError:
                pass
        self._refresh_base()
        self._redraw_shapes()
        try:
            self.update_idletasks()
            w, h = self.winfo_reqwidth(), self.winfo_reqheight()
            self.geometry(f"{w}x{h}+{self.winfo_x()}+{self.winfo_y()}")
        except tk.TclError:
            pass

    def _redraw_shapes(self) -> None:
        self.canvas.delete("shape")
        for s in self.shapes:
            self._draw_shape(s, "shape")

    def _shape_bbox(self, s):
        kind = s[0]
        if kind in ("rect", "arrow"):
            x1, y1, x2, y2 = s[1]
            return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
        if kind == "pen":
            xs = [p[0] for p in s[1]]
            ys = [p[1] for p in s[1]]
            return min(xs), min(ys), max(xs), max(ys)
        x, y, txt = s[1]
        f = tk_font((FONT_UI, F(14), "bold"))
        return x, y, x + f.measure(str(txt)), y + S(22)

    def _render_shape(self, s):
        """把单个图形渲染成抗锯齿位图，返回 (PhotoImage, x, y)。"""
        pad = S(12)
        x0, y0, x1, y1 = [float(v) for v in self._shape_bbox(s)]
        w = max(4, int(x1 - x0 + pad * 2))
        h = max(4, int(y1 - y0 + pad * 2))
        ss = 3
        layer = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        ox, oy = (x0 - pad) * ss, (y0 - pad) * ss
        color = "#ff3b30"
        kind = s[0]
        if kind == "rect":
            d.rectangle((s[1][0] * ss - ox, s[1][1] * ss - oy,
                         s[1][2] * ss - ox, s[1][3] * ss - oy),
                        outline=color, width=max(2, S(2) * ss))
        elif kind == "arrow":
            geo = arrow_geometry((s[1][0], s[1][1]), (s[1][2], s[1][3]),
                                 max(2, S(2) * 1.5))
            if geo:
                a, b, tip, left, right = geo
                wpx = max(2, int(round(S(2) * 1.5 * ss)))
                d.line([(a[0] * ss - ox, a[1] * ss - oy),
                        (b[0] * ss - ox, b[1] * ss - oy)], fill=color, width=wpx,
                       joint="curve")
                d.polygon([(tip[0] * ss - ox, tip[1] * ss - oy),
                           (left[0] * ss - ox, left[1] * ss - oy),
                           (right[0] * ss - ox, right[1] * ss - oy)], fill=color)
        elif kind == "pen":
            pts = [(px * ss - ox, py * ss - oy) for px, py in s[1]]
            if len(pts) > 1:
                d.line(pts, fill=color, width=max(2, S(3) * ss), joint="curve")
                r = max(2, S(3) * ss) / 2
                for pt in (pts[0], pts[-1]):
                    d.ellipse((pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r),
                              fill=color)
        elif kind == "text":
            x, y, txt = s[1]
            try:
                font = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc",
                                          F(14) * ss // abs(F(14)) * S(14) if False else int(S(14) * ss))
            except Exception:
                font = None
            d.text((x * ss - ox, y * ss - oy), str(txt), fill=color, font=font)
        layer = layer.resize((w, h), Image.LANCZOS)
        return ImageTk.PhotoImage(layer), int(x0 - pad), int(y0 - pad)

    def _pen_flush(self) -> None:
        self._pen_job = None
        self._pen_t = time.perf_counter()
        self._draw_pen_preview()

    def _draw_pen_preview(self) -> None:
        """画笔的实时预览：和落笔后同一套抗锯齿渲染。"""
        try:
            if self._live is not None:
                self.canvas.delete(self._live)
                if getattr(self, "_shape_photos", None):
                    self._shape_photos.pop(self._live, None)
                self._live = None
            if len(self._stroke) < 2:
                return
            photo, x, y = self._render_shape(("pen", list(self._stroke)))
            self._live = self.canvas.create_image(x, y, image=photo, anchor="nw",
                                                  tags="live")
            if not hasattr(self, "_shape_photos"):
                self._shape_photos = {}
            self._shape_photos[self._live] = photo
        except Exception:
            log("画笔预览失败：\n" + traceback.format_exc())

    def _draw_shape(self, s, tag) -> None:
        try:
            photo, x, y = self._render_shape(s)
            item = self.canvas.create_image(x, y, image=photo, anchor="nw",
                                            tags=tag)
            if not hasattr(self, "_shape_photos"):
                self._shape_photos = {}
            self._shape_photos[item] = photo
        except Exception:
            log("图形渲染失败：\n" + traceback.format_exc())

    def _erase_at(self, x: float, y: float) -> None:
        """橡皮：擦掉光标附近的标注（笔迹按点、矩形/箭头按端点或边框）。"""
        r = S(14)
        keep = []
        hit = False
        for s in self.shapes:
            kind = s[0]
            if kind == "pen":
                if any(abs(px - x) <= r and abs(py - y) <= r for px, py in s[1]):
                    hit = True
                    continue
            elif kind in ("rect", "arrow"):
                x1, y1, x2, y2 = s[1]
                if (abs(x1 - x) <= r and abs(y1 - y) <= r) or \
                        (abs(x2 - x) <= r and abs(y2 - y) <= r):
                    hit = True
                    continue
                if kind == "rect":
                    lx, hx = min(x1, x2), max(x1, x2)
                    ly, hy = min(y1, y2), max(y1, y2)
                    if lx - r <= x <= hx + r and ly - r <= y <= hy + r:
                        # 只在边框附近擦除，避免整块误删
                        near_edge = (abs(x - lx) <= r or abs(x - hx) <= r or
                                     abs(y - ly) <= r or abs(y - hy) <= r)
                        if not near_edge:
                            keep.append(s)
                            continue
                        hit = True
                        continue
            elif kind == "text":
                tx, ty, _t = s[1]
                if abs(tx - x) <= S(24) and abs(ty - y) <= S(16):
                    hit = True
                    continue
            keep.append(s)
        if hit:
            self.shapes = keep
            self._redraw_shapes()

    # ---------- 交互 ----------
    def _press(self, event) -> None:
        self._snapshot()
        self._start = (event.x, event.y)
        self._live = None
        if self.tool != "eraser":
            idx = self._hit_shape(event.x, event.y)
            if idx >= 0:
                self._move_idx = idx
                self._move_origin = self.shapes[idx]
                self._move_pt = (event.x, event.y)
                self._start = None
                self._drag_cursor(True)
                return
        if self.tool == "pen":
            self._stroke = [(event.x, event.y)]
            self._pen_t = 0.0
            self._pen_job = None
            self._live = None
        elif self.tool == "eraser":
            self._erase_at(event.x, event.y)
            self._erasing = True

    def _drag(self, event) -> None:
        if getattr(self, "_move_idx", -1) >= 0:
            dx = event.x - self._move_pt[0]
            dy = event.y - self._move_pt[1]
            kind, data = self._move_origin
            if kind in ("rect", "arrow"):
                new = (data[0] + dx, data[1] + dy, data[2] + dx, data[3] + dy)
            elif kind == "text":
                new = (data[0] + dx, data[1] + dy, data[2])
            else:
                new = [(px + dx, py + dy) for px, py in data]
            self.shapes[self._move_idx] = (kind, new)
            self._redraw_shapes()
            return
        if not self._start:
            return
        if self.tool == "pen":
            px, py = self._stroke[-1]
            if abs(event.x - px) < 2 and abs(event.y - py) < 2:
                return
            self._stroke.append((event.x, event.y))
            now = time.perf_counter()
            if now - self._pen_t < 0.028:
                # 拖动太快时补一帧，保证松手前画面是最新的
                if getattr(self, "_pen_job", None) is None:
                    self._pen_job = self.after(30, self._pen_flush)
                return
            self._pen_t = now
            self._draw_pen_preview()
            return
        if self.tool == "eraser":
            self._erase_at(event.x, event.y)
            return
        if self._live is not None:
            self.canvas.delete(self._live)
        x0, y0 = self._start
        if self.tool == "arrow":
            try:
                photo, px, py = self._render_shape(
                    ("arrow", (x0, y0, event.x, event.y)))
                if self._live is not None:
                    self.canvas.delete(self._live)
                self._live = self.canvas.create_image(px, py, image=photo,
                                                      anchor="nw", tags="live")
                if not hasattr(self, "_shape_photos"):
                    self._shape_photos = {}
                self._shape_photos[self._live] = photo
            except Exception:
                self._live = self.canvas.create_line(
                    x0, y0, event.x, event.y, fill="#ff3b30", width=2,
                    arrow="last", arrowshape=(12, 14, 5))
        else:
            self._live = self.canvas.create_rectangle(
                x0, y0, event.x, event.y, outline="#ff3b30", width=2,
                dash=(4, 3))

    def _crop_apply(self, x0, y0, x1, y1) -> None:
        k = self.scale or 1.0
        bx1, by1 = int(min(x0, x1) / k), int(min(y0, y1) / k)
        bx2, by2 = int(max(x0, x1) / k), int(max(y0, y1) / k)
        bx1 = max(0, min(bx1, self.base.width - 8))
        by1 = max(0, min(by1, self.base.height - 8))
        bx2 = max(bx1 + 8, min(bx2, self.base.width))
        by2 = max(by1 + 8, min(by2, self.base.height))
        if bx2 - bx1 < 12 or by2 - by1 < 12:
            return
        self.base = self.base.crop((bx1, by1, bx2, by2))
        self.shapes = []
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.scale = min(1.0, (sw * 0.8) / self.base.width,
                         (sh * 0.72) / self.base.height)
        self.canvas.configure(width=max(80, int(self.base.width * self.scale)),
                              height=max(60, int(self.base.height * self.scale)))
        self._refresh_base()
        self._redraw_shapes()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"{w}x{h}+{self.winfo_x()}+{self.winfo_y()}")
        try:
            self.on_progress_crop = True
        except Exception:
            pass

    def _release(self, event) -> None:
        if getattr(self, "_move_idx", -1) >= 0:
            self._move_idx = -1
            self._move_origin = None
            self._drag_cursor(False)
            return
        if not self._start:
            return
        x0, y0 = self._start
        x1, y1 = event.x, event.y
        self._start = None
        if self.tool == "crop":
            if self._live is not None:
                self.canvas.delete(self._live)
                self._live = None
            self._crop_apply(x0, y0, x1, y1)
            return
        if self.tool == "pen":
            if getattr(self, "_pen_job", None) is not None:
                try:
                    self.after_cancel(self._pen_job)
                except tk.TclError:
                    pass
                self._pen_job = None
            pts = list(getattr(self, "_stroke", []))
            self._stroke = []
            if self._live is not None:
                self.canvas.delete(self._live)
                self._live = None
            if len(pts) > 1:
                s = ("pen", pts)
                self.shapes.append(s)
                self._draw_shape(s, "shape")
            return
        if self.tool == "eraser":
            self._erasing = False
            return
        if self._live is not None:
            self.canvas.delete(self._live)
            self._live = None
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if self.tool == "text":
            if max(dx, dy) <= S(8):
                self._add_text(x0, y0)
            return
        if self.tool == "arrow":
            if (dx * dx + dy * dy) ** 0.5 < 6:
                return
        elif dx < 4 or dy < 4:
            return
        if self.tool in ("rect", "arrow"):
            s = (self.tool, (x0, y0, x1, y1))
            self.shapes.append(s)
            self._draw_shape(s, "shape")
        elif self.tool in ("mosaic", "blur"):
            self._pixelate(x0, y0, x1, y1, self.tool)
            self._refresh_base()

    def _add_text(self, x: int, y: int) -> None:
        text = TextPrompt.ask(self, "标注文字", "输入要写的文字…",
                              reuse=getattr(self, "_prompt", None))
        if not text:
            return
        s = ("text", (x, y, text))
        self.shapes.append(s)
        self._draw_shape(s, "shape")

    def _pixelate(self, x0: int, y0: int, x1: int, y1: int, mode: str) -> None:
        k = self.scale or 1.0
        box = (int(min(x0, x1) / k), int(min(y0, y1) / k),
               int(max(x0, x1) / k), int(max(y0, y1) / k))
        box = (max(0, box[0]), max(0, box[1]),
               min(self.base.width, box[2]), min(self.base.height, box[3]))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return
        region = self.base.crop(box)
        if mode == "blur":
            region = region.filter(ImageFilter.GaussianBlur(7))
        else:
            small = region.resize((max(1, region.width // 12),
                                   max(1, region.height // 12)), Image.BILINEAR)
            region = small.resize((box[2] - box[0], box[3] - box[1]), Image.NEAREST)
        self.base.paste(region, box)

    # ---------- 输出 ----------
    def _done(self) -> None:
        k = self.scale or 1.0
        out = self.base.copy()
        d = ImageDraw.Draw(out)
        for s in self.shapes:
            if s[0] == "rect":
                x1, y1, x2, y2 = [v / k for v in s[1]]
                d.rectangle((x1, y1, x2, y2), outline="#ff3b30", width=max(2, int(3 / k)))
            elif s[0] == "arrow":
                x1, y1, x2, y2 = [v / k for v in s[1]]
                out = draw_arrow_aa(out, (x1, y1), (x2, y2), "#ff3b30",
                                    width=max(2, int(round(3 / k))))
                d = ImageDraw.Draw(out)
            elif s[0] == "pen":
                pts = [(px / k, py / k) for px, py in s[1]]
                if len(pts) > 1:
                    d.line(pts, fill="#ff3b30", width=max(2, int(3 / k)),
                           joint="curve")
            elif s[0] == "text":
                x, y, text = s[1][0] / k, s[1][1] / k, s[1][2]
                try:
                    font = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc",
                                              max(12, int(16 / k)))
                except Exception:
                    font = None
                d.text((x, y), text, fill="#ff3b30", font=font)
        cb = self.on_done
        self._kill_prompt()
        self.destroy()
        if cb:
            cb(out)


class TextPrompt(tk.Toplevel):
    """App 同款样式的单行输入弹窗（替代 tkinter.simpledialog）。"""

    def __init__(self, master, title: str, hint: str = "", initial: str = ""):
        super().__init__(master)
        self.result: str | None = None
        self._done = tk.IntVar(master=self, value=0)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(18), pady=(S(14), S(16)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x")
        try:
            self._icon = ImageTk.PhotoImage(window_glyph("pencil", S(14)))
            tk.Label(head, image=self._icon, bg=C["window"]).pack(side="left",
                                                                  padx=(0, S(8)))
        except Exception:
            pass
        tk.Label(head, text=title, bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(12), "bold")).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self._finish(None))

        self.field = RoundedField(body, height=S(40), radius=S(12))
        self.field.pack(fill="x", pady=(S(12), 0))
        self.field.entry.insert(0, initial)
        self.field.set_hint(hint or "输入内容…", show=not initial)

        foot = tk.Frame(body, bg=C["window"])
        foot.pack(fill="x", pady=(S(14), 0))
        PillButton(foot, "确定", self._ok, bg=C["accent_soft"], hover="#dfe6ff",
                   fg=C["accent"], font=(FONT_UI, F(12)), padx=S(16),
                   height=S(30), radius=S(15)).pack(side="right")
        PillButton(foot, "取消", lambda: self._finish(None), bg=C["window"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(12)),
                   padx=S(12), height=S(30), radius=S(15)).pack(side="right",
                                                                padx=(0, S(8)))

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._finish(None))
        self.field.entry.bind("<Return>", lambda e: self._ok())

        self.update_idletasks()
        w, h = max(S(360), self.winfo_reqwidth()), self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        self.deiconify()
        self.lift()
        self.focus_force()
        self.field.entry.focus_force()
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))
        self.after(80, lambda: self.field.entry.icursor("end"))

    def _ok(self) -> None:
        text = self.field.entry.get().strip()
        if not text:
            self._finish(None)
            return
        self._finish(text)

    def _finish(self, value) -> None:
        self.result = value
        try:
            self.withdraw()
            self._done.set(self._done.get() + 1)
        except tk.TclError:
            pass

    def open(self, initial: str = "") -> str | None:
        """复用已有窗口：重置内容 -> 显示 -> 等关闭。"""
        self.result = None
        try:
            self.field.entry.delete(0, "end")
            if initial:
                self.field.entry.insert(0, initial)
            self.field.set_hint("输入要写的文字…", show=not initial)
            self.deiconify()
            self.lift()
            self.focus_force()
            self.field.entry.focus_force()
            self.after(20, lambda: self.field.entry.icursor("end"))
            self.wait_variable(self._done)
        except tk.TclError:
            pass
        return self.result

    @classmethod
    def ask(cls, master, title: str, hint: str = "", initial: str = "",
            reuse=None):
        if reuse is not None and getattr(reuse, "winfo_exists", lambda: 0)():
            return reuse.open(initial)
        dlg = cls(master, title, hint, initial)
        return dlg.open(initial)


class ScrollHUD(tk.Toplevel):
    """长截图过程中的悬浮控制条：进度 / 停止 / 完成。"""

    def __init__(self, master, bbox, on_stop, on_done):
        super().__init__(master)
        self.on_stop = on_stop
        self.on_done = on_done
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(padx=S(14), pady=S(10))

        row = tk.Frame(body, bg=C["window"])
        row.pack(fill="x")
        self.dot = tk.Canvas(row, width=S(10), height=S(10), bg=C["window"],
                             highlightthickness=0)
        self.dot.pack(side="left", padx=(0, S(8)))
        self._dot_item = self.dot.create_oval(S(1), S(1), S(9), S(9),
                                              fill=C["accent"], outline="")
        self.lbl = tk.Label(row, text="长截图中…", bg=C["window"], fg=C["text"],
                            font=(FONT_UI, F(12)))
        self.lbl.pack(side="left")

        row2 = tk.Frame(body, bg=C["window"])
        row2.pack(fill="x", pady=(S(8), 0))
        self.info = tk.Label(row2, text="已拼接 00 屏 · 00000px", bg=C["window"],
                             fg=C["dimmer"], font=(FONT_UI, F(11)))
        self.info.pack(side="left")
        PillButton(row2, "完成", self._finish, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(26), radius=S(13)).pack(side="right")
        PillButton(row2, "停止", self._stop, bg=C["panel2"], hover="#e8ebef",
                   fg=C["dim"], font=(FONT_UI, F(11)), padx=S(12),
                   height=S(26), radius=S(13)).pack(side="right", padx=(0, S(6)))

        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        x = max(S(16), min((bbox[0] + bbox[2]) // 2 - w // 2, sw - w - S(16)))
        y = max(S(16), bbox[1] - h - S(12))
        self.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
        self.deiconify()
        self.lift()
        self.after(30, lambda: apply_popup_chrome(self))

    def update_progress(self, frames: int, height: int) -> None:
        try:
            self.info.configure(text=f"已拼接 {frames:>2} 屏 · {height}px")
            self.update_idletasks()
            need = self.winfo_reqwidth()
            if need > self.winfo_width():
                self.geometry(f"{need}x{self.winfo_height()}"
                              f"+{self.winfo_x()}+{self.winfo_y()}")
        except tk.TclError:
            pass

    def set_text(self, text: str) -> None:
        try:
            self.lbl.configure(text=text)
        except tk.TclError:
            pass

    def _finish(self) -> None:
        if self.on_done:
            self.on_done()
        self._close()

    def _stop(self) -> None:
        if self.on_stop:
            self.on_stop()
        self._close()

    def _close(self) -> None:
        try:
            self.destroy()
        except tk.TclError:
            pass


class LongShotPreview(tk.Toplevel):
    """长截图预览：可裁掉顶部/底部若干屏，或重截后再用。"""

    def __init__(self, master, app, image, bbox, on_done, on_retry):
        super().__init__(master)
        self.app = app
        self.image = image
        self.bbox = bbox
        self.on_done = on_done
        self.on_retry = on_retry
        self.screen_h = max(1, int(bbox[3]) - int(bbox[1]))
        self._top_screens = 0
        self._bottom_screens = 0
        self._photo = None

        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(14), pady=(S(12), S(12)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x", pady=(0, S(8)))
        tk.Label(head, text="长截图预览", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(14), "bold")).pack(side="left")
        self.size_lbl = tk.Label(head, text="", bg=C["window"], fg=C["dimmer"],
                                 font=(FONT_UI, F(11)))
        self.size_lbl.pack(side="left", padx=(S(10), 0))
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())
        make_draggable(self, head)

        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        max_w, max_h = int(sw * 0.62), int(sh * 0.60)
        self.scale = min(1.0, max_w / self.image.width,
                         max_h / self.image.height)
        disp_w = max(120, int(self.image.width * self.scale))
        disp_h = max(80, int(self.image.height * self.scale))

        self.canvas = tk.Canvas(body, width=disp_w, height=disp_h,
                                bg=C["panel2"], highlightthickness=0)
        self.canvas.pack()

        ctrl = tk.Frame(body, bg=C["window"])
        ctrl.pack(fill="x", pady=(S(10), 0))
        PillButton(ctrl, "顶部 -", lambda: self._trim(-1, 0),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(10), height=S(28),
                   radius=S(14)).pack(side="left")
        PillButton(ctrl, "顶部 +", lambda: self._trim(1, 0),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(10), height=S(28),
                   radius=S(14)).pack(side="left", padx=(S(4), S(12)))
        PillButton(ctrl, "底部 -", lambda: self._trim(0, -1),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(10), height=S(28),
                   radius=S(14)).pack(side="left")
        PillButton(ctrl, "底部 +", lambda: self._trim(0, 1),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(10), height=S(28),
                   radius=S(14)).pack(side="left", padx=(S(4), 0))

        foot = tk.Frame(body, bg=C["window"])
        foot.pack(fill="x", pady=(S(10), 0))
        PillButton(foot, "重截", self._retry, bg=C["panel2"], hover=C["hover"],
                   fg=C["dim"], font=(FONT_UI, F(11)), padx=S(14),
                   height=S(30), radius=S(15)).pack(side="left")
        PillButton(foot, "完成", self._finish, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(12)),
                   padx=S(16), height=S(30), radius=S(15)).pack(side="right")
        self.trim_lbl = tk.Label(foot, text="", bg=C["window"], fg=C["dimmer"],
                                 font=(FONT_UI, F(11)))
        self.trim_lbl.pack(side="right", padx=(0, S(12)))

        self._redraw()
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.deiconify()
        self.lift()
        remember_position(self, self.app, "longshot")
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))

    def _current(self):
        top = self._top_screens * self.screen_h
        bottom = self._bottom_screens * self.screen_h
        h = self.image.height - top - bottom
        if h < 40:
            return self.image
        return self.image.crop((0, top, self.image.width, top + h))

    def _redraw(self) -> None:
        img = self._current()
        disp = img
        if self.scale < 1:
            disp = img.resize((max(1, int(img.width * self.scale)),
                               max(1, int(img.height * self.scale))),
                              Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.configure(width=disp.width, height=disp.height)
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")
        self.size_lbl.configure(text=f"{img.width} x {img.height}")
        trimmed = self._top_screens or self._bottom_screens
        self.trim_lbl.configure(
            text=f"已裁 上{self._top_screens} 下{self._bottom_screens}" if trimmed else "")

    def _trim(self, dt: int, db: int) -> None:
        old_top, old_bottom = self._top_screens, self._bottom_screens
        self._top_screens = max(0, self._top_screens + dt)
        self._bottom_screens = max(0, self._bottom_screens + db)
        if self._current().height < 40:
            self._top_screens, self._bottom_screens = old_top, old_bottom
            return
        self._redraw()
        self.update_idletasks()
        self.geometry(f"{max(self.winfo_width(), self.winfo_reqwidth())}"
                      f"x{self.winfo_reqheight()}+{self.winfo_x()}+{self.winfo_y()}")

    def _retry(self) -> None:
        bbox = self.bbox
        self.destroy()
        self.on_retry(bbox)

    def _finish(self) -> None:
        img = self._current()
        self.destroy()
        self.on_done(img)


class SettingsWindow(tk.Toplevel):
    """设置窗：分组排布，改动即时保存。"""

    TOGGLES = (
        ("copy_image", "截图入剪贴板"),
        ("auto_fit", "窗口尺寸自适应"),
        ("ask_before_analyze", "框选后先问再分析"),
        ("typing_sound", "打字音效"),
        ("dark_theme", "深色模式（新窗口生效）"),
        ("clipboard_watch", "剪贴板接管"),
        ("clipboard_text_watch", "剪贴板文字也接管"),
        ("privacy_mask", "敏感信息自动打码"),
        ("history_enabled", "记录对话历史"),
    )

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.cfg = app.cfg
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        self._scroll_canvas = tk.Canvas(self, bg=C["window"],
                                        highlightthickness=0, bd=0)
        self._scroll_canvas.pack(fill="both", expand=True)
        self._scroll_inner = tk.Frame(self._scroll_canvas, bg=C["window"])
        self._scroll_win = self._scroll_canvas.create_window(
            0, 0, window=self._scroll_inner, anchor="nw")
        self._scroll_inner.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.configure(
                scrollregion=self._scroll_canvas.bbox("all")))
        self._scroll_canvas.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.itemconfigure(self._scroll_win,
                                                        width=e.width))

        body = tk.Frame(self._scroll_inner, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(22), pady=(S(16), S(14)))

        # ---------- 标题 ----------
        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x", pady=(0, S(6)))
        tk.Label(head, text="设置", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(16), "bold")).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())
        ToolTip(close, "关闭（Esc）")

        tk.Label(body, text="改动即时生效", bg=C["window"], fg=C["dimmer"],
                 font=(FONT_UI, F(11))).pack(anchor="w", pady=(0, S(10)))
        make_draggable(self, head)

        self.toggle_btns: dict = {}

        # ---------- 账户 ----------
        # ---------- 分页 ----------
        tabs = tk.Frame(body, bg=C["window"])
        tabs.pack(fill="x", pady=(0, S(8)))
        self.pages: dict = {}
        self.tab_btns: dict = {}
        for key, label in (("acct", "账户"), ("look", "外观"),
                           ("behave", "行为"), ("other", "其他")):
            btn = PillButton(tabs, label, lambda k=key: self._show_page(k),
                             bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                             font=(FONT_UI, F(11)), padx=S(14), height=S(28),
                             radius=S(14))
            btn.pack(side="left", padx=(0, S(6)))
            self.tab_btns[key] = btn
        self.pages_host = tk.Frame(body, bg=C["window"])
        self.pages_host.pack(fill="both", expand=True)
        for key in ("acct", "look", "behave", "other"):
            self.pages[key] = tk.Frame(self.pages_host, bg=C["window"])
        row = self._row(self.pages['acct'])
        self._label(row, "API Key")
        self.key_btn = PillButton(row, "", self._edit_key, bg=C["panel2"],
                                  hover=C["hover"], fg=C["dim"],
                                  font=(FONT_UI, F(11)), padx=S(12),
                                  height=S(28), radius=S(14), min_width=S(150))
        self.key_btn.pack(side="right")
        self._refresh_key()

        row = self._row(self.pages['acct'])
        self._label(row, "模型")
        self.model_btn = PillButton(row, "", self._pick_model, bg=C["panel2"],
                                    hover=C["hover"], fg=C["dim"],
                                    font=(FONT_UI, F(11)), padx=S(12),
                                    height=S(28), radius=S(14), min_width=S(150))
        self.model_btn.pack(side="right")

        # ---------- 外观 ----------
        row = self._row(self.pages['look'])
        self._label(row, "字号")
        wrap = tk.Frame(row, bg=C["window"])
        wrap.pack(side="right")
        PillButton(wrap, "−", self._font_down, bg=C["panel2"], hover=C["hover"],
                   fg=C["dim"], font=(FONT_UI, F(13)), padx=0, height=S(28),
                   radius=S(14), min_width=S(30)).pack(side="left")
        self.font_lbl = tk.Label(wrap, text="", bg=C["window"], fg=C["text"],
                                 font=(FONT_UI, F(12), "bold"), width=5)
        self.font_lbl.pack(side="left", padx=S(2))
        PillButton(wrap, "+", self._font_up, bg=C["panel2"], hover=C["hover"],
                   fg=C["dim"], font=(FONT_UI, F(13)), padx=0, height=S(28),
                   radius=S(14), min_width=S(30)).pack(side="left")
        PillButton(wrap, "重置", self._font_reset, bg=C["window"],
                   hover=C["hover"], fg=C["dimmer"], font=(FONT_UI, F(11)),
                   padx=S(8), height=S(28), radius=S(14)).pack(side="left",
                                                               padx=(S(8), 0))

        row = self._row(self.pages['look'])
        self._label(row, "深色模式（新窗口生效）")
        self._dark_switch(row, "dark_theme")


        for key, label in self.TOGGLES:
            if key == "dark_theme":
                continue
            row = self._row(self.pages['behave'])
            self._label(row, label)
            sw = ToggleSwitch(row, bool(self.cfg.get(key, True)),
                              lambda k=key: self._toggle(k))
            sw.pack(side="right")
            self.toggle_btns[key] = sw

        # ---------- 其他 ----------

        row = self._row(self.pages['other'])
        self._label(row, "开机自动启动")
        self.startup_btn = ToggleSwitch(row, startup_enabled(),
                                        self._toggle_startup)
        self.startup_btn.pack(side="right")
        self._refresh_startup()

        unlocked = len((getattr(app, "stats", None).data.get("unlocked") or [])
                       if getattr(app, "stats", None) else [])
        row = self._row(self.pages['other'])
        self._label(row, "成就")
        self.achv_btn = PillButton(row, f"{unlocked} / {len(ACHIEVEMENTS)}  ›",
                   lambda: AchievementsWindow(self, self.app),
                   bg=C["panel2"], hover=C["hover"], fg=C["accent"],
                   font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                   radius=S(14), min_width=S(90))
        self.achv_btn.pack(side="right")

        row = self._row(self.pages['other'])
        self._label(row, "快捷键")
        PillButton(row, "修改  ›", lambda: HotkeyWindow(self, self.app),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                   radius=S(14), min_width=S(90)).pack(side="right")

        row = self._row(self.pages['other'])
        self._label(row, "本地模型")
        self.ollama_btn = PillButton(row, "检测中…", self._use_local_model,
                                     bg=C["panel2"], hover=C["hover"],
                                     fg=C["dimmer"], font=(FONT_UI, F(11)),
                                     padx=S(12), height=S(28), radius=S(14),
                                     min_width=S(150))
        self.ollama_btn.pack(side="right")
        self._probe_ollama()

        row = self._row(self.pages['other'])
        self._label(row, "模板")
        PillButton(row, "导入", self._import_templates, bg=C["panel2"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(10), height=S(28), radius=S(14)).pack(side="right")
        PillButton(row, "导出", self._export_templates, bg=C["panel2"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(10), height=S(28), radius=S(14)).pack(side="right",
                                                               padx=(0, S(6)))

        row = self._row(self.pages['other'])
        self._label(row, "预设问题")
        self.preset_btn = PillButton(
            row, "", lambda: PresetWindow(self, self.app, on_change=self._refresh_preset),
            bg=C["panel2"], hover=C["hover"], fg=C["dim"],
            font=(FONT_UI, F(11)), padx=S(12), height=S(28), radius=S(14),
            min_width=S(90))
        self.preset_btn.pack(side="right")
        self._refresh_preset()

        row = self._row(self.pages['other'])
        self._label(row, "诊断")
        PillButton(row, "导出诊断包", self._export_diagnostic, bg=C["panel2"],
                   hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(14)).pack(side="right")

        row = self._row(self.pages['other'])
        self._label(row, "配置文件")
        PillButton(row, "打开文件夹", lambda: os.startfile(str(DATA_DIR)),
                   bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                   font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                   radius=S(14)).pack(side="right")

        tk.Label(body, text="快捷键：改 config.json 的 hotkey，重启生效",
                 bg=C["window"], fg=C["dimmer"], font=(FONT_UI, F(10))
                 ).pack(anchor="w", pady=(S(6), 0))

        # ---------- 底部 ----------
        foot = tk.Frame(body, bg=C["window"])
        foot.pack(fill="x", pady=(S(12), 0))
        tk.Label(foot, text=f"v{APP_VERSION}", bg=C["window"],
                 fg=C["dimmer"], font=(FONT_UI, F(10))).pack(side="left")
        PillButton(foot, "关闭", self._save, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(12)),
                   padx=S(16), height=S(30), radius=S(15)).pack(side="right")

        self._refresh()
        # 先把页面建好、尺寸算完、位置定好，最后只 deiconify 一次。
        self._show_page("acct")
        self.update_idletasks()
        w = max(S(360), self._scroll_inner.winfo_reqwidth())
        h = self._enable_scroll()
        sw_, sh_ = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw_ - w) // 2}+{max(0, (sh_ - h) // 2)}")
        remember_position(self, self.app, "settings")
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._save())
        self.bind("<Tab>", lambda e: self._focus_next(1))
        self.bind("<Shift-Tab>", lambda e: self._focus_next(-1))
        self.bind("<ISO_Left_Tab>", lambda e: self._focus_next(-1))
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))
        self.deiconify()
        self.lift()
        self.focus_force()

    def _show_page(self, key: str) -> None:
        """切换分页：只显示选中的一页，窗口高度跟随内容。"""
        for k, frame in self.pages.items():
            try:
                if k == key:
                    frame.pack(fill="both", expand=True)
                else:
                    frame.pack_forget()
            except tk.TclError:
                pass
        for k, btn in self.tab_btns.items():
            # 选中页：淡强调底色 + 强调文字；未选中：普通底色 + 灰字。
            # 必须走 set_style 改按钮自身的配色，否则鼠标移入/移出会把高亮刷回灰色。
            on = (k == key)
            try:
                btn.set_style(
                    bg=C["accent_soft"] if on else C["panel2"],
                    hover=C["accent_soft"] if on else C["hover"],
                    fg=C["accent"] if on else C["dim"],
                    hover_fg=C["accent"] if on else C["dim"])
            except Exception:
                pass
        self._current_page = key
        try:
            self.pages_host.update_idletasks()
            self._scroll_inner.update_idletasks()
            self.update_idletasks()
            avail = int(self.winfo_screenheight() * 0.86)
            need = self._scroll_inner.winfo_reqheight()
            h = min(need, avail)
            self._scroll_canvas.configure(
                height=h,
                scrollregion=(0, 0, max(1, self._scroll_inner.winfo_reqwidth()), need))
            mapped = bool(self.winfo_ismapped())
            if mapped:
                self.geometry(f"{self.winfo_width()}x{h}+{self.winfo_x()}+{self.winfo_y()}")
                self.update_idletasks()
                # 高度没变就别重设区域（省一次 SetWindowRgn + 重排）
                if abs(h - getattr(self, "_last_h", -1)) > 2:
                    self._last_h = h
                    set_rounded_region(self, S(12))
            else:
                self._last_h = h
            try:
                shadow = getattr(self, "_shadow", None)
                if shadow is not None:
                    hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
                    shadow.sync(hwnd, self.winfo_rootx(), self.winfo_rooty(),
                                self.winfo_width(), self.winfo_height())
            except Exception:
                pass
        except tk.TclError:
            pass

    # ---------- 布局辅助 ----------
    def _section(self, parent, title: str) -> None:
        tk.Label(parent, text=title, bg=C["window"], fg=C["dimmer"],
                 font=(FONT_UI, F(11), "bold")).pack(anchor="w",
                                                     pady=(S(8), S(1)))

    def _row(self, parent) -> tk.Frame:
        row = tk.Frame(parent, bg=C["window"])
        row.pack(fill="x", pady=S(2))
        return row

    def _label(self, row, text: str) -> None:
        tk.Label(row, text=text, bg=C["window"], fg=C["dim"],
                 font=(FONT_UI, F(12)), anchor="w").pack(side="left")

    def _dark_switch(self, row, key: str) -> None:
        sw = ToggleSwitch(row, self.cfg.get("theme") == "dark",
                          lambda k=key: self._toggle(k))
        sw.pack(side="right")
        self.toggle_btns[key] = sw

    def _font_reset(self) -> None:
        self.cfg["font_scale"] = 1.0
        save_config(self.cfg)
        set_font_scale(1.0)
        self._refresh()
        self.app.toast("字号已重置为 100%")

    def _refresh(self) -> None:
        try:
            self.font_lbl.configure(text=f"{int(round(float(self.cfg.get('font_scale', 1.0)) * 100))}%")
        except Exception:
            pass
        try:
            self.model_btn.itemconfigure(self.model_btn._text,
                                         text=str(self.cfg.get("model", "")))
        except tk.TclError:
            pass
        for key, sw in self.toggle_btns.items():
            try:
                if key == "dark_theme":
                    sw.set(self.cfg.get("theme") == "dark")
                else:
                    sw.set(bool(self.cfg.get(key, True)))
            except Exception:
                pass
        self._refresh_key()
        self._refresh_startup()

    def _refresh_key(self) -> None:
        key = str(self.cfg.get("api_key") or "").strip()
        if key:
            tail = key[-4:] if len(key) > 8 else ""
            text = f"已设置 ···{tail}  ✎" if tail else "已设置  ✎"
        else:
            text = "未设置 · 点击添加"
        try:
            self.key_btn.itemconfigure(self.key_btn._text, text=text)
        except tk.TclError:
            pass

    def _edit_key(self) -> None:
        try:
            val = TextPrompt.ask(self, "DeepSeek API Key",
                                 "粘贴以 sk- 开头的 Key…")
        except Exception:
            log("输入 Key 失败：\n" + traceback.format_exc())
            return
        val = (val or "").strip()
        if not val:
            return
        self.cfg["api_key"] = val
        save_config(self.cfg)
        try:
            self.app.key = val
            self.app.client.key = val
        except Exception:
            log("注入 Key 失败：\n" + traceback.format_exc())
        self._refresh_key()
        try:
            self.app.toast("API Key 已保存")
        except Exception:
            pass

    def _enable_scroll(self) -> int:
        """内容超出屏幕高度时限制窗口高度并启用滚轮，返回最终高度。"""
        try:
            inner_h = self._scroll_inner.winfo_reqheight()
            avail = int(self.winfo_screenheight() * 0.86)
            if inner_h <= avail:
                return inner_h
            self._scroll_canvas.configure(height=avail)
            self._scroll_canvas.configure(
                scrollregion=(0, 0, max(1, self._scroll_inner.winfo_reqwidth()),
                              inner_h))

            def _wheel(e):
                self._scroll_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
                return "break"

            self._scroll_canvas.bind("<MouseWheel>", _wheel)
            return avail
        except Exception:
            log(traceback.format_exc())
            return self._scroll_inner.winfo_reqheight()

    TEMPLATE_KEYS = ("ask_presets", "personas", "initial_prompt",
                     "default_question")

    def _set_ollama_state(self, ok: bool) -> None:
        try:
            self.ollama_btn.itemconfigure(
                self.ollama_btn._text, text=("可用 · 切换" if ok else "未检测到"))
            self.ollama_btn.itemconfigure(
                self.ollama_btn._text,
                fill=C["accent"] if ok else C["dimmer"])
        except tk.TclError:
            pass

    def _probe_ollama(self) -> None:
        """后台探测 ollama（结果经队列回主线程），避免打开设置时卡 0.6 秒。"""
        base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
        q: queue.Queue = queue.Queue()

        def work():
            q.put(ollama_available(base))

        threading.Thread(target=work, daemon=True).start()

        def poll(n=0):
            try:
                ok = q.get_nowait()
            except queue.Empty:
                if n < 30 and self.winfo_exists():
                    self.after(100, lambda: poll(n + 1))
                return
            self._set_ollama_state(ok)

        self.after(100, poll)

    def _use_local_model(self) -> None:
        """点一下：可用就列出本地模型让你选，否则给提示。"""
        base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
        model = str(self.cfg.get("ollama_model") or "qwen2.5vl:7b")
        client = OllamaClient(base, model)
        models = client.list_models()
        if not models:
            self.app.toast("没检测到 ollama；先运行 `ollama serve` 并 pull 一个视觉模型")
            return
        if len(models) == 1:
            self._apply_ollama(models[0])
            return
        popup_menu(self.ollama_btn, models, model, self._apply_ollama)

    def _apply_ollama(self, name: str) -> None:
        self.cfg["ollama_model"] = name
        save_config(self.cfg)
        if self.app._use_ollama():
            self._set_ollama_state(True)
            self.app.toast(f"本地模型：{name}")

    def _export_templates(self) -> None:
        """把预设问题、人格、默认提问导出成一个可分享的 JSON。"""
        try:
            from tkinter import filedialog
            data = {k: self.cfg.get(k) for k in self.TEMPLATE_KEYS
                    if self.cfg.get(k) is not None}
            path = filedialog.asksaveasfilename(
                title="导出模板", defaultextension=".json",
                initialfile="snapask-templates.json",
                filetypes=[("JSON", "*.json")])
            if not path:
                return
            Path(path).write_text(
                json.dumps({"version": APP_VERSION, "templates": data},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            self.app.toast("模板已导出")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出失败：{exc}")

    def _import_templates(self) -> None:
        try:
            from tkinter import filedialog
            path = filedialog.askopenfilename(
                title="导入模板", filetypes=[("JSON", "*.json")])
            if not path:
                return
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            data = raw.get("templates", raw)
            used = []
            if isinstance(data.get("ask_presets"), list):
                presets = [str(x).strip() for x in data["ask_presets"]
                           if str(x).strip()][:10]
                if presets:
                    self.cfg["ask_presets"] = presets
                    used.append("预设问题")
            if isinstance(data.get("personas"), dict):
                personas = {str(k): str(v) for k, v in data["personas"].items()
                            if str(k).strip() and str(v).strip()}
                if personas:
                    self.cfg["personas"] = personas
                    used.append("人格")
            for key, label in (("initial_prompt", "默认提问"),
                               ("default_question", "追问默认值")):
                val = data.get(key)
                if isinstance(val, str) and val.strip():
                    self.cfg[key] = val.strip()
                    used.append(label)
            if not used:
                self.app.toast("这个文件里没有可用模板")
                return
            save_config(self.cfg)
            self.app.toast("已导入：" + "、".join(used))
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导入失败：{exc}")

    def _export_diagnostic(self) -> None:
        """把日志、脱敏配置、系统信息打成一个 zip，方便排查问题。"""
        try:
            import platform as _platform
            import zipfile as _zip
            redacted = dict(self.cfg)
            key = str(redacted.get("api_key") or "")
            redacted["api_key"] = (key[:4] + "***" + key[-4:]) if len(key) > 8 else ("***" if key else "")
            info = [
                f"版本: {APP_VERSION}",
                f"Python: {sys.version}",
                f"系统: {_platform.platform()}",
                f"屏幕: {self.winfo_screenwidth()}x{self.winfo_screenheight()}",
                f"数据目录: {DATA_DIR}",
                f"冻结: {getattr(sys, 'frozen', False)}",
            ]
            out = desktop_dir() / f"SnapAsk诊断_{time.strftime('%Y%m%d_%H%M%S')}.zip"
            with _zip.ZipFile(out, "w", _zip.ZIP_DEFLATED) as z:
                if LOG_PATH.exists():
                    z.write(LOG_PATH, "app.log")
                z.writestr("config.json", json.dumps(redacted, ensure_ascii=False, indent=2))
                if STATS_PATH.exists():
                    z.write(STATS_PATH, "stats.json")
                z.writestr("system.txt", "\n".join(info) + "\n")
            self.app.toast(f"诊断包已导出：{out.name}")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出失败：{exc}")

    def _focus_next(self, delta: int) -> str:
        """Tab / Shift+Tab 在开关之间移动焦点，空格切换。"""
        order = [self.toggle_btns[k] for k, _ in self.TOGGLES if k in self.toggle_btns]
        order.append(self.startup_btn)
        if not order:
            return "break"
        cur = self.focus_get()
        try:
            idx = order.index(cur)
        except ValueError:
            idx = -1
        idx = (idx + delta) % len(order)
        try:
            order[idx].focus_force()
        except tk.TclError:
            pass
        return "break"

    def _refresh_achievements(self) -> None:
        try:
            stats = getattr(self.app, "stats", None)
            n = len((stats.data.get("unlocked") or []) if stats else [])
            self.achv_btn.itemconfigure(self.achv_btn._text,
                                        text=f"{n} / {len(ACHIEVEMENTS)}  ›")
        except Exception:
            pass

    def _refresh_preset(self) -> None:
        try:
            n = len(self.cfg.get("ask_presets") or [])
            self.preset_btn.itemconfigure(self.preset_btn._text, text=f"{n} 个  ›")
        except Exception:
            pass

    def _refresh_startup(self) -> None:
        self.startup_btn.set(startup_enabled(), animate=False)

    def _toggle_startup(self) -> None:
        on = not startup_enabled()
        ok = set_startup(on)
        self._refresh_startup()
        try:
            self.app._sync_tray_state()
        except Exception:
            pass
        if ok:
            self.app.toast("已开启开机自启" if on else "已关闭开机自启")
        else:
            self.app.toast("设置开机自启失败，详见 app.log")

    def _pick_model(self) -> None:
        models = [m for m in (self.cfg.get("models") or []) if m]
        if not models:
            models = [str(self.cfg.get("model", "deepseek-flash"))]
        popup_menu(self.model_btn, models, str(self.cfg.get("model", "")),
                   self._set_model)

    def _set_model(self, name: str) -> None:
        self.cfg["model"] = name
        save_config(self.cfg)
        try:
            self.app.client.model = name
        except Exception:
            pass
        self._refresh()

    def _font_up(self) -> None:
        cur = float(self.cfg.get("font_scale", 1.0))
        self.cfg["font_scale"] = min(1.5, round(cur + 0.05, 2))
        save_config(self.cfg)
        set_font_scale(self.cfg["font_scale"])
        self._refresh()

    def _font_down(self) -> None:
        cur = float(self.cfg.get("font_scale", 1.0))
        self.cfg["font_scale"] = max(0.8, round(cur - 0.05, 2))
        save_config(self.cfg)
        set_font_scale(self.cfg["font_scale"])
        self._refresh()

    def _toggle(self, key: str) -> None:
        val = bool(self.toggle_btns[key]._on)
        if key == "dark_theme":
            busy = False
            try:
                w = getattr(self.app, "win", None)
                busy = bool(w is not None and alive(w) and getattr(w, "busy", False))
            except Exception:
                busy = False
            if busy:
                try:
                    self.toggle_btns[key].set(not val, animate=False)
                except Exception:
                    pass
                self.app.toast("正在生成回答，等结束再切换主题")
                return
            self.cfg["theme"] = "dark" if val else "light"
            try:
                save_config(self.cfg)
            except Exception:
                log("保存设置失败：\n" + traceback.format_exc())
            if hasattr(self.app, "apply_theme_live"):
                self.app.apply_theme_live(val)
            else:
                set_theme(val)
                self._refresh()
            return
        else:
            self.cfg[key] = val
        try:
            save_config(self.cfg)
        except Exception:
            log("保存设置失败：\n" + traceback.format_exc())
        self._refresh()

    def _save(self) -> None:
        save_config(self.cfg)
        self.destroy()




def click_sound() -> bytes | None:
    """合成一个极短的键盘敲击声（内存 wav，不落盘）。"""
    global _CLICK_WAV
    if _CLICK_WAV is not None:
        return _CLICK_WAV
    try:
        import io as _io
        import random
        import struct
        import wave

        rate = 22050
        n = int(rate * 0.022)
        buf = bytearray()
        for i in range(n):
            env = (1.0 - i / n) ** 2
            v = random.uniform(-1, 1) * 0.35 * env
            buf.extend(struct.pack("<h", int(v * 32767)))
        out = _io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(buf))
        _CLICK_WAV = out.getvalue()
    except Exception:
        log(traceback.format_exc())
        _CLICK_WAV = b""
    return _CLICK_WAV


_SPEAK_PROC = None


def speak_text(text: str) -> bool:
    """用 Windows 自带 SAPI 朗读文本（PowerShell 调 System.Speech，无需额外依赖）。"""
    global _SPEAK_PROC
    text = (text or "").strip()
    if not text:
        return False
    stop_speaking()
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.Rate=0;$t=[Console]::In.ReadToEnd();"
        "if($t.Trim().Length -gt 0){$s.Speak($t)}"
    )
    try:
        _SPEAK_PROC = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        _SPEAK_PROC.stdin.write(text[:4000])
        _SPEAK_PROC.stdin.close()
        return True
    except Exception:
        log("朗读失败：\n" + traceback.format_exc())
        return False


def stop_speaking() -> None:
    global _SPEAK_PROC
    proc, _SPEAK_PROC = _SPEAK_PROC, None
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


def play_click() -> None:
    try:
        import winsound
        data = click_sound()
        if data:
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC
                              | winsound.SND_NODEFAULT)
    except Exception:
        pass


def _grab_bbox(bbox) -> Image.Image:
    x1, y1, x2, y2 = [int(v) for v in bbox]
    return ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)


MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120
_CLICK_WAV = None


def _scroll_at(x: int, y: int, clicks: int) -> None:
    """在指定屏幕坐标滚动鼠标滚轮（负值向下）。"""
    try:
        USER32.SetCursorPos(int(x), int(y))
        MOUSEEVENTF_WHEEL = 0x0800
        for _ in range(abs(clicks)):
            USER32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0,
                               -120 if clicks > 0 else 120, 0)
            time.sleep(0.01)
    except Exception:
        log("滚动失败：\n" + traceback.format_exc())


def _verify_overlap(top: Image.Image, bottom: Image.Image, k: int) -> float:
    """校验「重叠 k 像素」是否成立：切多条带逐一比对，返回最大差异（0=完全一致）。"""
    try:
        y = top.height - k
        if k < 12 or y < 0:
            return 1.0
        bands = 6
        bh = max(10, k // bands)
        worst = 0.0
        checked = 0
        for i in range(bands):
            off = int(i * (k - bh) / max(1, bands - 1))
            a = top.crop((0, y + off, top.width, y + off + bh)).convert("L")
            b = bottom.crop((0, off, bottom.width, off + bh)).convert("L")
            pa = list(a.resize((160, 12)).getdata())
            pb = list(b.resize((160, 12)).getdata())
            ink_a = sum(1 for v in pa if v < 210) / len(pa)
            ink_b = sum(1 for v in pb if v < 210) / len(pb)
            if ink_a < 0.01 and ink_b < 0.01:
                continue
            if abs(ink_a - ink_b) > 0.15:
                return 1.0
            checked += 1
            diff = sum(abs(x - y2) for x, y2 in zip(pa, pb)) / (len(pa) * 255.0)
            worst = max(worst, diff)
        if checked < 2:
            return 1.0
        return worst
    except Exception:
        return 1.0


def _find_overlap(top: Image.Image, bottom: Image.Image,
                  expected_delta: int = 0, window: int = 60) -> int:
    """找重叠高度：取差异最小的 k（不是第一个达标的），更抗周期内容干扰。"""
    try:
        h = min(top.height, bottom.height)
        best_k, best_d = 0, 1.0

        def scan(lo: int, hi: int, step: int = 1):
            nonlocal best_k, best_d
            for k in range(hi, lo - 1, -step):
                d = _verify_overlap(top, bottom, k)
                if d < best_d:
                    best_k, best_d = k, d
                    if d <= 0.001:
                        return True
            return False

        if expected_delta > 0:
            center = h - expected_delta
            if scan(max(16, center - window), min(h - 12, center + window)):
                return best_k
            if best_d < 0.02:
                return best_k
        if scan(16, h - 12, 2):
            return best_k
        if best_k:
            lo, hi = max(16, best_k - 3), min(h - 12, best_k + 3)
            for k in range(hi, lo - 1, -1):
                d = _verify_overlap(top, bottom, k)
                if d < best_d:
                    best_k, best_d = k, d
        return best_k if best_d < 0.02 else 0
    except Exception:
        return 0


def _status(cb, text: str) -> None:
    if cb is None:
        return
    try:
        cb(text)
    except Exception:
        pass


def _wait_stable(bbox, timeout: float = 0.6, on_wait=None):
    """反复抓帧直到画面稳定（两帧几乎一致），返回稳定帧；超时返回最后一帧。"""
    if on_wait is not None:
        try:
            on_wait()
        except Exception:
            pass
    prev = _grab_bbox(bbox)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        time.sleep(0.08)
        cur = _grab_bbox(bbox)
        if cur.size != prev.size:
            return cur
        try:
            if _mostly_same(prev, cur, thr=0.004):
                return cur
        except Exception:
            return cur
        prev = cur
    return prev


def scroll_capture(bbox, max_frames: int = 12, on_progress=None,
                   cancel=None, target_ratio: float = 0.30, on_status=None):
    """自动滚动拼接长截图：稳定等待 + 自适应步长 + 进度回调 + 可中断。"""
    try:
        x1, y1, x2, y2 = [int(v) for v in bbox]
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        H = max(1, y2 - y1)
        prev = _wait_stable(bbox, on_wait=lambda: _status(on_status, "等待渲染…"))
        canvas = prev.copy()
        frames = 1
        notches = 4
        last_delta = 0
        target_delta = int(H * (1 - target_ratio))
        for _ in range(max_frames - 1):
            if cancel is not None and cancel.is_set():
                break
            _scroll_at(cx, cy, notches)
            frame = _wait_stable(
                bbox, on_wait=lambda: _status(on_status, "等待渲染…"))
            if frame.size != prev.size:
                break
            if _mostly_same(prev, frame, thr=0.002):
                break
            overlap = _find_overlap(prev, frame, expected_delta=last_delta)
            if overlap <= 8:
                _scroll_at(cx, cy, -max(1, notches // 2))
                frame = _wait_stable(
                    bbox, on_wait=lambda: _status(on_status, "回退重试…"))
                overlap = _find_overlap(prev, frame, expected_delta=last_delta)
                if overlap <= 8:
                    break
            delta = max(1, prev.height - overlap)
            last_delta = delta
            tail = frame.crop((0, overlap, frame.width, frame.height))
            if tail.height <= 4:
                break
            merged = Image.new("RGB", (canvas.width, canvas.height + tail.height))
            merged.paste(canvas, (0, 0))
            merged.paste(tail, (0, canvas.height))
            canvas = merged
            prev = frame
            frames += 1
            if on_progress:
                try:
                    on_progress(frames, canvas.height)
                except Exception:
                    pass
            _status(on_status, "长截图中…")
            if delta > 0:
                notches = max(1, min(6, int(round(notches * target_delta / delta))))
            if canvas.height > 16000:
                break
        return canvas
    except Exception:
        log("滚动截图失败：\n" + traceback.format_exc())
        return None


def _is_blank(*a, **kw):
    return is_blank(*a, **kw)


def _mostly_same(*a, **kw):
    return mostly_same(*a, **kw)


class ToolTip:
    """悬停 0.4 秒后浮出的圆角提示条。"""

    _current = None

    def __init__(self, widget, text: str, delay: int = 400):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None) -> None:
        self._cancel()
        try:
            self._job = self.widget.after(self.delay, self._show)
        except tk.TclError:
            self._job = None

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _hide(self, _e=None) -> None:
        self._cancel()
        if ToolTip._current is not None:
            try:
                ToolTip._current.destroy()
            except tk.TclError:
                pass
            ToolTip._current = None

    def _show(self) -> None:
        self._job = None
        if not alive(self.widget):
            return
        if not str(self.text or "").strip():
            return                      # 没内容就别弹一个空白框
        self._hide()
        try:
            tip = tk.Toplevel(self.widget)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg=C["border"])
            tk.Label(tip, text=self.text, bg=C["window"], fg=C["text"],
                     font=(FONT_UI, F(10)), padx=S(9), pady=S(4)).pack(
                padx=1, pady=1)
            tip.update_idletasks()
            w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
            wx = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            wy = self.widget.winfo_rooty() + self.widget.winfo_height() + S(6)
            sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
            x = max(S(6), min(wx - w // 2, sw - w - S(6)))
            y = min(wy, sh - h - S(6))
            tip.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
            tip.after(10, lambda: (set_rounded_region(tip, S(8)),
                       apply_popup_chrome(tip)))
            ToolTip._current = tip
        except tk.TclError:
            pass


class PinWindow(tk.Toplevel):
    """把截图钉在屏幕上：置顶、可拖动、右键或 Esc 关闭。"""


    def __init__(self, master, image: Image.Image):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        img = image.copy()
        limit_w, limit_h = sw * 0.55, sh * 0.75
        scale = min(limit_w / img.width, limit_h / img.height, 1.0)
        if scale < 1:
            img = img.resize((max(1, int(img.width * scale)),
                              max(1, int(img.height * scale))), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(img)
        lbl = tk.Label(self, image=self._photo, bd=0, bg=C["window"],
                       cursor="fleur")
        lbl.pack(padx=1, pady=1)
        self._lbl = lbl

        self.geometry(f"+{max(0, (sw - img.width) // 2)}+{max(0, (sh - img.height) // 2 - 40)}")
        self.after(30, lambda: apply_popup_chrome(self))

        self._off = None
        lbl.bind("<ButtonPress-1>", self._press)
        lbl.bind("<B1-Motion>", self._move)
        lbl.bind("<Double-Button-1>", lambda e: self.close())
        lbl.bind("<Button-3>", lambda e: self.close())
        self.bind("<Escape>", lambda e: self.close())
        _PINNED.append(self)

    def _press(self, event) -> None:
        self._off = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _move(self, event) -> None:
        if not self._off:
            return
        dx, dy = self._off
        self.geometry(f"+{int(event.x_root - dx)}+{int(event.y_root - dy)}")

    def close(self) -> None:
        try:
            self.destroy()
        except tk.TclError:
            pass
        if self in _PINNED:
            _PINNED.remove(self)


def show_preview(master, image, on_close=None) -> None:
    """点缩略图放大看原图：点击任意处 / Esc 关闭。"""
    top = tk.Toplevel(master)
    top.overrideredirect(True)
    top.attributes("-topmost", True)
    sw, sh = master.winfo_screenwidth(), master.winfo_screenheight()
    img = image.copy()
    scale = min((sw * 0.82) / max(1, img.width), (sh * 0.82) / max(1, img.height), 1.0)
    if scale < 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))),
                         Image.LANCZOS)
    photo = ImageTk.PhotoImage(img)
    lbl = tk.Label(top, image=photo, bd=0, bg="#000000", highlightthickness=S(1),
                   highlightbackground=C["border"])
    lbl.image = photo
    lbl.pack()
    top.geometry(f"+{max(0, (sw - img.width) // 2)}+{max(0, (sh - img.height) // 2)}")

    def close(_e=None):
        try:
            top.destroy()
        except tk.TclError:
            pass
        if on_close is not None:
            try:
                on_close()
            except tk.TclError:
                pass
        return "break"

    top.bind("<Button-1>", close)
    top.bind("<Escape>", close)
    lbl.bind("<Button-1>", close)
    top.lift()
    try:
        top.focus_force()
    except tk.TclError:
        pass


class AskBar(tk.Toplevel):
    """框选后的小聚光灯：选个问法提问，或直接就地翻译。"""

    LANGS = ["自动", "中文", "English", "日本語", "한국어", "Français",
             "Deutsch", "Español", "Русский"]

    def __init__(self, master, image, bbox, on_submit, on_cancel, presets,
                 default_question="请分析这张截图。", client=None, on_explain=None,
                 target="自动", on_target=None, on_recapture=None,
                 persona="正经", on_persona=None, on_event=None,
                 persona_names=None, cfg=None, anchor_center=False):
        super().__init__(master)
        self.cfg = cfg if cfg is not None else {}
        self._anchor_center = anchor_center
        self.on_submit = on_submit
        self.on_cancel = on_cancel
        self.default_question = default_question
        self.client = client
        self.on_explain = on_explain
        self.on_target = on_target
        self.on_recapture = on_recapture
        self.persona = persona or "正经"
        self.on_persona = on_persona
        self.on_event = on_event
        self.persona_names = list(persona_names or ["正经"])
        self.image = image
        self.bbox = bbox
        self._closed = False
        self._busy = False
        self._trans = None
        self._ocr_text = ""
        self._ocr_formulas = []
        self._target = target if target in self.LANGS else "自动"
        self._menu = None
        try:
            self._idle_sec = float(self.cfg.get("askbar_idle_sec", 25) or 0)
        except Exception:
            self._idle_sec = 25.0
        self._last_touch = time.time()

        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        self.card = tk.Frame(self, bg=C["window"])
        self.card.pack(fill="both", expand=True)

        body = tk.Frame(self.card, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(16), pady=S(14))
        self.body = body

        thumb = tk.Canvas(body, width=S(58), height=S(58), bg=C["window"],
                          highlightthickness=0)
        thumb.pack(side="left", padx=(0, S(14)))
        self._drag_off = None
        self._moved = False
        self._thumb_canvas = thumb
        self._thumb_photo = self._make_thumb(image)
        thumb.create_image(S(29), S(29), image=self._thumb_photo)
        thumb.bind("<ButtonPress-1>", lambda e: setattr(self, "_dragging", False))
        thumb.bind("<ButtonRelease-1>", self._thumb_click)

        right = tk.Frame(body, bg=C["window"])
        right.pack(side="left", fill="both", expand=True)

        # 整块空白区域都能拖动（有自己光标的控件除外：输入框 xterm、按钮 hand2）
        for area in (self.card, body, right, thumb):
            self._bind_drag(area)

        chips = tk.Frame(right, bg=C["window"])
        chips.pack(fill="x")
        self._chips = []
        for text in presets[:4]:
            btn = PillButton(chips, text, lambda t=text: self._submit(t),
                             bg=C["panel2"], hover="#e8ebef", fg=C["dim"],
                             font=(FONT_UI, F(11)), padx=S(11), height=S(28),
                             radius=S(13))
            btn.pack(side="left", padx=(0, S(8)))
            self._chips.append(btn)

        self.btn_persona = PillButton(chips, f"{self.persona} ▾",
                                      self._pick_persona,
                                      bg=C["window"], hover=C["panel2"],
                                      fg=C["dim"], font=(FONT_UI, F(11)),
                                      padx=S(12), height=S(28), radius=S(14),
                                      outline=C["border"])
        self.btn_persona.pack(side="left", padx=(0, S(8)))
        ToolTip(self.btn_persona, "切换回答人格")
        self._chips.append(self.btn_persona)

        self.btn_translate = PillButton(chips, "翻译", self._do_translate,
                                        bg=C["window"], hover=C["panel2"],
                                        fg=C["dim"], font=(FONT_UI, F(11)),
                                        padx=S(12), height=S(28), radius=S(14),
                                        outline=C["border"])
        self.btn_translate.pack(side="left", padx=(0, S(8)))
        ToolTip(self.btn_translate, "就地翻译（不打开分析窗口）")

        self.btn_ocr = PillButton(chips, "提取文字", self._do_ocr,
                                  bg=C["window"], hover=C["panel2"],
                                  fg=C["dim"], font=(FONT_UI, F(11)),
                                  padx=S(12), height=S(28), radius=S(14),
                                  outline=C["border"])
        self.btn_ocr.pack(side="left", padx=(0, S(8)))
        self._chips.append(self.btn_ocr)
        ToolTip(self.btn_ocr, "只识别文字，不分析（Ctrl+O）")
        self._chips.append(self.btn_translate)


        self.btn_close = PillButton(chips, "", self._cancel, bg=C["window"],
                                    hover=C["panel2"], fg=C["dim"], padx=0,
                                    height=S(30), radius=S(15), min_width=S(30),
                                    image=window_glyph("close", S(13)))
        self.btn_close.pack(side="right", padx=(S(6), 0))
        ToolTip(self.btn_close, "关闭（Esc）")
        self.btn_recapture = PillButton(chips, "", self._recapture,
                                        bg=C["window"], hover=C["panel2"], fg=C["dim"],
                                        padx=0, height=S(30), radius=S(13),
                                        min_width=S(30), image=refresh_icon(S(15)))
        self.btn_recapture.pack(side="right", padx=(S(4), S(8)))
        ToolTip(self.btn_recapture, "重新框选")

        self.btn_annotate = PillButton(chips, "", self._annotate, bg=C["window"],
                                       hover=C["panel2"], fg=C["dim"], padx=0,
                                       height=S(30), radius=S(15), min_width=S(30),
                                       image=window_glyph("pencil", S(14)))
        self.btn_longshot = PillButton(chips, "", self._longshot_menu,
                                       bg=C["window"], hover=C["hover"],
                                       fg=C["dim"], padx=0, height=S(30),
                                       radius=S(15), min_width=S(30),
                                       image=window_glyph("longshot", S(16)))
        self.btn_longshot.pack(side="right", padx=(S(2), S(2)))
        ToolTip(self.btn_longshot, "滚动长截图（Ctrl+Shift+L）")

        self.btn_annotate.pack(side="right", padx=(S(2), S(4)))
        ToolTip(self.btn_annotate, "标注 / 打码（Ctrl+E）")
        self._chips.append(self.btn_recapture)

        self.field = RoundedField(right, height=S(42), radius=S(13))
        self.field.pack(fill="x", pady=(S(10), 0))
        self.entry = self.field.entry
        self.entry.bind("<Return>", self._on_return)
        self.field.set_hint("输入你的问题，回车直接分析…")
        self.pickers = right

        self.bind("<Return>", self._on_return)
        self.bind("<Control-o>", lambda e: self._ocr_to_clipboard())
        self.bind("<Control-p>", lambda e: PinWindow(self, self.image))
        self.bind("<Control-e>", lambda e: self._annotate())
        self.bind("<Control-Shift-L>", lambda e: self._scroll_capture())
        self.bind("<Button-1>", self._on_any_click, add="+")
        self._bind_cancel(self)

        self._apply_persona_style()
        self._fit(focus=True)
        self.bind("<Key>", lambda e: self._touch(), add="+")
        self.entry.bind("<Key>", lambda e: self._touch(), add="+")
        self.bind("<Button-1>", lambda e: self._touch(), add="+")
        self.after(1200, self._idle_tick)

    # ---------------- 尺寸与定位 ----------------
    def _thumb_click(self, _e=None) -> None:
        if getattr(self, "_dragging", False):
            return
        show_preview(self, self.image, on_close=self._focus)

    def _bind_drag(self, widget) -> None:
        widget.bind("<ButtonPress-1>", self._drag_start)
        widget.bind("<B1-Motion>", self._drag_move)

    def _drag_start(self, event) -> None:
        self._drag_off = (event.x_root - self.winfo_x(),
                          event.y_root - self.winfo_y())
        self._dragging = False

    def _drag_move(self, event) -> None:
        if not self._drag_off:
            return
        dx, dy = self._drag_off
        if not self._moved:
            if abs(event.x_root - self._drag_off[0] - self.winfo_x()) < 6 and \
                    abs(event.y_root - self._drag_off[1] - self.winfo_y()) < 6:
                return
        self._moved = True
        self._dragging = True
        self._bar_target = (int(event.x_root - dx), int(event.y_root - dy))
        if getattr(self, "_bar_job", None) is None:
            self._bar_job = self.after(0, self._apply_bar_pos)

    def _apply_bar_pos(self) -> None:
        self._bar_job = None
        t = getattr(self, "_bar_target", None)
        if not t:
            return
        try:
            self.geometry(f"+{t[0]}+{t[1]}")
        except tk.TclError:
            return
        # 记住提问条位置：剪贴板触发时按上次位置出现
        try:
            cfg = self.cfg
            if cfg is not None:
                d = dict(cfg.get("win_pos") or {})
                d["askbar"] = [int(t[0]), int(t[1])]
                cfg["win_pos"] = d
                save_config(cfg)
        except Exception:
            pass

    def _fit(self, focus: bool = False) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = min(max(S(600), self.winfo_reqwidth()), sw - S(40))
        h = self.winfo_reqheight()
        if self._moved:
            wx0, wy0, ww0, wh0 = work_area()
            x = min(max(wx0 + S(8), self.winfo_x()),
                    max(wx0 + S(8), wx0 + ww0 - w - S(8)))
            y = min(max(wy0 + S(8), self.winfo_y()),
                    max(wy0 + S(8), wy0 + wh0 - h - S(8)))
        else:
            x, y = self._position(w, h, self.bbox)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.after(40, self._add_drop_shadow)
        if focus:
            self.after(60, self._focus)

    def _make_thumb(self, image) -> "ImageTk.PhotoImage":
        side = S(58)
        th = image.copy()
        th.thumbnail((side * 2, side * 2), Image.LANCZOS)
        th = th.resize((side, side), Image.LANCZOS).convert("RGB")
        mask = Image.new("L", (side * 4, side * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * 4 - 1, side * 4 - 1),
                                               S(12) * 4, fill=255)
        mask = mask.resize((side, side), Image.LANCZOS)
        base = Image.new("RGB", (side, side), C["window"])
        base.paste(th, (0, 0), mask)
        try:
            ImageDraw.Draw(base).rounded_rectangle(
                (1, 1, side - 2, side - 2), radius=max(2, S(12) - 1),
                outline=C["border"], width=max(1, S(1)))
        except Exception:
            pass
        return ImageTk.PhotoImage(base)

    def _position(self, w, h, bbox):
        wx, wy, ww, wh = work_area()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if bbox:
            x1, y1, x2, y2 = bbox
        else:
            x1 = y1 = x2 = y2 = sw // 2
        if self._anchor_center:
            cx = (x1 + x2) // 2
            x = cx - w // 2
        else:
            x = x1
        x = max(wx + S(12), min(x, wx + ww - w - S(12)))
        y = y2 + S(12)
        if y + h > wy + wh - S(12):
            y = y1 - h - S(12)
        y = max(wy + S(8), min(y, wy + wh - h - S(8)))
        return int(x), int(y)

    def _apply_round_region(self) -> None:
        size = (self.winfo_width(), self.winfo_height())
        if size == getattr(self, "_region_size", None):
            return
        self._region_size = size
        try:
            set_rounded_region(self, S(12))
        except Exception:
            pass

    def _add_drop_shadow(self) -> None:
        """圆角交给 DWM 处理，这样系统会连投影一起画出来。"""
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            enable_custom_shadow(self, radius=S(12), spread=S(14), alpha=110)
            dark = ctypes.c_int(1 if theme.DARK else 0)
            DWM.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
            enable_custom_shadow(self, radius=S(12), spread=S(14), alpha=110)
            self._apply_round_region()
        except Exception:
            log("设置投影失败：\n" + traceback.format_exc())

    def _focus(self) -> None:
        if not alive(self):
            return
        try:
            force_foreground(self)
            self.entry.focus_set()
        except tk.TclError:
            pass

    def _bind_cancel(self, widget) -> None:
        for seq in ("<Escape>", "<Button-3>"):
            widget.bind(seq, self._on_cancel_event)
        for child in widget.winfo_children():
            self._bind_cancel(child)

    def _on_cancel_event(self, _e=None):
        if self._menu is not None:
            self._close_menu()
            return "break"
        self._cancel()
        return "break"

    def _close_menu(self) -> None:
        if self._menu is not None:
            try:
                self._menu.destroy()
            except tk.TclError:
                pass
            self._menu = None

    def _on_return(self, _e):
        self._submit(self.entry.get().strip() or self.default_question)
        return "break"

    def _submit(self, question: str) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass
        self.on_submit(question)

    # ---------------- 就地 OCR ----------------
    def _ocr_to_clipboard(self) -> None:
        if self._busy or self._closed or self.client is None:
            return
        self._busy = True
        self.field.set_hint("正在识别文字…", show=True)
        self.field.hint.configure(fg=C["dimmer"])

        def work():
            try:
                text = self.client.ocr_image(self.image)
                self.after(0, lambda: self._ocr_done(text))
            except Exception as exc:  # noqa: BLE001
                log(traceback.format_exc())
                msg = f"识别失败：{exc}"
                self.after(0, lambda: self._ocr_fail(msg))

        threading.Thread(target=work, daemon=True).start()

    def _ocr_done(self, text: str) -> None:
        self._busy = False
        if not alive(self):
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.field.set_hint(f"已复制 {len(text)} 字到剪贴板，回车继续，Esc 关闭", show=True)

    def _ocr_fail(self, msg: str) -> None:
        self._busy = False
        if not alive(self):
            return
        self.field.set_hint(msg, show=True)
        self.field.hint.configure(fg=C["err"])

    def _do_ocr(self) -> None:
        if self._busy or self._closed or self.client is None:
            return
        self._busy = True
        for btn in (self.btn_translate, self.btn_ocr):
            btn.configure(cursor="")
        self._status_row("正在识别文字…")

        result: dict = {}

        def work():
            try:
                result["data"] = self.client.ocr_image(self.image)
            except Exception as exc:  # noqa: BLE001
                log(traceback.format_exc())
                result["err"] = str(exc)

        threading.Thread(target=work, daemon=True).start()
        self._poll_ocr(result)

    def _poll_ocr(self, result: dict) -> None:
        if not alive(self):
            return
        if "data" in result:
            self._show_ocr(result["data"])
            return
        if "err" in result:
            self._status_row("识别失败：" + result["err"], error=True)
            return
        self.after(80, lambda: self._poll_ocr(result))

    def _show_ocr(self, data) -> None:
        if not alive(self):
            return
        self._busy = False
        if isinstance(data, dict):
            self._ocr_text = str(data.get("text") or "")
            self._ocr_formulas = list(data.get("formulas") or [])
        else:
            self._ocr_text = str(data or "")
            self._ocr_formulas = []
        self.pickers.pack_forget()

        panel = tk.Frame(self.body, bg=C["window"])
        panel.pack(side="left", fill="both", expand=True)
        self._bind_drag(panel)

        head = tk.Frame(panel, bg=C["window"])
        head.pack(fill="x")
        tk.Label(head, text="识别结果", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(12), "bold")).pack(side="left")
        tk.Label(head, text=f"　{len(self._ocr_text)} 字", bg=C["window"],
                 fg=C["dimmer"], font=(FONT_UI, F(11))).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self._cancel())
        copy_head = PillButton(head, "", self._copy_ocr, bg=C["window"],
                               hover=C["hover"], fg=C["dim"], padx=0,
                               height=S(24), radius=S(12), min_width=S(28),
                               image=copy_icon(S(13)))
        copy_head.pack(side="right", padx=(0, S(6)))
        ToolTip(copy_head, "复制识别结果")

        tk.Frame(panel, bg=C["hairline"], height=1).pack(fill="x", pady=(S(6), S(8)))
        box = tk.Text(panel, height=5, bg=C["window"], fg=C["text"], bd=0,
                      highlightthickness=0, wrap="char", font=(FONT_UI, F(13)),
                      padx=0, pady=0, cursor="arrow")
        box.insert("1.0", self._ocr_text or "（没有识别到文字）")
        box.configure(state="disabled")
        box.pack(fill="both", expand=True)

        actions = tk.Frame(panel, bg=C["window"])
        actions.pack(fill="x", pady=(S(12), 0))
        PillButton(actions, "复制文字", self._copy_ocr, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left",
                                                                padx=(0, S(8)))
        PillButton(actions, "继续解释", self._explain, bg=C["panel2"],
                   hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left")
        if self._ocr_formulas:
            PillButton(actions, f"复制 LaTeX（{len(self._ocr_formulas)}）",
                       self._copy_latex, bg=C["panel2"], hover="#e8ebef",
                       fg=C["dim"], font=(FONT_UI, F(11)), padx=S(12),
                       height=S(28), radius=S(13)).pack(side="left",
                                                         padx=(S(8), 0))
        self.after(10, self._fit)

    def _copy_latex(self) -> None:
        if not getattr(self, "_ocr_formulas", None):
            return
        try:
            self.clipboard_clear()
            self.clipboard_append("\n\n".join(self._ocr_formulas))
            self.field.set_hint(f"已复制 {len(self._ocr_formulas)} 条公式 LaTeX",
                                show=True)
            self.field.hint.configure(fg=C["dimmer"])
        except tk.TclError:
            pass

    def _copy_ocr(self) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(self._ocr_text or "")
            self.field.set_hint(f"已复制 {len(self._ocr_text or '')} 字到剪贴板",
                                show=True)
            self.field.hint.configure(fg=C["dimmer"])
        except tk.TclError:
            pass

    # ---------------- 就地翻译 ----------------
    def _do_translate(self) -> None:
        if self._busy or self._closed:
            return
        if self.client is None:
            return
        self._busy = True
        for btn in self._chips:
            btn.configure(cursor="")
        self.btn_translate.configure(cursor="")
        self._status_row("正在识别并翻译…")

        def work():
            try:
                data = self.client.translate_image(self.image, self._target)
                self.after(0, lambda: self._show_translation(data))
            except ApiError as exc:
                msg = str(exc)
                self.after(0, lambda: self._status_row("翻译失败：" + msg, error=True))
            except Exception as exc:  # noqa: BLE001
                log(traceback.format_exc())
                msg = f"翻译失败：{exc}"
                self.after(0, lambda: self._status_row(msg, error=True))

        threading.Thread(target=work, daemon=True).start()

    def _status_row(self, text: str, error: bool = False) -> None:
        if not alive(self):
            return
        self._busy = False
        self.field.set_hint(text, show=True)
        self.entry.delete(0, "end")
        if error:
            self.field.hint.configure(fg=C["err"])
        else:
            self.field.hint.configure(fg=C["dimmer"])

    def _show_translation(self, data: dict) -> None:
        if not alive(self):
            return
        self._busy = False
        self._trans = data
        if self.on_event:
            self.on_event("translates")
        self.pickers.pack_forget()

        panel = tk.Frame(self.body, bg=C["window"])
        panel.pack(side="left", fill="both", expand=True)
        self._bind_drag(panel)

        head = tk.Frame(panel, bg=C["window"])
        head.pack(fill="x")
        tk.Label(head, text="译文", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(12), "bold")).pack(side="left")
        lang = data.get("lang") or "原文"
        self._lang_info = tk.Label(head, text=f"　{lang}", bg=C["window"], fg=C["dimmer"],
                                   font=(FONT_UI, F(11)))
        self._lang_info.pack(side="left")

        self.btn_lang = PillButton(head, f"译成 {self._target} ▾", self._toggle_lang_menu,
                                   bg=C["accent_soft"], hover="#dfe6ff", fg=C["accent"],
                                   font=(FONT_UI, F(11)), padx=S(10), height=S(26),
                                   radius=S(13))
        self.btn_lang.pack(side="left", padx=(S(10), 0))
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self._cancel())

        original = data.get("original") or ""
        if original:
            shown = original if len(original) <= 220 else original[:220] + "…"
            tk.Label(panel, text=shown, bg=C["window"], fg=C["dim"],
                     font=(FONT_UI, F(12)), justify="left", anchor="w",
                     wraplength=S(520)).pack(fill="x", pady=(S(6), S(8)))
        tk.Frame(panel, bg=C["hairline"], height=1).pack(fill="x", pady=(0, S(8)))

        self._trans_lbl = tk.Label(panel, text=data.get("translation", ""), bg=C["window"],
                                   fg=C["text"], font=(FONT_UI, F(15)), justify="left",
                                   anchor="w", wraplength=S(520))
        self._trans_lbl.pack(fill="x")

        actions = tk.Frame(panel, bg=C["window"])
        actions.pack(fill="x", pady=(S(12), 0))
        PillButton(actions, "复制译文", self._copy_translation, bg=C["panel2"],
                   hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(11), height=S(28), radius=S(13)).pack(side="left", padx=(0, S(8)))
        if original:
            PillButton(actions, "复制原文", self._copy_original, bg=C["panel2"],
                       hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                       padx=S(11), height=S(28), radius=S(13)).pack(side="left", padx=(0, S(8)))
        PillButton(actions, "继续解释", self._explain, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left")

        self._bind_cancel(self)
        self._fit()

    def _on_any_click(self, event=None):
        if self._menu is not None and getattr(event, "widget", None) is not self.btn_lang:
            self._close_menu()
        # 无边框窗口有时点一下不激活，导致输入框的光标不出现
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            if USER32.GetForegroundWindow() != hwnd:
                force_foreground(self)
        except tk.TclError:
            pass
        return None

    def _apply_persona_style(self) -> None:
        try:
            if self.persona == "正经":
                self.btn_persona.set_style(bg=C["window"], hover=C["panel2"],
                                           fg=C["dim"], outline=C["border"])
            else:
                self.btn_persona.set_style(bg=C["accent_soft"], hover="#dfe6ff",
                                           fg=C["accent"], outline=None)
        except tk.TclError:
            pass

    def _pick_persona(self) -> None:
        popup_menu(self.btn_persona, self.persona_names, self.persona,
                   self._set_persona)

    def _set_persona(self, name: str) -> None:
        if not name or name == self.persona:
            return
        self.persona = name
        try:
            self.btn_persona.itemconfigure(self.btn_persona._text,
                                           text=f"{name} ▾")
        except tk.TclError:
            pass
        self._apply_persona_style()
        if self.on_persona:
            self.on_persona(name)

    def _toggle_lang_menu(self) -> None:
        if self._menu is not None:
            try:
                self._menu.destroy()
            except tk.TclError:
                pass
            self._menu = None
            return
        menu = tk.Toplevel(self)
        menu.overrideredirect(True)
        menu.attributes("-topmost", True)
        menu.configure(bg=C["border"])
        card = tk.Frame(menu, bg=C["window"])
        card.pack(padx=1, pady=1)
        for name in self.LANGS:
            active = name == self._target
            PillButton(card, name, lambda n=name: self._pick_lang(n),
                       bg=C["accent_soft"] if active else C["window"],
                       hover="#dfe6ff" if active else C["hover"],
                       fg=C["accent"] if active else C["dim"],
                       font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                       radius=S(14), min_width=S(132)).pack(fill="x", padx=S(4), pady=S(2))
        menu.update_idletasks()
        x = self.btn_lang.winfo_rootx()
        y = self.btn_lang.winfo_rooty() + self.btn_lang.winfo_height() + S(4)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = menu.winfo_reqwidth(), menu.winfo_reqheight()
        x = max(S(8), min(x, sw - w - S(8)))
        if y + h > sh - S(8):
            y = self.btn_lang.winfo_rooty() - h - S(4)
        menu.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
        menu.deiconify()
        menu.lift()
        menu.after(20, lambda: apply_popup_chrome(menu))
        self._menu = menu

    def _pick_lang(self, name: str) -> None:
        if self._menu is not None:
            try:
                self._menu.destroy()
            except tk.TclError:
                pass
            self._menu = None
        if name == self._target:
            return
        self._target = name
        try:
            self.btn_lang._text  # noqa: B018
            self.btn_lang.itemconfigure(self.btn_lang._text, text=f"译成 {name} ▾")
        except tk.TclError:
            pass
        if self.on_target:
            self.on_target(name)
        self._retranslate()

    def _retranslate(self) -> None:
        if self.client is None or self._busy:
            return
        self._busy = True
        try:
            self._trans_lbl.configure(text="翻译中…", fg=C["dimmer"])
        except tk.TclError:
            return

        def work():
            try:
                data = self.client.translate_image(self.image, self._target)
                self.after(0, lambda: self._apply_retranslation(data))
            except Exception as exc:  # noqa: BLE001
                log(traceback.format_exc())
                self.after(0, lambda: self._trans_lbl.configure(text=f"翻译失败：{exc}",
                                                               fg=C["err"]))

        threading.Thread(target=work, daemon=True).start()

    def _apply_retranslation(self, data: dict) -> None:
        if not alive(self):
            return
        self._busy = False
        self._trans = data
        try:
            self._lang_info.configure(text=f"　{data.get('lang') or '原文'}")
            self._trans_lbl.configure(text=data.get("translation", ""), fg=C["text"])
        except tk.TclError:
            return
        self._fit()

    def _copy_translation(self) -> None:
        text = (self._trans or {}).get("translation", "")
        self.clipboard_clear()
        self.clipboard_append(text)

    def _copy_original(self) -> None:
        text = (self._trans or {}).get("original", "")
        self.clipboard_clear()
        self.clipboard_append(text)

    def _explain(self) -> None:
        if self._closed or self.on_explain is None:
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass
        self.on_explain("请结合这张截图进一步解释：它的背景、出处、可能的问题或相关知识点。")

    def _annotate(self) -> None:
        if getattr(self, "_annotator", None) is not None:
            try:
                self._annotator.lift()
            except tk.TclError:
                self._annotator = None
            return
        self._annotator = AnnotateWindow(self, self.image, self._apply_annotation)

    def _apply_annotation(self, image) -> None:
        self._annotator = None
        self.image = image
        try:
            self._thumb_photo = self._make_thumb(image)
            cv = getattr(self, "_thumb_canvas", None)
            if cv is not None:
                cv.delete("all")
                cv.create_image(S(29), S(29), image=self._thumb_photo)
            self.field.set_hint("已应用标注，回车发送", show=True)
        except Exception:
            log(traceback.format_exc())

    def _touch(self) -> None:
        self._last_touch = time.time()

    def _pointer_inside(self) -> bool:
        try:
            px, py = self.winfo_pointerxy()
            w = self.winfo_containing(px, py)
            return bool(w) and w.winfo_toplevel() is self
        except tk.TclError:
            return False

    def _idle_tick(self) -> None:
        """闲置一段时间自动消失；鼠标停在上面或正在翻译/识别时不计时。"""
        if not alive(self):
            return
        try:
            if self._idle_sec > 0 and not self._closed:
                busy = (self._busy or getattr(self, "_scrolling", False)
                        or self._trans is not None or bool(self._ocr_text))
                if busy or self._pointer_inside():
                    self._last_touch = time.time()
                elif time.time() - self._last_touch > self._idle_sec:
                    self._cancel()
                    return
        except Exception:
            pass
        try:
            self.after(1000, self._idle_tick)
        except tk.TclError:
            pass

    def _longshot_menu(self) -> None:
        """点长截图按钮：先选截多少屏。"""
        names = ["3 屏", "6 屏", "8 屏", "到底为止"]
        frames = [3, 6, 8, 24]
        cur = int(self.cfg.get("longshot_max", 8) or 8)
        try:
            idx = frames.index(cur)
        except ValueError:
            idx = 2
        popup_menu(self.btn_longshot, names, names[idx], self._pick_longshot)

    def _pick_longshot(self, name: str) -> None:
        mapping = {"3 屏": 3, "6 屏": 6, "8 屏": 8, "到底为止": 24}
        self.cfg["longshot_max"] = mapping.get(name, 8)
        self._scroll_capture()

    def _scroll_capture(self) -> None:
        """把当前选区当作可滚动区域，自动滚动拼接长截图。"""
        if getattr(self, "_scrolling", False):
            return
        self._scrolling = True
        self.field.set_hint("正在滚动截图…", show=True)
        bbox = self.bbox
        try:
            self.withdraw()
        except tk.TclError:
            pass

        result: dict = {}
        frames = int(self.cfg.get("longshot_max", 8) or 8)

        def work():
            try:
                result["shot"] = scroll_capture(bbox, max_frames=frames)
            except Exception:  # noqa: BLE001
                log(traceback.format_exc())
                result["shot"] = None

        threading.Thread(target=work, daemon=True).start()
        self._poll_scroll(result)

    def _poll_scroll(self, result: dict) -> None:
        if not alive(self):
            return
        if "shot" in result:
            self._scroll_done(result["shot"])
            return
        self.after(120, lambda: self._poll_scroll(result))

    def _scroll_done(self, shot) -> None:
        self._scrolling = False
        try:
            self.deiconify()
            self.lift()
        except tk.TclError:
            return
        if shot is None:
            self.field.set_hint("长截图失败，换个区域再试", show=True)
            self.field.hint.configure(fg=C["err"])
            return
        self.image = shot
        try:
            self._thumb_photo = self._make_thumb(shot)
            cv = getattr(self, "_thumb_canvas", None)
            if cv is not None:
                cv.delete("all")
                cv.create_image(S(29), S(29), image=self._thumb_photo)
        except Exception:
            log(traceback.format_exc())
        self.field.set_hint(f"长截图完成：{shot.width}×{shot.height}", show=True)

    def _recapture(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass
        if self.on_recapture:
            self.on_recapture()

    def _cancel(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass
        self.on_cancel()


class SelToolbar(tk.Toplevel):
    """选中文字后浮出的小工具条：引用 / 复制。"""

    def __init__(self, master, on_quote, on_copy):
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])
        self._chromed = False

        card = tk.Frame(self, bg=C["window"])
        card.pack(fill="both", expand=True)
        row = tk.Frame(card, bg=C["window"])
        row.pack(padx=S(6), pady=S(5))

        PillButton(row, "引用", on_quote, bg=C["window"], hover=C["hover"],
                   fg=C["dim"], font=(FONT_UI, F(12)), padx=S(12),
                   height=S(30), radius=S(14)).pack(side="left", padx=(0, S(2)))
        tk.Frame(row, bg=C["hairline"], width=1, height=S(16)).pack(
            side="left", padx=S(4), pady=S(7))
        PillButton(row, "复制", on_copy, bg=C["window"], hover=C["hover"],
                   fg=C["dim"], font=(FONT_UI, F(12)), padx=S(12),
                   height=S(30), radius=S(14)).pack(side="left")

    def show_at(self, x: int, y: int) -> None:
        if not self._chromed:
            self._chromed = True
            self.after(20, lambda: apply_popup_chrome(self))
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        px = max(S(8), min(x - w // 2, sw - w - S(8)))
        py = y - h - S(10)
        if py < S(8):
            py = y + S(16)
        self.geometry(f"{w}x{h}+{int(px)}+{int(py)}")
        self.deiconify()
        self.lift()

    def hide(self) -> None:
        try:
            self.withdraw()
        except tk.TclError:
            pass


_BADGE_CACHE = {}


def close_badge(size: int, hot: bool = False) -> "ImageTk.PhotoImage":
    key = ("badge", size, hot)
    hit = _BADGE_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ring = (232, 234, 238, 255)
    d.ellipse((0, 0, S - 1, S - 1), fill=(255, 255, 255, 255), outline=ring,
              width=max(1, S // 16))
    pad = S * 0.30
    width = max(2, int(S * 0.085))
    col = (226, 74, 74, 255) if hot else (128, 133, 140, 255)
    d.line((pad, pad, S - pad, S - pad), fill=col, width=width)
    d.line((pad, S - pad, S - pad, pad), fill=col, width=width)
    img = img.resize((size, size), Image.LANCZOS)
    photo = ImageTk.PhotoImage(img)
    _BADGE_CACHE[key] = photo
    return photo


class QuoteBar(tk.Canvas):
    """输入框上方的引用条：左侧竖线 + 一行引文 + 关闭。"""

    def __init__(self, master, on_clear):
        super().__init__(master, height=S(32), bg=C["window"], highlightthickness=0, bd=0)
        self.text = ""
        self.on_clear = on_clear
        self._photo = None
        self._font = tkfont.Font(family=FONT_UI, size=F(12))
        self.bind("<Configure>", lambda e: self._draw())

    def set_text(self, text: str) -> None:
        self.text = text
        self._draw()

    def _fit(self, limit: int) -> str:
        if self._font.measure(self.text) <= limit:
            return self.text
        cut = self.text
        while cut and self._font.measure(cut + "…") > limit:
            cut = cut[:-1]
        return cut + "…"

    def _draw(self) -> None:
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        if w <= 2:
            return
        self.delete("all")
        self._photo = rounded_photo(w, h, S(13), C["subtle"], C["border"])
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self.create_rectangle(S(10), S(8), S(13), h - S(8), fill=C["accent"], outline="")
        self.create_text(S(22), h // 2, anchor="w", fill=C["dim"], font=self._font,
                         text=self._fit(max(S(40), w - S(56))))
        self.create_text(w - S(16), h // 2, text="✕", anchor="center",
                         fill=C["dimmer"], font=(FONT_UI, F(12)), tags="qclose")
        self.tag_bind("qclose", "<Button-1>", lambda e: self.on_clear())


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_NAME = "SnapAsk"


def _startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    py = sys.executable
    pyw = py.replace("python.exe", "pythonw.exe")
    if Path(pyw).exists():
        py = pyw
    return f'"{py}" "{BASE_DIR / "ask_screen.py"}"'


def startup_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, STARTUP_NAME)
        return True
    except Exception:
        return False


def set_startup(on: bool) -> bool:
    """写入/删除 HKCU Run 项，返回是否成功。"""
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, STARTUP_NAME, 0, winreg.REG_SZ,
                                  _startup_command())
            else:
                try:
                    winreg.DeleteValue(k, STARTUP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        log("设置开机自启失败：\n" + traceback.format_exc())
        return False




_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif",
               ".tiff")

_CLIP_IGNORE_OWNERS = ("snippingtool", "screensketch", "snipsketch",
                       "screenclip", "截图工具")


def clipboard_owner_exe() -> str:
    """当前剪贴板内容所属进程的 exe 名（小写，取不到返回空串）。"""
    try:
        import ctypes.wintypes as _wt
        hwnd = USER32.GetClipboardOwner()
        if not hwnd:
            return ""
        pid = _wt.DWORD()
        USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        k32 = KERNEL32
        k32.OpenProcess.restype = _wt.HANDLE
        k32.OpenProcess.argtypes = [_wt.DWORD, _wt.BOOL, _wt.DWORD]
        h = k32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(512)
        size = _wt.DWORD(512)
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        k32.CloseHandle(h)
        return Path(buf.value).name.lower() if ok else ""
    except Exception:
        return ""


def _thumb_b64(image) -> str:
    """把截图缩成小 JPEG 存进历史，控制文件体积。"""
    try:
        import base64
        import io
        im = image.copy()
        im.thumbnail((160, 160), Image.LANCZOS)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=62)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def _thumb_from_b64(data: str):
    try:
        import base64
        import io
        raw = base64.b64decode(data)
        return Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        return None


HISTORY_MAX = 500        # 历史最多保留 500 条，超出自动裁剪


_HISTORY_CHECK_EVERY = 25      # 每追加 25 条才检查一次
_history_writes = 0


def _trim_history(force: bool = False) -> None:
    """历史超过上限时保留最近的一部分，避免文件无限增长。

    默认每 25 次追加才检查，避免每次写都读整个文件。
    """
    global _history_writes
    try:
        if not HISTORY_PATH.exists():
            return
        _history_writes += 1
        if not force and _history_writes < _HISTORY_CHECK_EVERY:
            return
        _history_writes = 0
        lines = HISTORY_PATH.read_text(encoding="utf-8").splitlines()
        if len(lines) <= HISTORY_MAX:
            return
        keep = lines[-HISTORY_MAX:]
        HISTORY_PATH.write_text("\n".join(keep) + "\n", encoding="utf-8")
        log(f"历史超过 {HISTORY_MAX} 条，已裁剪到 {len(keep)} 条")
    except Exception:
        pass


def history_append(record: dict) -> None:
    try:
        import json as _json
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(_json.dumps(record, ensure_ascii=False) + "\n")
        _trim_history()
    except Exception:
        log("写历史失败：\n" + traceback.format_exc())


def history_load(limit: int = 400) -> list:
    out = []
    try:
        import json as _json
        if HISTORY_PATH.exists():
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(_json.loads(line))
                    except Exception:
                        continue
    except Exception:
        log("读历史失败：\n" + traceback.format_exc())
    return out[-limit:][::-1]



class Stats:
    """本地统计与成就，只写 stats.json，不联网。"""

    def __init__(self):
        self.data = {"captures": 0, "translates": 0, "exports": 0, "pins": 0,
                     "days": [], "streak": 0, "unlocked": []}
        try:
            if STATS_PATH.exists():
                self.data.update(json.loads(STATS_PATH.read_text(encoding="utf-8")))
        except Exception:
            log(traceback.format_exc())
        self._touch_day()

    def _touch_day(self) -> None:
        today = time.strftime("%Y-%m-%d")
        days = self.data.setdefault("days", [])
        if today not in days:
            days.append(today)
            days.sort()
        self.data["streak"] = self._current_streak(days)
        self.data["best_streak"] = max(self._current_streak(days),
                                       self._best_streak(days))
        self.save()

    @staticmethod
    def _day_set(days) -> set:
        out = set()
        for d in days:
            try:
                out.add(time.strftime("%Y-%m-%d", time.strptime(str(d), "%Y-%m-%d")))
            except Exception:
                continue
        return out

    @staticmethod
    def _current_streak(days) -> int:
        """从今天往回数，连续有使用记录的天数（今天没有记录则为 0）。"""
        have = Stats._day_set(days)
        if not have:
            return 0
        cur = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        streak = 0
        while time.strftime("%Y-%m-%d", time.localtime(cur)) in have:
            streak += 1
            cur -= 86400
        return streak

    @staticmethod
    def _best_streak(days) -> int:
        """历史最长连续天数。"""
        have = sorted(Stats._day_set(days))
        best = run = 0
        prev = None
        for d in have:
            try:
                cur = time.mktime(time.strptime(d, "%Y-%m-%d"))
            except Exception:
                continue
            if prev is not None and abs(cur - prev) <= 86400 * 1.5:
                run += 1
            else:
                run = 1
            best = max(best, run)
            prev = cur
        return best

    def bump(self, key: str) -> list:
        self.data[key] = int(self.data.get(key, 0)) + 1
        self.save()
        return self.check()

    def save(self) -> None:
        try:
            STATS_PATH.write_text(json.dumps(self.data, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        except Exception:
            log(traceback.format_exc())

    def check(self) -> list:
        unlocked = set(self.data.get("unlocked") or [])
        newly = []
        for key, title, desc, cond, *_ in ACHIEVEMENTS:
            if key in unlocked:
                continue
            try:
                if cond(self.data):
                    unlocked.add(key)
                    newly.append(f"🏆 {title} · {desc}")
            except Exception:
                continue
        if newly:
            self.data["unlocked"] = sorted(unlocked)
            self.save()
        return newly


def monitor_work_area(x: int, y: int) -> tuple:
    """返回指定屏幕坐标所在显示器的工作区 (x, y, w, h)。"""
    try:
        pt = wintypes.POINT(int(x), int(y))
        hmon = USER32.MonitorFromPoint(pt, 2)      # MONITOR_DEFAULTTONEAREST
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if USER32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcWork
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    return work_area()


def work_area() -> tuple:
    """任务栏之外的可视区域。"""
    r = ctypes.wintypes.RECT()
    try:
        if USER32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    return 0, 0, 1280, 720


class ResultWindow(tk.Toplevel):
    """截图分析窗口：原生标题栏（最小化/最大化/缩放）+ Harness 视觉。"""

    D_W, D_H = 940, 700

    def __init__(self, master, app, image: Image.Image, cfg: dict, client: DeepSeekClient,
                 bbox=None, question: str | None = None, auto_start: bool = True):
        super().__init__(master)
        self.app = app
        self.cfg = cfg
        self.client = client
        self.image = image
        self.images = [image]
        self.pending: list[Image.Image] = []
        self._thumb_cache: dict[int, "ImageTk.PhotoImage"] = {}
        self.bbox = bbox
        self.question = (question or app.initial_prompt).strip()
        self.messages: list[dict] = []
        self.doc = ""
        self.cancel = threading.Event()
        self.busy = False
        self._pending: list[str] = []
        self._lock = threading.Lock()
        self._started = 0.0
        self._usage = {}
        self._dots = 0
        self._tick = None
        self._geo_job = None
        self._live_job = None
        self._drag_job = None
        self._drag_target = None
        self._resize_target = None
        self._drag_active = False
        self._sound_t = 0.0
        self._follow = True

        self.withdraw()
        self.title("截问 SnapAsk")
        self.configure(bg=C["window"])
        self._borderless = bool(cfg.get("custom_chrome", True))
        self._maxed = False
        self._restore_geom = ""
        self._win_off = None
        self._res = None
        self._minimizing = False
        if self._borderless:
            self.overrideredirect(True)
        self.minsize(S(640), S(440))
        self.resizable(True, True)
        try:
            self._icon = ImageTk.PhotoImage(make_app_icon(64))
            self.iconphoto(True, self._icon)
        except tk.TclError:
            pass

        self._build()
        if self._borderless:
            self.after(40, self._apply_borderless_chrome)
            self.bind("<Map>", self._on_map, add="+")
        self._place(bbox)
        self.deiconify()
        self.lift()
        self.focus_force()
        if not getattr(self, "_borderless", False):
            self.after(60, lambda: set_native_chrome(self))

        self.bind("<Configure>", self._on_configure)
        self.after(60, self._flush_loop)
        if auto_start:
            self._start_turn(self.question, [self.image], first=True)

    # ---------------- 布局 ----------------
    def _build(self) -> None:
        if self._borderless:
            holder = tk.Frame(self, bg=C["window"], highlightthickness=1,
                              highlightbackground=C["border"])
            holder.pack(fill="both", expand=True)
            card = tk.Frame(holder, bg=C["window"])
            card.pack(fill="both", expand=True)
        else:
            card = tk.Frame(self, bg=C["window"])
            card.pack(fill="both", expand=True)
        self._card = card
        if self._borderless:
            self._build_titlebar(card)

        # ---- 工具条 ----
        bar = tk.Frame(card, bg=C["window"], height=S(52))
        bar.pack(fill="x")
        bar.pack_propagate(False)

        self.status_dot = tk.Canvas(bar, width=S(14), height=S(14), bg=C["window"],
                                    highlightthickness=0)
        self.status_dot.pack(side="left", padx=(S(26), 0))
        self._dot_item = self.status_dot.create_oval(S(3), S(3), S(11), S(11),
                                                     fill=C["accent"], outline="")

        self.status_lbl = tk.Label(bar, text="正在分析", bg=C["window"], fg=C["dimmer"],
                                   font=(FONT_UI, F(12)), anchor="w",
                                   width=26)          # 固定上限，长错误不会挤掉右侧按钮
        self.status_lbl.pack(side="left", padx=(S(9), 0))

        _stats = getattr(self.app, "stats", None)
        _data = _stats.data if _stats is not None else {}
        _n, _total, _nxt = achievement_progress(_data)
        self._achv_text = f"★ {_n}/{_total}"
        if _nxt:
            self._achv_text += f" · {_nxt[0]} {min(_nxt[1], _nxt[2])}/{_nxt[2]}"
        self.btn_achv = PillButton(
            bar, self._achv_text, self._open_achievements,
            bg=C["window"], hover=C["panel2"], fg=C["accent"],
            font=(FONT_UI, F(11)), padx=S(10), height=S(24), radius=S(12))
        self.btn_achv.pack(side="left", padx=(S(12), 0))
        self._achv_tip = ToolTip(self.btn_achv, "成就")
        self._refresh_achv_chip()

        self.btn_settings = PillButton(bar, "", self._open_settings, bg=C["window"],
                                       hover=C["hover"], fg=C["dim"], padx=0,
                                       height=S(32), radius=S(16), min_width=S(32),
                                       image=window_glyph("gear", S(17)))
        self.btn_settings.pack(side="right", padx=(0, S(16)))
        ToolTip(self.btn_settings, "设置")

        self.btn_copy = PillButton(bar, "", self.copy_all, bg=C["window"],
                                   hover=C["hover"], fg=C["dim"], padx=0,
                                   height=S(32), radius=S(16), min_width=S(32),
                                   image=copy_icon(S(17)))
        self.btn_copy.pack(side="right", padx=(0, S(6)))
        ToolTip(self.btn_copy, "复制全文")

        self.btn_speak = PillButton(bar, "", self._toggle_speak, bg=C["window"],
                                    hover=C["hover"], fg=C["dim"], padx=0,
                                    height=S(32), radius=S(16), min_width=S(32),
                                    image=window_glyph("speaker", S(16)))
        self.btn_speak.pack(side="right", padx=(0, S(4)))
        ToolTip(self.btn_speak, "朗读回答（Ctrl+R）")

        self._key_btn = PillButton(bar, "填写 Key", self._edit_key_inline,
                                   bg=C["accent_soft"], hover="#dfe6ff",
                                   fg=C["accent"], font=(FONT_UI, F(11)),
                                   padx=S(12), height=S(26), radius=S(13))
        self._retry_btn = PillButton(bar, "重试", self._retry, bg=C["accent_soft"],
                                     hover="#dfe6ff", fg=C["accent"],
                                     font=(FONT_UI, F(11)), padx=S(12),
                                     height=S(26), radius=S(13))

        self.btn_history = PillButton(bar, "", self._open_history,
                                       bg=C["window"], hover=C["hover"],
                                       fg=C["dim"], padx=0, height=S(32),
                                       radius=S(16), min_width=S(32),
                                       image=window_glyph("history", S(16)))
        self.btn_history.pack(side="right", padx=(0, S(4)))
        ToolTip(self.btn_history, "对话历史（Ctrl+H）")

        self.model_lbl = tk.Label(bar, text=self.client.model, bg=C["window"],
                                  fg=C["dimmer"], font=(FONT_UI, F(11)))
        self.model_lbl.pack(side="right", padx=(S(4), S(12)))
        ToolTip(self.model_lbl, "当前模型（在设置里切换）")
        self._status_tip = ToolTip(self.status_lbl, "正在分析…")
        self._models = [m for m in (self.cfg.get("models") or []) if m] or \
            [self.client.model]
        self._menu = None

        tk.Frame(card, bg=C["hairline"], height=1).pack(fill="x")

        # ---- 底部（先占位） ----
        tk.Frame(card, bg=C["hairline"], height=1).pack(side="bottom", fill="x")
        foot = tk.Frame(card, bg=C["window"])
        foot.pack(side="bottom", fill="x")

        self.quote_text = ""
        self.quote_bar = QuoteBar(foot, self._clear_quote)

        self.btn_add = PillButton(foot, "", self._attach_capture, bg=C["window"],
                                  hover=C["hover"], fg=C["dim"], padx=0,
                                  height=S(32), radius=S(16), min_width=S(32),
                                  image=window_glyph("plus", S(15)))
        self.btn_add.pack(side="left", padx=(S(18), S(2)), pady=S(16))
        ToolTip(self.btn_add, "再加一张截图（F2）")

        self.thumbs = tk.Frame(foot, bg=C["window"])
        self.thumbs.pack(side="left", padx=(S(2), S(8)), pady=S(13))
        self._render_thumbs()

        self.field = RoundedField(foot, height=S(40), radius=S(13))
        self.field.pack(side="left", fill="x", expand=True, pady=S(12),
                        padx=(0, S(64)))
        self.entry = self.field.entry
        self.entry.bind("<Return>", self._on_entry_return)
        self.entry.bind("<FocusIn>", self._entry_in)
        self.entry.bind("<FocusOut>", self._entry_out)
        self._placeholder = "继续追问…"
        self.field.set_hint(self._placeholder)
        self.entry.bind("<KeyRelease>", self._sync_hint)

        self.send = SendButton(foot, self._on_send_click, size=S(36))
        self.send.place(relx=1.0, rely=0.5, anchor="e", x=-S(18))

        # ---- 正文 ----
        self.view = MarkdownView(card)
        self.view.pack(fill="both", expand=True)
        try:
            self.view.text.bind("<Button-3>", self._show_context_menu)
        except Exception:
            pass
        if self._borderless:
            self.after(80, lambda: self._build_resize_grips(card))

        # 右下角悬浮的「回到底部」按钮
        self.btn_bottom = PillButton(
            self.view, "", self._scroll_to_bottom, bg=C["window"],
            hover=C["panel2"], fg=C["dim"], padx=0, height=S(34),
            radius=S(17), min_width=S(34),
            image=window_glyph("down", S(15)), outline=C["border"])
        self.btn_bottom.place(relx=1.0, rely=1.0, anchor="se",
                              x=-S(40), y=-S(14))
        ToolTip(self.btn_bottom, "回到最新")
        self.btn_bottom.place_forget()

        self.after(600, self._watch_bottom)

        # ---- 搜索条（Ctrl+F）----
        self.search_bar = tk.Frame(self.view, bg=C["window"])
        self.search_field = RoundedField(self.search_bar, height=S(32),
                                         radius=S(10))
        self.search_field.pack(side="left", ipadx=S(2))
        self.search_field.entry.bind("<KeyRelease>", self._on_search_type, add="+")
        self.search_field.entry.bind("<Return>", lambda e: self._search_step(1),
                                     add="+")
        self.search_field.entry.bind("<Escape>", lambda e: self._toggle_search(False),
                                     add="+")
        self.search_count = tk.Label(self.search_bar, text="", bg=C["window"],
                                     fg=C["dimmer"], font=(FONT_UI, F(11)),
                                     width=6)
        self.search_count.pack(side="left", padx=(S(8), S(4)))
        for glyph, cmd in (("▲", lambda: self._search_step(-1)),
                           ("▼", lambda: self._search_step(1)),
                           ("✕", lambda: self._toggle_search(False))):
            PillButton(self.search_bar, glyph, cmd, bg=C["window"],
                       hover=C["hover"], fg=C["dim"], font=(FONT_UI, F(11)),
                       padx=0, height=S(26), radius=S(13),
                       min_width=S(28)).pack(side="left", padx=(S(2), 0))
        self._hits = []
        self._hit_idx = -1
        try:
            self.view.text.tag_configure("hit", background="#ffe58a",
                                         foreground="#0f1115")
        except tk.TclError:
            pass

        self._selbar = SelToolbar(self, self._quote_selection, self.copy_selection)
        self._sel_text = ""
        self.view.text.bind("<ButtonPress-1>", lambda e: self._selbar.hide(), add="+")
        self.view.text.bind("<ButtonRelease-1>", self._on_text_release, add="+")
        self.view.text.bind("<MouseWheel>", self._on_wheel_follow, add="+")
        self.view.text.bind("<MouseWheel>", lambda e: self._selbar.hide(), add="+")
        self.bind("<Configure>", self._on_win_configure, add="+")

        self.bind("<Key>", lambda e: self._selbar.hide(), add="+")
        def _on_esc(_e=None):
            if self.search_bar.winfo_ismapped():
                self._toggle_search(False)
                return "break"
            self.close()
            return "break"

        self.bind("<Escape>", _on_esc)
        self.bind("<Control-c>", lambda e: self.copy_selection())
        self.bind("<Control-Return>", lambda e: self._send_followup())
        self.bind("<F5>", lambda e: self.regenerate())
        self.bind("<F2>", lambda e: self._attach_capture())
        self.bind("<Control-f>", lambda e: (self._toggle_search(True), "break")[1])
        self.bind("<Control-t>", lambda e: (self.export_csv(), "break")[1])
        self.bind("<Control-r>", lambda e: (self._toggle_speak(), "break")[1])
        self.bind("<Control-s>", lambda e: self.export_markdown())
        self.bind("<Control-Shift-S>", lambda e: self.export_card())
        self.bind("<Control-h>", lambda e: self._open_history())
        self.bind("<Control-p>", lambda e: self._pin_image())
        self.bind("<Return>", lambda e: self._send_followup())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _load_models(self) -> None:
        ids = self.client.list_models()
        if ids:
            merged = []
            for name in [self.client.model] + ids:
                if name not in merged:
                    merged.append(name)
            self._models = merged

    # ---------------- 无边框标题栏 ----------------
    def _build_titlebar(self, parent) -> None:
        bar = tk.Frame(parent, bg=C["window"], height=S(36))
        bar.pack(fill="x")
        bar.pack_propagate(False)
        try:
            self._title_icon = ImageTk.PhotoImage(make_app_icon(S(16)))
            icon = tk.Label(bar, image=self._title_icon, bg=C["window"])
            icon.pack(side="left", padx=(S(14), S(7)))
        except Exception:
            icon = tk.Frame(bar, bg=C["window"], height=1)
            icon.pack(side="left")
        title = tk.Label(bar, text=APP_NAME, bg=C["window"], fg=C["dim"],
                         font=(FONT_UI, F(12)))
        title.pack(side="left")

        for kind, cmd in (("close", self.close), ("max", self._toggle_max),
                          ("min", self._minimize)):
            btn = PillButton(bar, "", cmd, bg=C["window"], hover=C["hover"],
                             fg=C["dim"], padx=0, height=S(26), radius=S(14),
                             min_width=S(30), image=window_glyph(kind, S(12)))
            btn.pack(side="right", padx=(S(2), S(6)), pady=S(5))
            ToolTip(btn, {"close": "关闭（Esc）", "max": "最大化 / 还原",
                          "min": "最小化"}[kind])

        for widget in (bar, icon, title):
            widget.bind("<ButtonPress-1>", self._win_drag_start)
            widget.bind("<B1-Motion>", self._win_drag_move)
            widget.bind("<ButtonRelease-1>", self._win_drag_end)
            widget.bind("<Double-Button-1>", lambda e: self._toggle_max())

    def _build_resize_grips(self, parent) -> None:
        def strip(place_kw, cursor, mode):
            f = tk.Frame(parent, bg=C["window"], cursor=cursor)
            f.place(**place_kw)
            f.bind("<ButtonPress-1>", lambda e: self._resize_start(e, mode))
            f.bind("<B1-Motion>", self._resize_move)
            f.bind("<ButtonRelease-1>", lambda e: self._save_geometry())
            f.lift()

        strip({"relx": 1.0, "y": S(36), "anchor": "ne", "relheight": 1.0,
               "height": -S(36) - S(8), "width": S(6)}, "size_we", "w")
        strip({"x": 0, "rely": 1.0, "anchor": "sw", "relwidth": 1.0,
               "width": -S(8), "height": S(6)}, "size_ns", "h")
        strip({"relx": 1.0, "rely": 1.0, "anchor": "se",
               "width": S(22), "height": S(22)}, "size_nw_se", "both")

    def _apply_borderless_chrome(self) -> None:
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            ex = USER32.GetWindowLongW(hwnd, -20)
            USER32.SetWindowLongW(hwnd, -20, ex | 0x00040000)  # WS_EX_APPWINDOW
            USER32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
            dark = ctypes.c_int(1 if theme.DARK else 0)
            DWM.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
            if theme.DARK:
                try:
                    backdrop = ctypes.c_int(2)      # DWMSBT_MAINWINDOW (Mica)
                    DWM.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(backdrop), 4)
                except Exception:
                    pass
            enable_custom_shadow(self, radius=S(12), spread=S(16), alpha=120)
            self._apply_round_region()
            self.bind("<Configure>", lambda e: self._apply_round_region(), add="+")
        except Exception:
            log("无边框窗口设置失败：\n" + traceback.format_exc())

    def _apply_round_region(self) -> None:
        size = (self.winfo_width(), self.winfo_height())
        if size == getattr(self, "_region_size", None):
            return
        self._region_size = size
        try:
            set_rounded_region(self, S(12))
        except Exception:
            pass

    def _on_map(self, event=None) -> None:
        if not self._borderless:
            return
        if self._minimizing:
            self.after(80, self._finish_restore)

    def _finish_restore(self) -> None:
        self._minimizing = False
        try:
            self.overrideredirect(True)
        except tk.TclError:
            return
        for delay in (40, 200, 500):
            self.after(delay, self._apply_borderless_chrome)

    def _win_drag_start(self, event) -> None:
        self._win_off = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())
        self._drag_active = True
        self._drag_target = None

    def _win_drag_move(self, event) -> None:
        if not self._win_off:
            return
        dx, dy = self._win_off
        self._drag_target = (int(event.x_root - dx), int(event.y_root - dy))
        if self._drag_job is None:
            self._drag_job = self.after(0, self._apply_drag_pos)

    def _resync_shadow(self) -> None:
        try:
            shadow = getattr(self, "_shadow", None)
            if shadow is None:
                return
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            USER32.ShowWindow(shadow.hwnd, 8)
            self._shadow_off = False
            shadow.sync(hwnd, self.winfo_rootx(), self.winfo_rooty(),
                        self.winfo_width(), self.winfo_height())
        except Exception:
            pass

    def _apply_drag_pos(self) -> None:
        """把一帧内的多次移动合并成一次 geometry 调用，避免 UI 线程被刷爆。"""
        self._drag_job = None
        target = getattr(self, "_drag_target", None)
        if target:
            try:
                self.geometry(f"+{target[0]}+{target[1]}")
            except tk.TclError:
                pass

    def _apply_resize(self) -> None:
        self._drag_job = None
        size = getattr(self, "_resize_target", None)
        size_pos = getattr(self, "_drag_target", None)
        if not size:
            return
        try:
            if size_pos:
                self.geometry(f"{size[0]}x{size[1]}+{size_pos[0]}+{size_pos[1]}")
            else:
                self.geometry(f"{size[0]}x{size[1]}")
        except tk.TclError:
            pass

    def _win_drag_end(self, _e=None) -> None:
        self._apply_drag_pos()
        self._drag_active = False
        self._drag_target = None
        self.after(16, self._resync_shadow)
        self._on_configure(None) if False else None
        if self._geo_job is None:
            self._geo_job = self.after(600, self._save_geometry)

    def _resize_start(self, event, mode: str = "both") -> None:
        self._res = (event.x_root, event.y_root, self.winfo_width(),
                     self.winfo_height(), mode)

    def _resize_move(self, event) -> None:
        if not self._res:
            return
        x0, y0, w0, h0, mode = self._res
        w, h = w0, h0
        if mode in ("both", "w"):
            w = max(S(640), w0 + (event.x_root - x0))
        if mode in ("both", "h"):
            h = max(S(440), h0 + (event.y_root - y0))
        dx, dy = self._win_off or (0, 0)
        self._drag_target = (int(event.x_root - dx), int(event.y_root - dy))
        self._resize_target = (int(w), int(h))
        if self._drag_job is None:
            self._drag_job = self.after(0, self._apply_resize)

    def _toggle_max(self) -> None:
        if not self._borderless:
            self.state("normal" if self.state() == "zoomed" else "zoomed")
            return
        if self._maxed:
            if self._restore_geom:
                self.geometry(self._restore_geom)
            self._maxed = False
        else:
            self._restore_geom = self.geometry()
            x, y, w, h = work_area()
            self.geometry(f"{w}x{h}+{x}+{y}")
            self._maxed = True

    def _minimize(self) -> None:
        if not self._borderless:
            self.iconify()
            return
        try:
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            USER32.SendMessageW(hwnd, 0x0112, 0xF020, 0)
        except Exception:
            log("最小化失败：\n" + traceback.format_exc())

    # ---------------- 自适应尺寸 ----------------
    def _content_height(self):
        try:
            text = self.view.text
            n = text.count("1.0", "end-1c", "displaylines")
            if isinstance(n, tuple):
                n = n[0]
            n = int(n)
            info = text.dlineinfo("1.0")
            line_h = info[3] if info else S(24)
        except Exception:
            return None
        if n <= 0:
            return None
        chrome = S(36 + 52 + 1 + 96)
        return chrome + int(n * line_h) + S(16)

    def _live_fit(self) -> None:
        self._live_job = None
        if self._maxed or not self.cfg.get("auto_fit", True) or not self.busy:
            return
        need = self._content_height()
        if need is None:
            return
        wa_x, wa_y, wa_w, wa_h = work_area()
        target = min(need, wa_h - S(40))
        cur = self.winfo_height()
        if target > cur + S(24):
            y = self.winfo_y()
            if y + target > wa_y + wa_h - S(20):
                y = max(wa_y + S(10), wa_y + wa_h - S(20) - target)
            self.geometry(f"{self.winfo_width()}x{int(target)}+{self.winfo_x()}+{int(y)}")

    def _schedule_live_fit(self) -> None:
        if self._live_job is None:
            self._live_job = self.after(350, self._live_fit)

    def _fit_to_content(self) -> None:
        if not self.cfg.get("auto_fit", True) or self._maxed:
            return
        need = self._content_height()
        if need is None:
            return
        wa_x, wa_y, wa_w, wa_h = work_area()
        h = max(S(440), min(need, wa_h - S(60)))
        w = self.winfo_width()
        x, y = self.winfo_x(), self.winfo_y()
        if y + h > wa_y + wa_h - S(20):
            y = max(wa_y + S(10), wa_y + wa_h - S(20) - h)
        if abs(h - self.winfo_height()) > S(12):
            self.geometry(f"{w}x{int(h)}+{x}+{int(y)}")

    # ---------------- 动作入口 ----------------
    def _plain_text(self) -> str:
        """把 markdown 去掉符号，得到适合朗读的纯文本。"""
        out = []
        for line in self.doc.splitlines():
            t = line.strip()
            if t.startswith("```") or t.startswith("|"):
                continue
            t = re.sub(r"^#{1,6}\s*", "", t)
            t = re.sub(r"^[-*+]\s+", "", t)
            t = re.sub(r"^\d+\.\s+", "", t)
            t = t.replace("**", "").replace("`", "").replace("~~", "")
            t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
            if t:
                out.append(t)
        return "。\n".join(out)

    def _toggle_speak(self) -> None:
        if _SPEAK_PROC is not None and _SPEAK_PROC.poll() is None:
            stop_speaking()
            self.app.toast("已停止朗读")
            return
        text = self._plain_text()
        if not text.strip():
            self.app.toast("还没有可朗读的内容")
            return
        if speak_text(text):
            self.app.toast("正在朗读…再按一次停止")

    def _open_achievements(self) -> None:
        try:
            AchievementsWindow(self, self.app)
        except Exception:
            log("打开成就失败：\n" + traceback.format_exc())

    def _open_history(self) -> None:
        HistoryWindow(self, self.app)

    def _open_settings(self) -> None:
        SettingsWindow(self, self.app)

    def _pin_image(self) -> None:
        try:
            img = self.images[-1]
        except IndexError:
            return
        PinWindow(self, img)
        self.app._stats_event("pins")
        self.app.toast("已贴到屏幕 · 右键或 Esc 关闭")

    def export_markdown(self) -> None:
        if not self.doc.strip():
            self.app.toast("还没有内容可以导出")
            return
        try:
            ts = time.strftime("%Y%m%d_%H%M%S")
            out = desktop_dir() / f"截问_{ts}.md"
            head = f"# 截问 SnapAsk · {time.strftime('%Y-%m-%d %H:%M')}\n\n"
            out.write_text(head + self.doc, encoding="utf-8")
            self.app._stats_event("exports")
            self.app.toast(f"已导出 {out.name}")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出失败：{exc}")

    def export_card(self) -> None:
        text = self._plain_answer()
        if not text.strip():
            self.app.toast("还没有内容可以导出")
            return
        try:
            W = S(760)
            pad = S(36)
            f_body = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", S(15))
            f_bold = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", S(19))
            f_small = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", S(11))
            max_w = W - pad * 2

            lines = []
            for raw in text.split("\n"):
                if not raw:
                    lines.append("")
                    continue
                cur = ""
                for ch in raw:
                    if f_body.getlength(cur + ch) > max_w:
                        lines.append(cur)
                        cur = ch
                    else:
                        cur += ch
                lines.append(cur)
            lh = int(S(15) * 1.55)
            H = pad * 2 + S(30) + S(22) + len(lines) * lh + S(30)

            card = Image.new("RGB", (W, H), "#ffffff")
            d = ImageDraw.Draw(card)
            d.text((pad, pad), "截问 SnapAsk", font=f_bold, fill="#0f1115")
            stamp = time.strftime("%Y-%m-%d %H:%M")
            d.text((W - pad - f_small.getlength(stamp), pad + S(8)), stamp,
                   font=f_small, fill="#adb2b8")
            y = pad + S(30)
            q = (self.question or "").strip()
            if q:
                qline = q if len(q) <= 42 else q[:42] + "…"
                d.text((pad, y), qline, font=f_body, fill="#61666b")
                y += S(22)
            d.line((pad, y + S(6), W - pad, y + S(6)), fill="#f0f1f3", width=1)
            y += S(18)
            for line in lines:
                d.text((pad, y), line, font=f_body, fill="#0f1115")
                y += lh

            margin = S(40)
            r = S(18)
            canvas = Image.new("RGB", (W + margin * 2, H + margin * 2), "#eef0f4")
            shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            sd = ImageDraw.Draw(shadow)
            sd.rounded_rectangle((margin + S(2), margin + S(6),
                                  margin + W + S(2), margin + H + S(6)),
                                 radius=r, fill=(15, 17, 21, 60))
            shadow = shadow.filter(ImageFilter.GaussianBlur(S(7)))
            canvas = Image.alpha_composite(canvas.convert("RGBA"), shadow)
            mask = Image.new("L", (W, H), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=r,
                                                   fill=255)
            canvas.paste(card, (margin, margin), mask)
            out = desktop_dir() / f"截问卡片_{time.strftime('%Y%m%d_%H%M%S')}.png"
            canvas.convert("RGB").save(out)
            self.app._stats_event("exports")
            self.app.toast(f"已导出卡片 {out.name}")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出卡片失败：{exc}")

    def _thumb_photo(self, image: Image.Image) -> "ImageTk.PhotoImage":
        key = id(image)
        hit = self._thumb_cache.get(key)
        if hit is not None:
            return hit
        side = S(38)
        th = image.copy()
        th.thumbnail((side * 2, side * 2), Image.LANCZOS)
        th = th.resize((side, side), Image.LANCZOS).convert("RGB")
        radius = S(13)
        mask = Image.new("L", (side * 4, side * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * 4 - 1, side * 4 - 1),
                                               radius * 4, fill=255)
        mask = mask.resize((side, side), Image.LANCZOS)
        base = Image.new("RGB", (side, side), C["window"])
        base.paste(th, (0, 0), mask)
        try:
            ImageDraw.Draw(base).rounded_rectangle(
                (1, 1, side - 2, side - 2), radius=max(2, radius - 1),
                outline=C["border"], width=max(1, S(1)))
        except Exception:
            pass
        photo = ImageTk.PhotoImage(base)
        self._thumb_cache[key] = photo
        return photo

    def _render_thumbs(self) -> None:
        for w in self.thumbs.winfo_children():
            w.destroy()
        total = len(self.images)
        start = max(0, total - 3)
        pending_start = total - len(self.pending) if self.pending else total
        for idx in range(start, total):
            c = tk.Canvas(self.thumbs, width=S(38), height=S(38), bg=C["window"],
                          highlightthickness=0, cursor="hand2")
            c.pack(side="left", padx=(0, S(7)))
            photo = self._thumb_photo(self.images[idx])
            c.create_image(S(19), S(19), image=photo)
            c._photo = photo
            c.bind("<ButtonPress-1>", lambda e, i=idx: self._thumb_press(i))
            c.bind("<ButtonRelease-1>", lambda e, i=idx: self._thumb_release(i))

            badge = c.create_image(S(26), S(1), anchor="nw", state="hidden",
                                   image=close_badge(S(12)))
            c.tag_bind(badge, "<Button-1>",
                       lambda e, i=idx: self._click_remove(i))
            c.bind("<Enter>", lambda e, item=badge: c.itemconfigure(
                item, state="normal", image=close_badge(S(12), True)))
            c.bind("<Leave>", lambda e, item=badge: c.itemconfigure(
                item, state="hidden", image=close_badge(S(12))))
            if idx >= pending_start:
                c.create_oval(S(30), S(30), S(37), S(37), fill=C["accent"],
                              outline=C["window"], width=S(2))
        if start > 0:
            tk.Label(self.thumbs, text=f"+{start}", bg=C["window"], fg=C["dimmer"],
                     font=(FONT_UI, F(11))).pack(side="left", padx=(0, S(6)))

    def _thumb_press(self, index: int) -> None:
        self._thumb_index = index

    def _thumb_release(self, index: int) -> None:
        if getattr(self, "_dragging", False):
            return
        self._preview(index)

    def _click_remove(self, index: int):
        self._remove_image(index)
        return "break"

    def _remove_image(self, index: int) -> None:
        """删掉一张图；空了就退化成纯文本追问。"""
        if not (0 <= index < len(self.images)):
            return
        if self.busy:
            self.toast("正在分析，完成后再删")
            return
        del self.images[index]
        if self.pending:
            pending_start = len(self.images) - len(self.pending) + 1
            if index >= pending_start - 1:
                self.pending.pop()
        self._render_thumbs()
        self._set_pending_state()
        if not self.images:
            self.field.set_hint("图片已全部删除，可以直接文字追问…")

    def _place(self, bbox) -> None:
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        saved = str(self.cfg.get("window_geometry") or "")
        m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", saved)
        if m:
            w, h, x, y = map(int, m.groups())
            if S(600) <= w <= sw and S(400) <= h <= sh and -20 <= x <= sw - 120 \
                    and -20 <= y <= sh - 120:
                self.geometry(f"{w}x{h}+{x}+{y}")
                return
        # 没有历史尺寸时，按截图的宽高比挑一个合适的窗口比例
        ar = self.image.width / max(1, self.image.height)
        if self.cfg.get("auto_fit", True):
            w = int(min(max(S(760), S(700) * ar + S(300)), S(1060), sw - S(60)))
            h = int(min(max(S(480), w * 0.62), S(self.D_H), sh - S(120)))
        else:
            w = min(S(self.D_W), sw - S(60))
            h = min(S(self.D_H), sh - S(120))
        if bbox:
            x1, y1, x2, y2 = bbox
        else:
            px, py = self.winfo_pointerxy()
            x1, y1, x2, y2 = px, py, px, py
        x = x2 + S(20)
        if x + w > sw - S(24):
            x = x1 - w - S(20)
        if x < S(24):
            x = max(S(24), (sw - w) // 2)
        y = max(S(40), min(y1 - S(30), sh - h - S(80)))
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------------- 几何持久化 ----------------
    def _on_configure(self, e) -> None:
        if e is not None and e.widget is not self:
            return
        if getattr(self, "_drag_active", False):
            return                      # 拖动中不折腾定时器，松手后再存
        if self._geo_job:
            try:
                self.after_cancel(self._geo_job)
            except tk.TclError:
                pass
        self._geo_job = self.after(900, self._save_geometry)

    def _save_geometry(self) -> None:
        self._geo_job = None
        try:
            if self.state() != "normal":
                return
            geo = (f"{self.winfo_width()}x{self.winfo_height()}"
                   f"+{self.winfo_rootx()}+{self.winfo_rooty()}")
            if self.cfg.get("window_geometry") != geo:
                self.cfg["window_geometry"] = geo
                save_config(self.cfg)
        except (tk.TclError, OSError):
            pass

    # ---------------- 引用新截图 ----------------
    def attach(self, image: Image.Image) -> None:
        """把刚框选的截图引用到当前会话，等用户提问后再发送。"""
        if self.busy:
            self.app.toast("正在回答，稍后再引用")
            return
        self.images.append(image)
        self.pending.append(image)
        self._render_thumbs()
        self._set_pending_state()
        self.after(40, self._focus_entry)

    def _focus_entry(self) -> None:
        if not alive(self):
            return
        try:
            self.deiconify()
            self.lift()
            force_foreground(self)
            self.entry.focus_set()
            hwnd = USER32.GetParent(self.winfo_id()) or self.winfo_id()
            log("引用后前台化: fg=%s win=%s ok=%s" % (
                USER32.GetForegroundWindow(), hwnd,
                USER32.GetForegroundWindow() == hwnd))
        except tk.TclError:
            pass

    def _set_pending_state(self) -> None:
        if self.pending:
            self._placeholder = "关于新截图想问什么？回车直接分析"
            txt = f"已添加 {len(self.pending)} 张图片 · 输入问题后回车"
            self.status_lbl.configure(text=txt, fg=C["accent"])
            try:
                self._status_tip.text = txt
            except Exception:
                pass
            self.status_dot.itemconfigure(self._dot_item, fill=C["accent"])
        else:
            self._placeholder = "继续追问…"
        try:
            self._sync_hint()
        except tk.TclError:
            pass

    def _attach_capture(self) -> None:
        if self.busy:
            self.app.toast("正在回答，稍后再引用")
            return
        self.app.begin_capture(False, attach=True)

    # ---------------- 输入框占位 ----------------
    def _on_win_configure(self, event) -> None:
        if event.widget is self:
            self._selbar.hide()

    def _on_wheel_follow(self, event) -> None:
        try:
            if event.delta > 0:
                self._follow = False
            elif self.view.is_at_bottom():
                self._follow = True
        except tk.TclError:
            return
        self.view.text.after(60, self._refresh_bottom_btn)

    def _watch_bottom(self) -> None:
        if not alive(self):
            return
        try:
            self._refresh_bottom_btn()
        except Exception:
            pass
        try:
            self.after(300, self._watch_bottom)
        except tk.TclError:
            pass

    # ---------- 搜索 ----------
    def _toggle_search(self, show=None) -> None:
        visible = bool(self.search_bar.winfo_ismapped())
        if show is None:
            show = not visible
        if show:
            self.search_bar.place(relx=1.0, x=-S(60), y=S(10), anchor="ne")
            self.search_bar.lift()
            self.search_field.entry.focus_force()
            self._on_search_type()
        else:
            self.search_bar.place_forget()
            try:
                self.view.text.tag_remove("hit", "1.0", "end")
            except tk.TclError:
                pass
            self._hits = []
            self._hit_idx = -1
            self.search_count.configure(text="")

    def _on_search_type(self, _e=None) -> None:
        q = self.search_field.entry.get()
        text = self.view.text
        try:
            text.tag_remove("hit", "1.0", "end")
        except tk.TclError:
            return
        self._hits = []
        if q:
            start = "1.0"
            while True:
                pos = text.search(q, start, stopindex="end", nocase=True)
                if not pos:
                    break
                end = f"{pos}+{len(q)}c"
                text.tag_add("hit", pos, end)
                self._hits.append(pos)
                start = end
        self._hit_idx = -1
        self.search_count.configure(
            text=f"{len(self._hits)} 处" if self._hits else ("无" if q else ""))
        if self._hits:
            self._search_step(1)

    def _search_step(self, delta: int) -> None:
        if not self._hits:
            return
        self._hit_idx = (self._hit_idx + delta) % len(self._hits)
        pos = self._hits[self._hit_idx]
        try:
            self.view.text.see(pos)
        except tk.TclError:
            return
        self.search_count.configure(
            text=f"{self._hit_idx + 1}/{len(self._hits)}")

    # ---------- 表格导出 ----------
    def export_csv(self) -> None:
        """把回答里的 markdown 表格导出成 CSV。"""
        rows_all, block = [], []
        in_code = False
        for line in self.doc.splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                block = []
                continue
            if in_code:
                continue
            if line.count("|") >= 2:
                block.append(line)
            elif block:
                rows_all.append(list(block))
                block = []
        if block:
            rows_all.append(list(block))
        tables = []
        for blk in rows_all:
            cells = []
            for line in blk:
                stripped = line.strip().strip("|")
                if set(stripped.replace("|", "").replace("-", "").replace(":", "").replace(" ", "")) == set():
                    continue                     # 分隔行
                cells.append([c.strip() for c in stripped.split("|")])
            if len(cells) >= 2:
                tables.append(cells)
        if not tables:
            self.app.toast("回答里没有表格")
            return
        try:
            import csv as _csv
            out_dir = desktop_dir()
            ts = time.strftime("%Y%m%d_%H%M%S")
            paths = []
            for i, rows in enumerate(tables, 1):
                if i > 20:
                    break
                suffix = f"_{i}" if len(tables) > 1 else ""
                out = out_dir / f"截问表格_{ts}{suffix}.csv"
                with open(out, "w", newline="", encoding="utf-8-sig") as f:
                    _csv.writer(f).writerows(rows)
                paths.append(out)
            self.app._stats_event("exports")
            self.app.toast(f"已导出 {len(paths)} 个 CSV 到桌面")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出表格失败：{exc}")

    def _refresh_achv_chip(self) -> None:
        try:
            stats = getattr(self.app, "stats", None)
            data = stats.data if stats is not None else {}
            n, total, nxt = achievement_progress(data)
            text = f"★ {n}/{total}"
            tip = f"已解锁 {n}/{total}"
            if nxt:
                title, cur, target = nxt
                text += f" · {title} {min(cur, target)}/{target}"
                tip += f"\n下一枚：{title} {min(cur, target)}/{target}"
            self._achv_text = text
            self.btn_achv.itemconfigure(self.btn_achv._text, text=text)
            try:
                self._achv_tip.text = tip
            except Exception:
                pass
        except Exception:
            pass

    def _refresh_bottom_btn(self) -> None:
        try:
            if not self.busy:
                self.update_idletasks()
            if self.view.is_at_bottom():
                self.btn_bottom.place_forget()
            else:
                self.btn_bottom.place(relx=1.0, rely=1.0, anchor="se",
                                      x=-S(40), y=-S(14))
                self.btn_bottom.lift()
        except tk.TclError:
            pass

    def _scroll_to_bottom(self) -> None:
        self._follow = True
        self.view.scroll_to_bottom()
        self.after(70, self._refresh_bottom_btn)

    def _on_text_release(self, event) -> None:
        self.after(10, lambda: self._maybe_show_selbar(event.x_root, event.y_root))

    def _maybe_show_selbar(self, x: int, y: int) -> None:
        if not alive(self):
            return
        try:
            sel = self.view.text.get("sel.first", "sel.last")
        except tk.TclError:
            sel = ""
        sel = sel.strip()
        if not sel:
            self._selbar.hide()
            return
        self._sel_text = sel
        self._selbar.show_at(x, y)

    def _quote_selection(self) -> None:
        """把选中的文字挂在引用条上，输入框留给问题本身。"""
        text = (self._sel_text or "").strip()
        self._selbar.hide()
        if not text:
            return
        if len(text) > 800:
            text = text[:800] + "…"
        self.quote_text = " ".join(text.split())
        self.quote_bar.set_text(self.quote_text)
        if not self.quote_bar.winfo_ismapped():
            self.quote_bar.pack(side="top", fill="x", padx=S(18), pady=(S(8), 0),
                                before=self.btn_add)
        self.field._hide_hint()
        self.focus_force()
        self.entry.focus_set()

    def _clear_quote(self) -> None:
        self.quote_text = ""
        try:
            self.quote_bar.pack_forget()
        except tk.TclError:
            pass

    def _on_entry_return(self, _e):
        self._send_followup()
        return "break"

    def _sync_hint(self, _e=None) -> None:
        self.field.set_hint(self._placeholder, show=not self.entry.get().strip())

    def _entry_in(self, _e) -> None:
        self.field.set_hint(self._placeholder, show=False)

    def _entry_out(self, _e) -> None:
        self._sync_hint()

    # ---------------- 请求 ----------------
    def _start_turn(self, question: str, images, first: bool = False) -> None:
        if self.busy:
            return
        self._last_turn = (question, list(images or []), first)
        self.busy = True
        self._stopped = False
        self._started = time.time()
        self._usage = {}
        self.view.use_cards = False
        self.status_lbl.configure(text="正在分析", fg=C["dimmer"])
        try:
            self._status_tip.text = "正在分析…"
        except Exception:
            pass
        self.status_dot.itemconfigure(self._dot_item, fill=C["accent"])
        self._dots = 0
        for btn in (getattr(self, "_retry_btn", None),
                    getattr(self, "_key_btn", None)):
            try:
                btn.place_forget()
            except Exception:
                pass
        try:
            self.send.set_busy(True)
        except Exception:
            pass
        self._animate()

        if self.cfg.get("privacy_mask", True):
            try:
                question, redacted = redact_sensitive(question)
                if redacted:
                    self.app.toast("已自动打码：" + "、".join(sorted(set(redacted))))
            except Exception:
                log(traceback.format_exc())
        content = [{"type": "text", "text": question}]
        for im in images:
            content.append({"type": "image_url",
                            "image_url": {"url": image_to_data_url(im),
                                          "detail": "original"}})
        persona_name = str(self.cfg.get("persona") or "正经")
        persona_prompt = (self.cfg.get("personas") or {}).get(persona_name, "")
        if persona_prompt and not any(m.get("role") == "system"
                                     for m in self.messages):
            self.messages.insert(0, {"role": "system", "content": persona_prompt})
        self.messages.append({"role": "user", "content": content})
        try:
            self._trim_old_images()
        except Exception:
            pass
        if not first:
            label = "追加图片" if images else "追问"
            self.doc += f"\n\n**▸ {label}：** {question}\n\n"
            self.view.render(self.doc)

        threading.Thread(target=self._worker, daemon=True).start()

    def _animate(self) -> None:
        if not alive(self) or not self.busy:
            return
        self._dots = (self._dots + 1) % 4
        self.status_lbl.configure(text="正在分析" + "·" * self._dots)
        try:
            self.status_lbl.configure(fg=C["dimmer"])
        except tk.TclError:
            return
        self._tick = self.after(150, self._animate)

    def _trim_old_images(self, keep_user_msgs: int = 2) -> None:
        """只保留最近几条用户消息里的图片，更早的换成占位文字。

        每张图在 messages 里是 1~3MB 的 base64，长对话会一直累积，
        而且每轮追问都要重新上传，砍掉旧图能同时省内存和上行流量。
        """
        user_seen = 0
        for msg in reversed(self.messages):
            if msg.get("role") != "user":
                continue
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            has_img = any(p.get("type") == "image_url" for p in content)
            if not has_img:
                continue
            user_seen += 1
            if user_seen <= keep_user_msgs:
                continue
            kept = [p for p in content if p.get("type") != "image_url"]
            kept.append({"type": "text",
                         "text": "（早前附带的截图已省略，需要重看请重新截图）"})
            msg["content"] = kept

    def _worker(self) -> None:
        try:
            text, usage = self.client.chat_stream(
                self.messages, on_delta=self._on_delta, cancel=self.cancel,
            )
            self._usage = usage or {}
            self.messages.append({"role": "assistant", "content": text})
            self.app.q.put(("done", (self, text)))
        except ApiError as e:
            self.app.q.put(("error", (self, str(e))))
        except Exception as e:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.q.put(("error", (self, f"意外错误：{e}")))

    def _on_delta(self, piece: str) -> None:
        with self._lock:
            self._pending.append(piece)

    def _flush_loop(self) -> None:
        if not alive(self):
            return
        with self._lock:
            if self._pending:
                delta = "".join(self._pending)
                self._pending.clear()
            else:
                delta = ""
        if delta:
            self.doc += delta
            self.view._streaming = True
            now = time.perf_counter()
            n = len(self.doc)
            # 文档越长，Tk 每次重排越贵：逐步放宽刷新间隔，肉眼仍跟得上
            gap = 0.09 if n < 6000 else (0.13 if n < 15000 else 0.17)
            # 再按实测渲染耗时自适应：一次要 200ms 就别 90ms 刷一次
            avg_ms = getattr(self, "_render_avg_ms", 0.0)
            if avg_ms > 25:
                gap = min(0.35, max(gap, avg_ms * 2.5 / 1000))
            min_chunk = 60 if n < 6000 else 120
            if len(delta) >= min_chunk or now - getattr(self, "_render_t", 0) > gap:
                self._render_t = now
                t0 = time.perf_counter()
                self.view.render(self.doc)
                cost = (time.perf_counter() - t0) * 1000
                self._render_avg_ms = (avg_ms * 0.7 + cost * 0.3) if avg_ms else cost
            if self._follow:
                self.view.scroll_to_bottom()
            self._refresh_bottom_btn()
            self._schedule_live_fit()
            if self.cfg.get("typing_sound") and delta.strip():
                now = time.perf_counter()
                if now - self._sound_t > 0.06:
                    self._sound_t = now
                    play_click()
        try:
            self.after(110, self._flush_loop)
        except tk.TclError:
            pass

    # ---------------- 回调 ----------------
    def _save_history(self, answer: str) -> None:
        if not self.cfg.get("history_enabled", True):
            return
        try:
            imgs = getattr(self, "images", [])
            history_append({
                "ts": time.strftime("%Y-%m-%d %H:%M"),
                "question": (self.question or "").strip(),
                "answer": answer or "",
                "model": getattr(self.client, "model", ""),
                "persona": str(self.cfg.get("persona") or ""),
                "images": len(imgs),
                "thumb": _thumb_b64(imgs[-1]) if imgs else "",
            })
        except Exception:
            log("保存历史失败：\n" + traceback.format_exc())

    def finish(self, usage: dict) -> None:
        self.view._streaming = False
        self.busy = False
        dt = time.time() - self._started
        with self._lock:
            rest = "".join(self._pending)
            self._pending.clear()
        if rest:
            self.doc += rest
        self.view.use_cards = True
        # 输出被 max_tokens 截断时，补上未闭合的 markdown 标记
        for mark in ("**", "`"):
            if self.doc.count(mark) % 2:
                self.doc += mark
        self.view.render(self.doc)
        self._follow = True
        self.view.scroll_to_bottom()
        self._refresh_bottom_btn()
        self._save_history(self.doc)

        try:
            if self.view.text.yview()[1] > 0.9:
                self.view.text.yview_moveto(1.0)
                self.view.sb.set(*self.view.text.yview())
        except tk.TclError:
            pass
        try:
            log("渲染完成 doc=%d widget=%d yview=%s h=%d" % (
                len(self.doc), len(self.view.text.get("1.0", "end")),
                self.view.text.yview(), self.view.text.winfo_height()))
        except Exception:
            pass
        bits = [("已停止 · %.1fs" if getattr(self, "_stopped", False)
                 else "完成 · %.1fs") % dt]
        if usage:
            bits.append(f"输入 {usage.get('prompt_tokens', '?')} · 输出 "
                        f"{usage.get('completion_tokens', '?')} tokens")
        self._stop_visual()
        full = "   ".join(bits)
        self.status_lbl.configure(text=full, fg=C["dimmer"])
        try:
            self._status_tip.text = full
        except Exception:
            pass
        self.status_dot.itemconfigure(self._dot_item, fill=C["ok"])
        self.after(150, self._fit_to_content)

    def _stop_visual(self) -> None:
        try:
            self.send.set_busy(False)
        except Exception:
            pass

    def stop_generation(self) -> None:
        """中断当前流式输出，保留已生成的部分。"""
        if not self.busy:
            return
        self._stopped = True
        self.cancel.set()
        self.status_lbl.configure(text="已停止", fg=C["dimmer"])
        try:
            self._status_tip.text = "已停止"
        except Exception:
            pass
        self.status_dot.itemconfigure(self._dot_item, fill=C["err"])

    def _retry(self) -> None:
        """重发上一次请求（网络抖动/超时最有用）。"""
        if self.busy:
            return
        last = getattr(self, "_last_turn", None)
        if last is None:
            self.app.toast("没有可重试的请求")
            return
        question, images, first = last
        # 把上一轮的半成品回答 + 问句一起摘掉，避免重发后同一句出现两次
        if self.messages and self.messages[-1].get("role") == "assistant":
            self.messages.pop()
        if self.messages and self.messages[-1].get("role") == "user":
            tail = self.messages[-1].get("content")
            same = True
            if isinstance(tail, list):
                texts = [p.get("text", "") for p in tail
                         if p.get("type") == "text"]
                same = any(question == t for t in texts)
            elif isinstance(tail, str):
                same = tail == question
            if same:
                self.messages.pop()
        self.doc = ""
        self.view.render("")
        for btn in (getattr(self, "_retry_btn", None),
                    getattr(self, "_key_btn", None)):
            try:
                btn.place_forget()
            except Exception:
                pass
        self._start_turn(question, images, first)

    def _edit_key_inline(self) -> None:
        """错误提示里的"填写 Key"：就地补 Key 并重试。"""
        try:
            val = TextPrompt.ask(self, "DeepSeek API Key",
                                 "粘贴以 sk- 开头的 Key…")
        except Exception:
            log("输入 Key 失败：\n" + traceback.format_exc())
            return
        val = (val or "").strip()
        if not val:
            return
        self.cfg["api_key"] = val
        save_config(self.cfg)
        try:
            self.app.key = val
            self.app.client.key = val
        except Exception:
            pass
        self.app.toast("API Key 已保存，正在重试")
        self._retry()

    @staticmethod
    def _short_status(msg: str, limit: int = 26) -> str:
        """状态栏一行放不下长错误：截断显示，完整内容看 tooltip / 正文。"""
        text = " ".join(str(msg).split())
        return text if len(text) <= limit else text[:limit - 1] + "…"

    def fail(self, msg: str) -> None:
        self.view._streaming = False
        self.busy = False
        try:
            self._stop_visual()
        except tk.TclError:
            pass
        self.status_lbl.configure(text=self._short_status(msg), fg=C["err"])
        try:
            self._status_tip.text = msg
        except Exception:
            pass
        self.status_dot.itemconfigure(self._dot_item, fill=C["err"])
        if not self.doc.strip():
            self.doc = f"> ⚠️ {msg}\n"
        else:
            self.doc += f"\n\n> ⚠️ {msg}\n"
        self.view.render(self.doc)
        if "API Key" in msg or "401" in msg:
            try:
                self._key_btn.place(relx=1.0, x=-S(96), y=S(52), anchor="ne")
                self._key_btn.lift()
            except Exception:
                pass
            return
        retryable = any(k in msg for k in (
            "超时", "连接", "网络", "服务端", "繁忙", "网关", "太频繁", "HTTP 5"))
        if retryable:
            try:
                self._retry_btn.place(relx=1.0, x=-S(96), y=S(52), anchor="ne")
                self._retry_btn.lift()
            except Exception:
                pass

    # ---------------- 动作 ----------------
    def _on_send_click(self) -> None:
        """发送键：生成中变"停止"，空闲时发送。"""
        if self.busy:
            self.stop_generation()
        else:
            self._send_followup()

    def _send_followup(self) -> None:
        if self.busy:
            return
        question = self.entry.get().strip()
        hits = sensitive_hits(" ".join([question, self.quote_text]))
        if hits and not self.cfg.get("privacy_mask", True):
            ok = messagebox.askyesno(
                "检测到疑似敏感信息",
                "这段内容里好像有：" + "、".join(hits) +
                "。\n\n仍要发送给模型吗？",
                parent=self)
            if not ok:
                return
        quote = self.quote_text
        if quote:
            body = question or "请解释这段内容。"
            question = f"> {quote}\n\n{body}"
        images = list(self.pending)
        if not question and not images:
            return
        self.pending.clear()
        self.entry.delete(0, "end")
        self._clear_quote()
        self._set_pending_state()
        if not question:
            question = str(self.cfg.get("attach_prompt")
                           or "结合前面的内容，说明这张截图。")
        self._follow = True
        self._start_turn(question, images)
        self.after(40, self._scroll_to_bottom)

    def regenerate(self) -> None:
        if self.busy:
            return
        self.cancel = threading.Event()
        self.doc = ""
        self.messages = []
        self.pending.clear()
        self.images = [self.image]
        self._render_thumbs()
        self._set_pending_state()
        self.view.render("")
        self._start_turn(self.question, [self.image], first=True)

    def _plain_answer(self) -> str:
        """把 markdown 回答转成适合粘贴的纯文本：去掉记号，保留代码正文。"""
        lines, in_code = [], False
        for line in self.doc.splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                lines.append(line)
                continue
            if line.startswith(">"):
                line = line.lstrip("> ").rstrip()
            line = re.sub(r"^#{1,6}\s+", "", line)
            line = line.replace("**", "").replace("`", "").replace("~~", "")
            lines.append(line)
        text = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    def copy_all(self) -> None:
        text = self._plain_answer()
        self.clipboard_clear()
        self.clipboard_append(text)
        self.app.toast(f"已复制全文 · {len(text)} 字")

    def copy_all_code(self) -> None:
        blocks = [b.rstrip("\n") for b in
                  re.findall(r"```[^\n]*\n(.*?)```", self.doc, flags=re.S)
                  if b.strip()]
        if not blocks:
            self.app.toast("回答里没有代码块")
            return
        text = "\n\n".join(blocks)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.app.toast(f"已复制 {len(blocks)} 段代码 · {len(text)} 字")

    def _quote_original_region(self) -> None:
        if getattr(self, "_annotator", None) is not None:
            return
        try:
            self._annotator = AnnotateWindow(self, self.image, self._on_quote_ready)
            try:
                self._annotator._set_tool("crop")
            except Exception:
                pass
        except Exception:
            log("打开裁切引用窗口失败：\n" + traceback.format_exc())
            self.app.toast("打开裁切窗口失败")

    def _on_quote_ready(self, image) -> None:
        self._annotator = None
        self.attach(image)
        self.app.toast("已引用原图局部，回车发送")

    def _show_context_menu(self, event) -> None:
        try:
            menu = tk.Menu(self, tearoff=0, bg=C["panel"], fg=C["text"],
                           activebackground=C["accent_soft"],
                           activeforeground=C["accent"])
            menu.add_command(label="复制全部回答", command=self.copy_all)
            menu.add_command(label="复制所有代码块", command=self.copy_all_code)
            menu.add_command(label="引用选中文字",
                             command=lambda: self._quote_selection())
            menu.add_command(label="引用原图局部…", command=self._quote_original_region)
            menu.tk_popup(event.x_root, event.y_root)
            menu.grab_release()
        except Exception:
            log("右键菜单失败：\n" + traceback.format_exc())

    def copy_selection(self) -> None:
        try:
            sel = self.view.text.get("sel.first", "sel.last")
        except tk.TclError:
            sel = ""
        if sel:
            self.clipboard_clear()
            self.clipboard_append(sel)
            self.app.toast("已复制选中内容")

    def _preview(self, index: int = 0) -> None:
        try:
            img = self.images[index]
        except IndexError:
            img = self.image
        show_preview(self, img, on_close=self._focus_entry)

    def _focus_entry(self) -> None:
        try:
            self.entry.focus_set()
        except tk.TclError:
            pass

    def close(self) -> None:
        stop_speaking()
        self.cancel.set()
        for pin in list(_PINNED):
            pin.close()
        try:
            self._selbar.hide()
            self._selbar.destroy()
        except tk.TclError:
            pass
        self._save_geometry()
        if self._tick:
            try:
                self.after_cancel(self._tick)
            except tk.TclError:
                pass
        self.destroy()


class RoundedField(tk.Canvas):
    """圆角输入框：Canvas 画底，Entry 嵌在内部。"""

    def __init__(self, master, height=46, radius=15, fill=None, outline=None):
        fill = fill or C["subtle"]
        outline = outline or C["border"]
        super().__init__(master, height=height, bg=C["window"], highlightthickness=0, bd=0)
        self.radius = radius
        self.fill = fill
        self.outline = outline
        self.entry = tk.Entry(
            self, bg=fill, fg=C["text"], bd=0, highlightthickness=0,
            insertbackground=C["text"], insertwidth=max(1, S(1)),
            font=(FONT_UI, F(15)),
            selectbackground=C["accent_soft"], selectforeground=C["text"],
            readonlybackground=fill, justify="left")
        self.hint = tk.Label(self, text="", bg=fill, fg=C["dimmer"],
                             font=(FONT_UI, F(15)), anchor="w", cursor="xterm")
        self._hint_show = False
        self._clicked = False
        self._item = None
        self.configure(cursor="xterm")
        self.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", self._redraw)
        self.entry.bind("<Button-1>", self._on_click, add="+")
        self.hint.bind("<Button-1>", self._on_click, add="+")
        self.entry.bind("<KeyRelease>", self._sync_hint, add="+")
        self.entry.bind("<FocusOut>", self._on_focus_out, add="+")
        self.entry.bind("<<Paste>>", lambda e: self.after(10, self._sync_hint), add="+")

    def set_hint(self, text: str, show: bool | None = None) -> None:
        """提示文字浮动在输入框上，不占用 Entry 内容。"""
        self.hint.configure(text=text)
        if show is None:
            show = not self.entry.get().strip()
        self._hint_show = show
        if show:
            self.hint.place(x=S(14), rely=0.5, anchor="w")
        else:
            self.hint.place_forget()

    def _sync_hint(self, _e=None) -> None:
        """有内容、或被用户点过之后，收起浮层提示。"""
        has_text = bool(self.entry.get().strip())
        focused = self.focus_get() is self.entry and self._clicked
        if (has_text or focused) and self._hint_show:
            self.hint.place_forget()
            self._hint_show = False
        elif not has_text and not focused and not self._hint_show and self.hint.cget("text"):
            self.hint.place(x=S(14), rely=0.5, anchor="w")
            self._hint_show = True

    def _on_click(self, event=None):
        """点输入框：立刻把窗口提到前台、落焦、收起提示，光标马上可见。"""
        try:
            top = self.winfo_toplevel()
            hwnd = USER32.GetParent(top.winfo_id()) or top.winfo_id()
            if USER32.GetForegroundWindow() != hwnd:
                force_foreground(top)
            had_focus = self.focus_get() is self.entry
            self.entry.focus_force()
            if not had_focus:
                self.entry.icursor("end")
            self.entry.xview_moveto(1.0)
        except tk.TclError:
            pass
        self._clicked = True
        self._hide_hint()
        return "break"

    def _on_focus_out(self, _e=None) -> None:
        self._clicked = False
        self._sync_hint()

    def _hide_hint(self) -> None:
        if self._hint_show:
            self.hint.place_forget()
            self._hint_show = False

    def _redraw(self, _e=None) -> None:
        w, h = max(2, self.winfo_width()), max(2, self.winfo_height())
        photo = rounded_photo(w, h, self.radius, self.fill, self.outline)
        self._photo = photo
        if self._item is None:
            self.create_image(0, 0, image=photo, anchor="nw")
            self._item = self.create_window(S(14), h / 2, anchor="w",
                                            window=self.entry,
                                            width=max(S(20), w - S(28)),
                                            height=h - S(14))
        else:
            self.itemconfigure(1, image=photo)
            self.coords(self._item, S(14), h / 2)
            self.itemconfigure(self._item, width=max(S(20), w - S(28)),
                               height=h - S(14))


class App:
    def __init__(self, cfg: dict, key: str):
        self.cfg = cfg
        set_font_scale(cfg.get("font_scale", 1.0))
        self.key = key
        self.root = tk.Tk()
        self.root.withdraw()
        setup_named_fonts()
        self.root.title(APP_NAME)
        self.q: queue.Queue = queue.Queue()
        self.win: ResultWindow | None = None
        self.overlay: CaptureOverlay | None = None
        self.askbar: "AskBar | None" = None
        self._pool: "CaptureOverlay | None" = None
        self.client = DeepSeekClient(key, cfg["api_base"], cfg["model"], int(cfg["max_tokens"]))
        self.stats = Stats()
        self._unlock(self.stats.check())
        self.initial_prompt = cfg["prompt"]
        self._hotkeys: HotkeyThread | None = None
        self._thumb_cache = None
        self._closing = False
        self._capturing = False
        self._clip_seen = ""
        self.root.report_callback_exception = self._tk_error

        self._start_hotkeys()
        self._start_signals()
        # 托盘稍后启动、遮罩稍后预热：先让快捷键和消息循环尽快就绪
        self.root.after(120, self._start_tray)
        try:
            self._pool = CaptureOverlay(self.root)
            if cfg.get("overlay_prewarm", True):
                self.root.after(400, self._prewarm_pool)
        except Exception:
            log(traceback.format_exc())
            self._pool = None
        self.root.after(30, self._poll)

    # ---------- 启动 ----------
    def _prewarm_pool(self) -> None:
        """延后预热遮罩；如果这期间已经进入截图，就不去碰正在用的遮罩。"""
        try:
            if (self._pool is not None and not self._closing
                    and self.overlay is None and not self._capturing):
                self._pool.prewarm()
        except Exception:
            log("遮罩预热失败：\n" + traceback.format_exc())

    def _tk_error(self, exc, val, tb) -> None:
        """Tk 回调里的异常默认写 stderr，pythonw 下会丢，这里落到日志。"""
        log("界面回调异常:\n" + "".join(traceback.format_exception(exc, val, tb)))

    def _start_hotkeys(self) -> None:
        """注册快捷键；被别的软件占用时自动退到备选组合。"""
        bindings = []
        self.hotkey_map: dict[str, str] = {}
        self.role_by_id: dict[int, str] = {}
        hid = 1
        for role, cfg_key, fallbacks in (
            ("capture", "hotkey", HOTKEY_FALLBACKS["capture"]),
            ("fullscreen", "fullscreen_hotkey", HOTKEY_FALLBACKS["fullscreen"]),
            ("attach", "attach_hotkey", HOTKEY_FALLBACKS["attach"]),
            ("save", "save_hotkey", HOTKEY_FALLBACKS["save"]),
            ("quit", "quit_hotkey", HOTKEY_FALLBACKS["quit"]),
        ):
            wanted = str(self.cfg.get(cfg_key) or DEFAULTS[cfg_key])
            candidates = [wanted] + [c for c in fallbacks if c != wanted]
            chosen = None
            for spec in candidates:
                try:
                    mods, vk = parse_hotkey(spec)
                except ValueError as e:
                    log(f"{cfg_key} 解析失败（{spec}）：{e}")
                    continue
                # 先试注册一次，确认没被占用
                if USER32.RegisterHotKey(None, 90 + hid, mods | MOD_NOREPEAT, vk):
                    USER32.UnregisterHotKey(None, 90 + hid)
                    chosen = (mods, vk, spec)
                    break
                log(f"快捷键 {spec} 已被占用（错误 {ctypes.get_last_error()}），尝试下一个")
            if chosen is None:
                log(f"{role} 角色没有可用的快捷键")
                continue
            mods, vk, spec = chosen
            bindings.append((hid, mods, vk, spec))
            self.hotkey_map[role] = spec
            self.role_by_id[hid] = role
            hid += 1

        old = getattr(self, "_hotkeys", None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
            time.sleep(0.12)
        self._hotkeys = HotkeyThread(bindings, self.q)
        self._hotkeys.start()
        self._sync_tray_state()
        log(f"实际快捷键: {self.hotkey_map}")
        if self.hotkey_map.get("capture") and self.hotkey_map["capture"] != self.cfg.get("hotkey"):
            self.q.put(("hotkey_fallback", self.hotkey_map["capture"]))

    def _start_tray(self) -> None:
        tip = f"{APP_NAME} · {str(self.hotkey_map.get('capture', '')).upper()} 框选"
        try:
            self._tray = TrayIcon(tip, lambda cmd: self.q.put(("tray", cmd)))
            self._sync_tray_state()
        except Exception:
            log("托盘初始化失败：\n" + traceback.format_exc())
            self._tray = None
        self.root.after(5000, self._hk_watch)

    def toggle_theme(self) -> None:
        """托盘菜单用：切换深浅主题（回答生成中先不切，避免中断）。"""
        win = getattr(self, "win", None)
        try:
            busy = bool(win is not None and alive(win) and getattr(win, "busy", False))
        except Exception:
            busy = False
        if busy:
            self.toast("正在生成回答，等结束再切换主题")
            return
        dark = not bool(theme.DARK)
        self.cfg["theme"] = "dark" if dark else "light"
        try:
            save_config(self.cfg)
        except Exception:
            pass
        self.apply_theme_live(dark)

    def _sync_tray_state(self) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        try:
            tray.capture_key = self.hotkey_map.get("capture", "")
            tray.is_dark = bool(theme.DARK)
            tray.startup_on = bool(startup_enabled())
        except Exception:
            pass

    def apply_theme_live(self, dark: bool) -> None:
        """切换主题：结果窗口带着内容重建；设置/历史等临时窗口也全部重建。"""
        try:
            set_theme(dark)
        except Exception:
            log("切换主题失败：\n" + traceback.format_exc())
            return

        def _descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from _descendants(child)

        # 设置/历史/成就等窗口不一定挂在 root 下：从结果窗的齿轮打开时
        # 它们挂在 ResultWindow 下面，结果窗销毁时会一起消失，所以先全部找出来。
        kinds = (SettingsWindow, AchievementsWindow, HistoryWindow,
                 PresetWindow, HotkeyWindow, LongShotPreview)
        wanted = []
        for w in list(_descendants(self.root)):
            try:
                if any(isinstance(w, cls) for cls in kinds):
                    wanted.append(w)
            except Exception:
                continue
        settings_pos = None
        settings_page = "acct"
        for w in wanted:
            if isinstance(w, SettingsWindow):
                try:
                    settings_pos = (w.winfo_x(), w.winfo_y())
                except Exception:
                    pass
                settings_page = getattr(w, "_current_page", "acct") or "acct"
                break
        for w in wanted:
            try:
                w.destroy()
            except Exception:
                pass

        win = getattr(self, "win", None)
        if win is not None and alive(win):
            try:
                state = {
                    "image": getattr(win, "image", None),
                    "bbox": getattr(win, "bbox", None),
                    "doc": getattr(win, "doc", ""),
                    "geo": (win.winfo_x(), win.winfo_y(),
                            win.winfo_width(), win.winfo_height()),
                    # 对话状态：切主题不能丢上下文，也不能重新发一次请求
                    "messages": [dict(m) for m in (getattr(win, "messages", []) or [])],
                    "pending": list(getattr(win, "pending", []) or []),
                    "images": list(getattr(win, "images", []) or []),
                    "question": getattr(win, "question", ""),
                    "last_turn": getattr(win, "_last_turn", None),
                    "follow": getattr(win, "_follow", True),
                    "status_text": win.status_lbl.cget("text"),
                    "status_fg": win.status_lbl.cget("fg"),
                    "dot_color": win.status_dot.itemcget(win._dot_item, "fill"),
                    "status_tip": getattr(getattr(win, "_status_tip", None), "text", ""),
                    "retry_shown": bool(getattr(win, "_retry_btn", None)
                                        and win._retry_btn.winfo_manager()),
                    "key_shown": bool(getattr(win, "_key_btn", None)
                                      and win._key_btn.winfo_manager()),
                }
                win.close()
                new = None
                if state["image"] is not None:
                    new = ResultWindow(self.root, self, state["image"], self.cfg,
                                       self.client, bbox=state["bbox"],
                                       question=state["question"], auto_start=False)
                    self.win = new
                    gx, gy, gw, gh = state["geo"]
                    if gw > 200 and gh > 200:
                        new.geometry(f"{gw}x{gh}+{gx}+{gy}")
                    new.messages = state["messages"]
                    new.images = state["images"] or [new.image]
                    new.pending = state["pending"]
                    new.question = state["question"]
                    new._last_turn = state["last_turn"]
                    new._follow = state["follow"]
                    new.busy = False
                    new.doc = state["doc"]
                    if state["doc"]:
                        new.view.use_cards = True
                        new.view.render(new.doc)
                    new._render_thumbs()
                    new._set_pending_state()
                    new._stop_visual()
                    # 重建后默认文案是"正在分析"，这里还原真实状态，别再假装在分析
                    try:
                        new.status_lbl.configure(text=state["status_text"],
                                                 fg=state["status_fg"])
                        new.status_dot.itemconfigure(new._dot_item,
                                                     fill=state["dot_color"])
                        if state["status_tip"]:
                            new._status_tip.text = state["status_tip"]
                    except Exception:
                        log(traceback.format_exc())
                    try:
                        if state["key_shown"]:
                            new._key_btn.place(relx=1.0, x=-S(96), y=S(52),
                                               anchor="ne")
                            new._key_btn.lift()
                        elif state["retry_shown"]:
                            new._retry_btn.place(relx=1.0, x=-S(96), y=S(52),
                                                 anchor="ne")
                            new._retry_btn.lift()
                    except Exception:
                        pass
            except Exception:
                log("重建结果窗口失败：\n" + traceback.format_exc())

        # 重建临时窗口（放在结果窗之后，保证它们显示在最前面）
        rebuilt = []
        for w in wanted:
            if isinstance(w, LongShotPreview):
                continue                      # 预览窗直接关掉，和以前一样
            try:
                if isinstance(w, SettingsWindow):
                    nw = SettingsWindow(self.root, self)
                    try:
                        nw._show_page(settings_page)
                        if settings_pos is not None:
                            self.root.update_idletasks()
                            nw.geometry(f"+{settings_pos[0]}+{settings_pos[1]}")
                    except Exception:
                        pass
                elif isinstance(w, AchievementsWindow):
                    nw = AchievementsWindow(self.root, self)
                elif isinstance(w, HistoryWindow):
                    nw = HistoryWindow(self.root, self)
                elif isinstance(w, PresetWindow):
                    nw = PresetWindow(self.root, self)
                elif isinstance(w, HotkeyWindow):
                    nw = HotkeyWindow(self.root, self)
                else:
                    continue
                rebuilt.append(nw)
            except Exception:
                log("重建窗口失败：\n" + traceback.format_exc())
        for nw in rebuilt:
            try:
                nw.lift()
            except Exception:
                pass
        try:
            self._sync_tray_state()
        except Exception:
            pass
        self.toast("已切换到" + ("深色" if dark else "浅色") + "主题")

    def rebind_hotkeys(self) -> None:
        """改了快捷键之后重新注册（会先停掉旧线程）。"""
        try:
            self._start_hotkeys()
            self.toast("快捷键已更新：" + ", ".join(self.hotkey_map.values()))
        except Exception:
            log("重挂快捷键失败：\n" + traceback.format_exc())
            self.toast("快捷键更新失败，详见日志")

    def _hk_watch(self) -> None:
        """热键线程挂了就自动重挂，并告诉用户。"""
        try:
            hk = getattr(self, "_hotkeys", None)
            if hk is not None and not hk.is_alive():
                log("检测到热键线程已停止，正在恢复…")
                self._start_hotkeys()
                self.toast("快捷键失灵，已自动恢复")
        except Exception:
            log("热键自检失败：\n" + traceback.format_exc())
        try:
            self.root.after(5000, self._hk_watch)
        except tk.TclError:
            pass

    def _open_settings_any(self) -> None:
        try:
            SettingsWindow(self.root, self)
        except Exception:
            log("打开设置失败：\n" + traceback.format_exc())

    def _open_history_any(self) -> None:
        try:
            HistoryWindow(self.root, self)
        except Exception:
            log("打开历史失败：\n" + traceback.format_exc())

    def _start_signals(self) -> None:
        def watch():
            quit_ev = KERNEL32.CreateEventW(None, True, False, QUIT_EVENT)
            cap_ev = KERNEL32.CreateEventW(None, True, False, CAPTURE_EVENT)
            arr = (wintypes.HANDLE * 2)(quit_ev, cap_ev)
            while True:
                r = KERNEL32.WaitForMultipleObjects(2, arr, False, 0xFFFFFFFF)
                if r == 0:
                    self.q.put(("quit", None))
                    break
                if r == 1:
                    KERNEL32.ResetEvent(cap_ev)
                    self.q.put(("capture", "region"))

        threading.Thread(target=watch, daemon=True).start()

    # ---------- 主循环 ----------
    def _poll(self) -> None:
        if self._closing:
            return
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                payload = item[1] if len(item) > 1 else None
                self._handle(kind, payload)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if not self._closing:
            try:
                self.root.after(30, self._poll)
            except tk.TclError:
                pass

    def _handle(self, kind: str, payload) -> None:
        if kind == "hotkey":
            role = self.role_by_id.get(int(payload), "")
            if role == "capture":
                self.begin_capture(False)
            elif role == "fullscreen":
                self.begin_capture(True)
            elif role == "attach":
                self.begin_capture(False, attach=True)
            elif role == "save":
                self._save_current_image()
            elif role == "quit":
                self.quit()
        elif kind == "capture":
            # payload 是角色名（region/fullscreen/attach），不是 fullscreen 开关
            self.begin_capture(payload == "fullscreen")
        elif kind == "hotkey_fail":
            self.toast(f"快捷键 {payload} 被占用，可在 config.json 修改")
        elif kind == "hotkey_fallback":
            self.toast(f"原快捷键被占用，已改用 {payload}")
        elif kind == "quit":
            self.quit()
        elif kind == "done":
            win, text = payload
            if alive(win):
                win.finish(win._usage)
        elif kind == "error":
            win, msg = payload
            if alive(win):
                win.fail(msg)
        elif kind == "tray":
            cmd = payload
            if cmd == "capture":
                self.begin_capture(False)
            elif cmd == "fullscreen":
                self.begin_capture(True)
            elif cmd == "history":
                self._open_history_any()
            elif cmd == "settings":
                self._open_settings_any()
            elif cmd == "theme":
                self.toggle_theme()
            elif cmd == "startup":
                on = not startup_enabled()
                ok = set_startup(on)
                self._sync_tray_state()
                self.toast(("已开启开机自启" if on else "已关闭开机自启")
                           if ok else "设置开机自启失败，详见 app.log")
            elif cmd == "achievements":
                AchievementsWindow(self.root, self)
            elif cmd == "data":
                try:
                    os.startfile(str(DATA_DIR))
                except OSError as exc:
                    self.toast(str(exc), error=True)
            elif cmd == "restart":
                restart_app(self, __file__)
            elif cmd == "quit":
                self.quit()
        elif kind == "longshot_status":
            hud = getattr(self, "_long_hud", None)
            if hud is not None:
                try:
                    hud.set_text(payload)
                except tk.TclError:
                    pass
        elif kind == "longshot_progress":
            n, h = payload
            hud = getattr(self, "_long_hud", None)
            if hud is not None:
                try:
                    hud.update_progress(n, h)
                except tk.TclError:
                    pass
        elif kind == "longshot_done":
            shot, bbox, attach = payload
            hud = getattr(self, "_long_hud", None)
            if hud is not None:
                try:
                    hud.destroy()
                except tk.TclError:
                    pass
                self._long_hud = None
            if shot is None:
                self.toast("长截图失败：这块区域可能不是可滚动内容", error=True)
                return
            out_bbox = (bbox[0], bbox[1], bbox[0] + max(4, shot.width),
                        bbox[1] + max(4, shot.height))

            def _use(img, box=out_bbox):
                self._on_region_grabbed(box, attach, img)

            def _retry(box):
                self.after(120, lambda: self._start_longshot(box, attach))

            try:
                LongShotPreview(self.root, self, shot, bbox,
                                on_done=_use, on_retry=_retry)
            except Exception:
                log("长截图预览失败：\n" + traceback.format_exc())
                _use(shot)

    # ---------- 截图 ----------
    def begin_capture(self, fullscreen: bool, attach: bool = False) -> None:
        if self.overlay is not None:
            return
        if self.askbar is not None:
            return
        if attach and not alive(self.win):
            attach = False  # 没有会话可引用，退化成普通截图
        self._t_start = time.perf_counter()
        log(f"开始截图 fullscreen={fullscreen} attach={attach}")
        if alive(self.win):
            self.win.withdraw()
        # 只等一帧让被隐藏的窗口从桌面消失，避免截进画面
        if alive(self.win):
            self.root.after(25, lambda: self._grab(fullscreen, attach))
        else:
            self._grab(fullscreen, attach)

    def _grab(self, fullscreen: bool, attach: bool = False) -> None:
        # 截图全程只在内存里流转：不进临时目录、不写磁盘，传完即弃。
        t0 = time.perf_counter()
        if not fullscreen and self.cfg.get("capture_mode", "fast") == "fast":
            # 即时模式：不预抓屏，直接把压暗遮罩显示出来
            if self._pool is None:
                    self._pool = CaptureOverlay(self.root)
            self.overlay = self._pool
            self._pool.show_dim(
                on_done=lambda bbox: self._on_region(None, bbox, attach),
                on_cancel=self._on_cancel,
                on_longshot=lambda bbox: self._start_longshot(bbox, attach),
                hint=("框选要添加的图片　·　双击整屏　·　右键 / Esc 取消" if attach else None),
            )
            log("耗时: 显示遮罩=%.0fms 总计=%.0fms" % (
                (time.perf_counter() - t0) * 1000,
                (time.perf_counter() - self._t_start) * 1000))
            return
        try:
            img = ImageGrab.grab(all_screens=True)
            t1 = time.perf_counter()
            log("耗时: 等待=%.0fms 截图=%.0fms" % (
                (t0 - self._t_start) * 1000, (t1 - t0) * 1000))
        except Exception as e:
            log(traceback.format_exc())
            self.toast(f"截图失败：{e}", error=True)
            return
        if fullscreen:
            self._on_region(img, (0, 0, img.width, img.height), attach)
            return
        t2 = time.perf_counter()
        if self.cfg.get("capture_mode", "fast") == "fast":
            if self._pool is None:
                    self._pool = CaptureOverlay(self.root)
            self.overlay = self._pool
            self._pool.show_dim(
                on_done=lambda bbox: self._on_region(None, bbox, attach),
                on_cancel=self._on_cancel,
                on_longshot=lambda bbox: self._start_longshot(bbox, attach),
                hint=("框选要添加的图片　·　双击整屏　·　右键 / Esc 取消" if attach else None),
            )
            log("耗时: 显示遮罩=%.0fms 总计=%.0fms" % (
                (time.perf_counter() - t2) * 1000,
                (time.perf_counter() - self._t_start) * 1000))
            return
        if self._pool is None:
            self._pool = CaptureOverlay(self.root)
        self.overlay = self._pool
        self._pool.show(
            img,
            on_done=lambda bbox: self._on_region(img, bbox, attach),
            on_cancel=self._on_cancel,
            on_longshot=lambda bbox: self._start_longshot(bbox, attach),
            magnifier=bool(self.cfg.get("magnifier", True)),
            hint=("框选要添加的图片　·　双击整屏　·　右键 / Esc 取消" if attach else None),
        )
        log("耗时: 显示遮罩=%.0fms 总计=%.0fms" % (
            (time.perf_counter() - t2) * 1000,
            (time.perf_counter() - self._t_start) * 1000))

    def _on_cancel(self) -> None:
        self.overlay = None
        if alive(self.win):
            self.win.deiconify()
            self.win.lift()

    def _clip_signature(self, img) -> str:
        try:
            import hashlib
            small = img.convert("RGB").resize((32, 32), Image.LANCZOS)
            return hashlib.md5(small.tobytes()).hexdigest()
        except Exception:
            return ""

    def _mark_clip(self, img) -> None:
        self._clip_seen = self._clip_signature(img)

    def _clip_tick(self) -> None:
        """轮询剪贴板：别的工具复制了图片就自动弹提问条。

        用 GetClipboardSequenceNumber 判断剪贴板有没有变化，
        没变化就直接跳过（不做图像抓取），开销接近 0。
        """
        try:
            if (self.cfg.get("clipboard_watch", True)
                    and self.askbar is None and self.overlay is None
                    and not self._capturing and not self._closing):
                try:
                    seq = int(USER32.GetClipboardSequenceNumber())
                except Exception:
                    seq = 0
                if seq and seq == getattr(self, "_clip_seq", 0):
                    return
                try:
                    data = ImageGrab.grabclipboard()
                except OSError:
                    # Clipboard may be temporarily locked by the copying application.
                    return
                except Exception:
                    data = None
                self._clip_seq = seq
                img = None
                if isinstance(data, Image.Image):
                    img = data
                elif isinstance(data, (list, tuple)) and data:
                    for name in data:
                        try:
                            path = str(name)
                            if path.lower().endswith(_IMAGE_EXTS):
                                img = Image.open(path)
                                img.load()
                                break
                        except Exception:
                            continue
                if img is not None and img.width >= 8 and img.height >= 8:
                    sig = self._clip_signature(img)
                    fresh = bool(sig) and sig != getattr(self, "_clip_seen", "")
                    if fresh:
                        self._clip_seen = sig
                        owner = clipboard_owner_exe()
                        ignored = any(o in owner for o in _CLIP_IGNORE_OWNERS)
                        if not ignored:
                            self._open_askbar_from_clip(img)
                elif self.cfg.get("clipboard_text_watch", True):
                    text = clipboard_get_text()
                    if text is None:
                        self._clip_seq = 0
                        return
                    if len(text.strip()) >= 6:
                        import hashlib
                        sig = hashlib.md5(text.encode("utf-8", "ignore")).hexdigest()
                        if sig != getattr(self, "_clip_text_seen", ""):
                            self._clip_text_seen = sig
                            owner = clipboard_owner_exe()
                            ignored = any(o in owner for o in _CLIP_IGNORE_OWNERS
                                          + ("pythonw.exe", "python.exe", "snapask.exe"))
                            if not ignored:
                                self._open_askbar_from_text(text)
        except Exception:
            log("剪贴板监听失败：\n" + traceback.format_exc())
        finally:
            try:
                self.root.after(400, self._clip_tick)
            except tk.TclError:
                pass

    def _open_askbar_from_text(self, text: str) -> None:
        if self.askbar is not None or self.overlay is not None:
            return
        try:
            img = text_to_image(text)
        except Exception:
            log("剪贴板文字转图片失败：\n" + traceback.format_exc())
            return
        self._open_askbar_from_clip(img, source="text")

    def _open_askbar_from_clip(self, img, source: str = "image") -> None:
        if self.askbar is not None or self.overlay is not None:
            return
        saved = (self.cfg.get("win_pos") or {}).get("askbar")
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            px, py = int(saved[0]), int(saved[1])
        else:
            try:
                px, py = self.root.winfo_pointerxy()
            except tk.TclError:
                px, py = 400, 300
        # 用一个很小的框当锚点，让提问条出现在鼠标（也就是刚复制图片）的位置
        pad = S(6)
        bbox = (int(px - pad), int(py - pad), int(px + pad), int(py + pad))
        crop = img
        limit = int(self.cfg.get("image_max_px", 1400) or 1400)
        if max(crop.size) > limit:
            r = limit / max(crop.size)
            crop = crop.resize((int(crop.width * r), int(crop.height * r)),
                               Image.LANCZOS)
        self.askbar = AskBar(
            self.root, crop, bbox,
            on_submit=lambda q: self._open_result(crop, bbox, q),
            on_cancel=self._on_ask_cancel,
            presets=list(self.cfg.get("ask_presets") or DEFAULTS["ask_presets"]),
            default_question=str(self.cfg.get("prompt") or DEFAULTS["prompt"]),
            client=self.client,
            on_explain=lambda q: self._open_result(crop, bbox, q),
            target=str(self.cfg.get("translate_target") or "自动"),
            on_target=self._save_translate_target,
            on_recapture=self._on_recapture,
            persona=str(self.cfg.get("persona") or "正经"),
            on_persona=self._save_persona,
            on_event=self._stats_event,
            persona_names=list((self.cfg.get("personas") or {}).keys()),
                cfg=self.cfg,
                anchor_center=True,
        )
        self.toast("已接管剪贴板文字" if source == "text"
                   else "已从剪贴板粘贴图片")

    def _start_longshot(self, bbox, attach: bool = False) -> None:
        """框选界面按 Ctrl+Shift+L：带悬浮控制条的长截图。"""
        self.overlay = None
        frames = int(self.cfg.get("longshot_max", 8) or 8)
        self._long_cancel = threading.Event()
        self._long_result = {}
        self._long_done = threading.Event()

        try:
            self._long_hud = ScrollHUD(
                self.root, bbox,
                on_stop=lambda: self._long_cancel.set(),
                on_done=lambda: self._long_cancel.set())
        except Exception:
            self._long_hud = None
            log("长截图控制条创建失败：\n" + traceback.format_exc())

        def work():
            try:
                shot = scroll_capture(
                    bbox, max_frames=frames, cancel=self._long_cancel,
                    on_progress=lambda n, h: self.q.put(("longshot_progress",
                                                         (n, h))),
                    on_status=lambda s: self.q.put(("longshot_status", s)))
                self._long_result["shot"] = shot
            except Exception:
                log(traceback.format_exc())
                self._long_result["shot"] = None
            finally:
                self._long_done.set()
                self.q.put(("longshot_done", (self._long_result.get("shot"),
                                              bbox, attach)))

        threading.Thread(target=work, daemon=True).start()

    def _on_region(self, img, bbox, attach: bool = False) -> None:
        self.overlay = None
        if img is None:
            # 即时模式：遮罩已收起，等一帧再按选区抓图
            self.root.after(30, lambda: self._on_region_grabbed(bbox, attach))
            return
        self._on_region_grabbed(bbox, attach, img)

    def _on_region_grabbed(self, bbox, attach, img=None) -> None:
        x1, y1, x2, y2 = bbox
        if img is None:
            try:
                crop = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
            except Exception:
                log(traceback.format_exc())
                self._on_cancel()
                return
        else:
            crop = img.crop((x1, y1, x2, y2))
        log(f"选区 {bbox} -> {crop.size}")
        if crop.width < 4 or crop.height < 4:
            self._on_cancel()
            return
        if self.cfg.get("copy_image", True):
            try:
                copy_image_to_clipboard(crop)
                self._mark_clip(crop)
            except Exception:
                log(traceback.format_exc())

        if attach and alive(self.win):
            self.win.attach(crop)
            return

        self._stats_event("captures")      # 框选成功就计数，不管要不要先弹提问条
        try:
            self._last_shot = crop.copy()
        except Exception:
            pass
        if self.cfg.get("ask_before_analyze", True):
            self.askbar = AskBar(
                self.root, crop, bbox,
                on_submit=lambda q: self._open_result(crop, bbox, q),
                on_cancel=self._on_ask_cancel,
                presets=list(self.cfg.get("ask_presets") or DEFAULTS["ask_presets"]),
                default_question=str(self.cfg.get("prompt") or DEFAULTS["prompt"]),
                client=self.client,
                on_explain=lambda q: self._open_result(crop, bbox, q),
                target=str(self.cfg.get("translate_target") or "自动"),
                on_target=self._save_translate_target,
                on_recapture=self._on_recapture,
                persona=str(self.cfg.get("persona") or "正经"),
                on_persona=self._save_persona,
                on_event=self._stats_event,
                persona_names=list((self.cfg.get("personas") or {}).keys()),
                cfg=self.cfg,
            )
            return
        # 超大截图先缩小，减少上行体积（模型侧本来也会缩到 ~1300px）
        limit = int(self.cfg.get("image_max_px", 1400) or 1400)
        if max(crop.size) > limit:
            r = limit / max(crop.size)
            crop = crop.resize((int(crop.width * r), int(crop.height * r)), Image.LANCZOS)

        if not self.key:
            self._need_key()
            return
        self._open_result(crop, bbox, None)

    def _unlock(self, items) -> None:
        for msg in items or []:
            self.toast(msg, 3600)
        if items:
            self._refresh_achievement_ui()

    def _refresh_achievement_ui(self) -> None:
        """解锁后刷新已打开的界面上的成就数字。"""
        try:
            stats = getattr(self, "stats", None)
            n = len((stats.data.get("unlocked") or []) if stats else [])
            total = len(ACHIEVEMENTS)
            if getattr(self, "win", None) is not None and alive(self.win):
                self.win._refresh_achv_chip()
            for w in list(self.root.winfo_children()):
                if isinstance(w, SettingsWindow):
                    w._refresh_achievements()
                elif isinstance(w, AchievementsWindow):
                    w.refresh()
        except Exception:
            log("刷新成就界面失败：\n" + traceback.format_exc())

    def _stats_event(self, key: str) -> None:
        try:
            self._unlock(self.stats.bump(key))
        except Exception:
            log(traceback.format_exc())

    def _save_current_image(self) -> None:
        """快捷键：把当前结果窗口的原图（或最近一次截图）存到桌面。"""
        img = None
        win = getattr(self, "win", None)
        try:
            if win is not None and alive(win):
                img = getattr(win, "image", None)
        except Exception:
            img = None
        if img is None:
            img = getattr(self, "_last_shot", None)
        if img is None:
            self.toast("还没有截图可以保存")
            return
        try:
            out = desktop_dir() / f"截问截图_{time.strftime('%Y%m%d_%H%M%S')}.png"
            img.save(out)
            self.toast(f"已保存截图 {out.name}")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.toast(f"保存截图失败：{exc}")

    def _save_persona(self, name: str) -> None:
        if self.cfg.get("persona") != name:
            self.cfg["persona"] = name
            save_config(self.cfg)

    def _save_translate_target(self, name: str) -> None:
        if self.cfg.get("translate_target") != name:
            self.cfg["translate_target"] = name
            save_config(self.cfg)

    def _open_result(self, crop, bbox, question) -> None:
        self.askbar = None
        if alive(self.win):
            self.win.close()
        self.win = ResultWindow(self.root, self, crop, self.cfg, self.client,
                                bbox=bbox, question=question)

    def _on_recapture(self) -> None:
        self.askbar = None
        self.root.after(80, lambda: self.begin_capture(False))

    def _on_ask_cancel(self) -> None:
        self.askbar = None
        self._on_cancel()

    def _ask_api_key(self) -> bool:
        """弹一个输入框让用户粘贴 API Key，保存后立即可用。"""
        try:
            val = TextPrompt.ask(self.root, "DeepSeek API Key",
                                 "粘贴以 sk- 开头的 Key…")
        except Exception:
            log("输入 Key 失败：\n" + traceback.format_exc())
            return False
        val = (val or "").strip()
        if not val:
            return False
        self.cfg["api_key"] = val
        save_config(self.cfg)
        try:
            self.client.key = val
        except Exception:
            self.client = DeepSeekClient(val, self.cfg["api_base"],
                                         self.cfg["model"],
                                         int(self.cfg["max_tokens"]))
        self.key = val
        self.toast("API Key 已保存")
        return True

    def _use_ollama(self, quiet: bool = False) -> bool:
        """切到本地 ollama；不可用返回 False。"""
        base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
        if not ollama_available(base):
            return False
        model = str(self.cfg.get("ollama_model") or "qwen2.5vl:7b")
        self.client = OllamaClient(base, model)
        self.key = "local"
        if not quiet:
            self.toast(f"已切换到本地模型 {model}")
        log(f"使用本地模型：{model} @ {base}")
        return True

    def _need_key(self) -> None:
        if self.cfg.get("ollama_fallback", True) and self._use_ollama():
            return
        if self._ask_api_key():
            return
        box = tk.Toplevel(self.root)
        box.title(APP_NAME)
        box.configure(bg=C["bg"])
        box.attributes("-topmost", True)
        tk.Label(box, text="还没找到 DeepSeek API Key", bg=C["bg"], fg=C["text"],
                 font=(FONT_UI, -16, "bold")).pack(padx=28, pady=(24, 8))
        tk.Label(box, text=f"请编辑 {CONFIG_PATH.name} 里的 api_key 字段，\n"
                           "或设置环境变量 DEEPSEEK_API_KEY，然后重启本程序。",
                 bg=C["bg"], fg=C["dim"], font=(FONT_UI, -13), justify="left").pack(padx=28, pady=(0, 18))
        tk.Button(box, text="打开配置文件夹", command=lambda: os.startfile(BASE_DIR),
                  relief="flat", bg=C["panel2"], fg=C["text"]).pack(pady=(0, 22))

    # ---------- 杂项 ----------
    def toast(self, text: str, ms: int = 2400, error: bool = False) -> None:
        try:
            t = tk.Toplevel(self.root)
            t.overrideredirect(True)
            t.attributes("-topmost", True)
            f = tk.Frame(t, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
            f.pack()
            tk.Label(f, text=("⚠️  " if error else "") + text, bg=C["panel"],
                     fg=C["err"] if error else C["text"],
                     font=(FONT_UI, -14), padx=18, pady=10).pack()
            t.update_idletasks()
            w, h = t.winfo_width(), t.winfo_height()
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            t.geometry(f"+{sw - w - 28}+{sh - h - 96}")
            t.after(ms, t.destroy)
        except tk.TclError:
            pass

    def quit(self) -> None:
        try:
            if getattr(self, "_tray", None) is not None:
                self._tray.destroy()
        except Exception:
            pass
        if self._closing:
            return
        self._closing = True
        if self._hotkeys:
            self._hotkeys.stop()
        try:
            stop_speaking()
        except Exception:
            pass
        for w in (self.win, self.overlay, self._pool):
            try:
                if w is not None:
                    w.destroy()
            except tk.TclError:
                pass
        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        try:
            self.root.after(1500, self._clip_tick)
        except tk.TclError:
            pass
        self.root.mainloop()


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def _selftest() -> int:
    """以 __main__ 方式自检：创建关键窗口后立即销毁，返回 0 表示全部通过。"""
    root = None
    fails = []
    try:
        enable_dpi_awareness()
        root = tk.Tk()
        root.withdraw()
        setup_named_fonts()
        cfg = load_config()
        set_theme(str(cfg.get("theme") or "light") == "dark")

        class _C:
            model = "deepseek-flash"

            def chat_stream(self, *a, **k):
                return "", {}

        class _A:
            def __init__(self):
                self.cfg = cfg
                self.root = root
                self.key = "sk-selftest"
                self.q = queue.Queue()
                self.stats = Stats()
                self.initial_prompt = "test"
                self.win = None
                self.client = _C()
                self.askbar = None
                self.overlay = None

            def toast(self, *a, **k):
                pass

            def _stats_event(self, *a, **k):
                pass

            def rebind_hotkeys(self):
                pass

        app = _A()
        for name in ("SettingsWindow", "AchievementsWindow", "HistoryWindow",
                     "HotkeyWindow", "PresetWindow"):
            try:
                cls = globals()[name]
                w = cls(root, app)
                root.update()
                w.destroy()
                root.update()
                print(f"OK   {name}")
            except Exception as exc:  # noqa: BLE001
                fails.append(name)
                print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        try:
            bar = AskBar(root, Image.new("RGB", (200, 120), "#dde"),
                         (200, 200, 700, 420), on_submit=lambda q: None,
                         on_cancel=lambda: None, presets=[], client=_C(),
                         cfg=dict(cfg))
            root.update()
            bar._cancel()
            root.update()
            print("OK   AskBar")
        except Exception as exc:  # noqa: BLE001
            fails.append("AskBar")
            print(f"FAIL AskBar: {type(exc).__name__}: {exc}")
        print("SELFTEST:", "PASS" if not fails else f"FAIL {fails}")
        return 0 if not fails else 1
    except Exception:
        print("SELFTEST: CRASH\n" + traceback.format_exc())
        return 1
    finally:
        try:
            if root is not None:
                root.destroy()
        except Exception:
            pass


def main() -> int:
    enable_dpi_awareness()
    args = set(sys.argv[1:])

    if "--selftest" in args:
        return _selftest()

    if "--capture" in args:
        if acquire_instance():
            print("没有正在运行的实例。")
            return 1
        signal_event(CAPTURE_EVENT)
        return 0

    if "--quit" in args:
        if acquire_instance():
            print("没有正在运行的实例。")
            return 1
        signal_event(QUIT_EVENT)
        return 0

    if "--restart" in args:
        if not acquire_after_restart():
            return 1
    elif not acquire_instance():
        # 已有实例在跑：直接让它开始一次框选，比弹"已经在运行"更有用
        try:
            signal_event(CAPTURE_EVENT)
        except Exception:
            pass
        try:
            print(f"{APP_NAME} 已在运行，已唤起截图。")
        except Exception:
            pass
        return 0

    try:
        _missing = [n for n in ("HistoryWindow", "AchievementsWindow",
                                "HotkeyWindow", "PresetWindow")
                    if n not in globals()]
        log("窗口类检查: " + ("OK" if not _missing else f"缺失 {_missing}"))
    except Exception:
        pass

    cfg = load_config()
    try:
        set_theme(str(cfg.get("theme") or "light") == "dark")
    except Exception:
        log(traceback.format_exc())
    key = resolve_api_key(cfg)
    if not key:
        log("未找到 API Key")
    app = App(cfg, key)
    try:
        app.run()
    except KeyboardInterrupt:
        app.quit()
    return 0


# --------------------------------------------------------------------------
# 独立窗口类（历史 / 成就 / 快捷键 / 预设）已搬到 snapask/windows.py
# --------------------------------------------------------------------------
try:
    from snapask import windows as _win_mod

    _win_mod.install(globals())
    HistoryWindow = _win_mod.HistoryWindow
    AchievementsWindow = _win_mod.AchievementsWindow
    HotkeyWindow = _win_mod.HotkeyWindow
    PresetWindow = _win_mod.PresetWindow
except Exception:  # 拆包失败也不该拦住程序启动
    log("加载 snapask.windows 失败：\n" + traceback.format_exc())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        log(traceback.format_exc())
        try:
            ctypes.windll.user32.MessageBoxW(None, traceback.format_exc()[-800:], APP_NAME + " 崩溃", 0x10)
        except Exception:
            pass
        raise
