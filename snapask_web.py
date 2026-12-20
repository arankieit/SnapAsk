"""截问 SnapAsk · Web UI 版（pywebview / WebView2）

- 界面全部由 webui/app 下的 HTML/CSS/JS 绘制
- API 客户端、统计、历史、配置、热键、托盘等仍复用现有后端
- 截图全程在内存中流转

运行：
    python snapask_web.py
开发时可加 --window settings,history,achievements,capture 打开指定窗口。
"""
from __future__ import annotations

import base64
import csv
import ctypes
import hashlib
import io
import json
import math
import queue
import re
import sys
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

import webview
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageGrab

import ask_screen as core
import snapask_web_core as wc
from snapask.achievements import achievement_progress

APP_VERSION = core.APP_VERSION
APP_NAME = core.APP_NAME
RES_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UI_DIR = RES_ROOT / "webui" / "app"

T_RESULT = APP_NAME
T_OVERLAY = "截问 SnapAsk · 框选"
T_ASKBAR = "截问 SnapAsk · 提问"
T_ASKBAR_PREVIEW = "截问 SnapAsk · 截图预览"
T_ASKBAR_MENU = "截问 SnapAsk · 菜单"
T_SETTINGS = "截问 SnapAsk · 设置"
T_HISTORY = "截问 SnapAsk · 对话历史"
T_ACHV = "截问 SnapAsk · 成就"
T_PIN = "截问 SnapAsk · 贴图"
T_ANNOTATE = "截问 SnapAsk · 标注"
T_LONG = "截问 SnapAsk · 长截图"
T_LONG_PREVIEW = "截问 SnapAsk · 长截图预览"
T_TOAST = "截问 SnapAsk · 提示"

ASKBAR_CSS_W = 760
ASKBAR_CSS_H = 150
TARGETS = ["自动", "中文", "English", "日本語", "한국어", "Français", "Deutsch", "Español", "Русский"]
IMAGE_EXTS = tuple(getattr(core, "_IMAGE_EXTS", (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")))
CLIP_IGNORE = tuple(getattr(core, "_CLIP_IGNORE_OWNERS", ())) + (
    "pythonw.exe", "python.exe", "snapask.exe", "snapask_web.exe")

# Win32 helpers (own handles so we don't depend on ask_screen's prototype setup)
U = ctypes.WinDLL("user32", use_last_error=True)
K = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    DWM = ctypes.WinDLL("dwmapi", use_last_error=True)
    DWM.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                          ctypes.c_void_p, wintypes.DWORD]
    DWM.DwmSetWindowAttribute.restype = ctypes.c_long
except Exception:
    DWM = None
U.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
U.FindWindowW.restype = wintypes.HWND
U.IsWindow.argtypes = [wintypes.HWND]
U.IsWindow.restype = wintypes.BOOL
U.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
U.GetWindowRect.restype = wintypes.BOOL
U.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
U.ClientToScreen.restype = wintypes.BOOL
try:
    U.GetSystemMetrics.argtypes = [ctypes.c_int]
    U.GetSystemMetrics.restype = ctypes.c_int
except Exception:
    pass
try:
    U.IsZoomed.argtypes = [wintypes.HWND]
    U.IsZoomed.restype = wintypes.BOOL
except Exception:
    pass
U.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, ctypes.c_uint]
U.SetWindowPos.restype = wintypes.BOOL
U.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
U.ShowWindow.restype = wintypes.BOOL
U.SetForegroundWindow.argtypes = [wintypes.HWND]
U.SetForegroundWindow.restype = wintypes.BOOL
U.GetForegroundWindow.argtypes = []
U.GetForegroundWindow.restype = wintypes.HWND
U.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
U.GetWindowThreadProcessId.restype = wintypes.DWORD
U.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
U.AttachThreadInput.restype = wintypes.BOOL
U.BringWindowToTop.argtypes = [wintypes.HWND]
U.BringWindowToTop.restype = wintypes.BOOL
U.SetFocus.argtypes = [wintypes.HWND]
U.SetFocus.restype = wintypes.HWND
K.GetCurrentThreadId.argtypes = []
K.GetCurrentThreadId.restype = wintypes.DWORD
U.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
U.GetCursorPos.restype = wintypes.BOOL
U.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
U.GetWindowLongW.restype = ctypes.c_long
U.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
U.SetWindowLongW.restype = ctypes.c_long
try:
    U.GetDpiForWindow.argtypes = [wintypes.HWND]
    U.GetDpiForWindow.restype = wintypes.UINT
except Exception:
    pass
try:
    U.GetDpiForSystem.argtypes = []
    U.GetDpiForSystem.restype = wintypes.UINT
except Exception:
    pass

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
GWL_STYLE = -16
WS_THICKFRAME = 0x00040000
WS_MAXIMIZEBOX = 0x00010000
WS_MINIMIZEBOX = 0x00020000
WS_CAPTION = 0x00C00000
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_COLOR_NONE = 0xFFFFFFFE
HWND_TOPMOST = wintypes.HWND(-1)


def _hwnd(title: str):
    try:
        return U.FindWindowW(None, title)
    except Exception:
        return 0


def _rect(hwnd):
    r = wintypes.RECT()
    if not U.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right, r.bottom


def _dpi_scale(hwnd) -> float:
    try:
        dpi = U.GetDpiForWindow(hwnd)
        if dpi:
            return dpi / 96.0
    except Exception:
        pass
    try:
        return float(core.theme.SCALE)
    except Exception:
        return 1.0


def _system_scale() -> float:
    try:
        dpi = U.GetDpiForSystem()
        if dpi:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _mark_tool_window(hwnd):
    try:
        ex = U.GetWindowLongW(hwnd, -20)
        ex = (ex & ~0x00040000) | 0x00000080
        U.SetWindowLongW(hwnd, -20, ex)
        U.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                       SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        pass


def _allow_popup_activation(hwnd):
    try:
        ex = U.GetWindowLongW(hwnd, -20) & 0xFFFFFFFF
        U.SetWindowLongW(hwnd, -20, ex & ~0x08000000)
        U.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0037)
    except Exception:
        pass


def _virtual_screen_rect():
    try:
        x = int(U.GetSystemMetrics(76))
        y = int(U.GetSystemMetrics(77))
        w = int(U.GetSystemMetrics(78))
        h = int(U.GetSystemMetrics(79))
    except Exception:
        x = y = w = h = 0
    if w <= 0:
        w = int(U.GetSystemMetrics(0) or 0) or 1280
    if h <= 0:
        h = int(U.GetSystemMetrics(1) or 0) or 720
    return x, y, w, h


def _colorref(color):
    try:
        text = str(color or "").strip().lstrip("#")
        if len(text) != 6:
            return 0x00FFFFFF
        r = int(text[0:2], 16)
        g = int(text[2:4], 16)
        b = int(text[4:6], 16)
        return r | (g << 8) | (b << 16)
    except Exception:
        return 0x00FFFFFF


def _set_window_frame_colors(hwnd, background=None):
    """让 Windows 原生可调边框跟随自绘窗口的深浅主题。"""
    if not hwnd or not U.IsWindow(hwnd) or DWM is None:
        return
    try:
        border = ctypes.c_uint(DWMWA_COLOR_NONE)
        DWM.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR,
                                  ctypes.byref(border), ctypes.sizeof(border))
        if background:
            caption = ctypes.c_uint(_colorref(background))
            DWM.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR,
                                      ctypes.byref(caption), ctypes.sizeof(caption))
    except Exception:
        pass


def _enable_resizable_frame(hwnd, background=None):
    """pywebview 的无边框窗口会丢掉可调边框。

    保留自绘标题栏的同时，把系统尺寸边框加回来，让鼠标可以拖边缘缩放。
    """
    try:
        if not hwnd or not U.IsWindow(hwnd):
            return
        style = U.GetWindowLongW(hwnd, GWL_STYLE)
        wanted = (style | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX) & ~WS_CAPTION
        style_changed = wanted != style
        if style_changed:
            U.SetWindowLongW(hwnd, GWL_STYLE, wanted)
        _set_window_frame_colors(hwnd, background)
        if style_changed or background:
            U.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        pass


def _place(hwnd, x, y, w=None, h=None, topmost=False, show=False):
    if not hwnd:
        return False
    try:
        flags = SWP_NOACTIVATE | SWP_FRAMECHANGED
        if w is None or h is None:
            flags |= SWP_NOSIZE
        if not show:
            flags |= SWP_NOZORDER
        after = HWND_TOPMOST if topmost else wintypes.HWND(0)
        if w is None or h is None:
            U.SetWindowPos(hwnd, after if topmost else wintypes.HWND(0), x, y, 0, 0, flags)
        else:
            U.SetWindowPos(hwnd, after if topmost else wintypes.HWND(0), x, y, int(w), int(h), flags)
        if show:
            U.ShowWindow(hwnd, 5)
        return True
    except Exception:
        return False


def _bring_front(hwnd):
    try:
        if not hwnd:
            return
        fg = U.GetForegroundWindow()
        if fg == hwnd:
            U.ShowWindow(hwnd, 5)
            return
        cur = K.GetCurrentThreadId()
        tgt = U.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if tgt and tgt != cur:
            attached = bool(U.AttachThreadInput(cur, tgt, True))
        try:
            U.ShowWindow(hwnd, 5)
            U.BringWindowToTop(hwnd)
            U.SetForegroundWindow(hwnd)
            U.SetFocus(hwnd)
        finally:
            if attached:
                U.AttachThreadInput(cur, tgt, False)
    except Exception:
        pass


def _default_audio():
    pass


def _web_startup_command() -> str:
    """开机自启命令要指向 Web UI 入口，而不是旧的 Tk 入口。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    py = sys.executable
    pyw = py.replace("python.exe", "pythonw.exe")
    if Path(pyw).exists():
        py = pyw
    return f'"{py}" "{Path(__file__).resolve()}"'


def _set_web_startup(on: bool) -> bool:
    try:
        import winreg
        run_key = getattr(core, "RUN_KEY", r"Software\Microsoft\Windows\CurrentVersion\Run")
        name = getattr(core, "STARTUP_NAME", "SnapAsk")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run_key, 0,
                                winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, _web_startup_command())
            else:
                try:
                    winreg.DeleteValue(k, name)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        core.log("设置开机自启失败：\n" + traceback.format_exc())
        return False


class App:
    def __init__(self, cfg: dict, key: str, debug: bool = False, dev_window: str = ""):
        self.cfg = cfg
        self.key = key
        self.debug = debug
        self.dev_window = dev_window
        self.initial_prompt = str(cfg.get("prompt") or core.DEFAULTS["prompt"])
        try:
            self.client = core.DeepSeekClient(key, cfg["api_base"], cfg["model"],
                                              int(cfg.get("max_tokens", 2000)))
        except Exception:
            self.client = core.DeepSeekClient(key, "https://api.deepseek.com",
                                              "deepseek-flash", 2000)
        self.stats = core.Stats()
        self.q: queue.Queue = queue.Queue()
        self.closing = False
        self._lock = threading.RLock()
        self._history_lock = threading.RLock()
        self._deleted_record = None
        self._control_lock = threading.RLock()
        self._capturing = False
        self._overlay_visible = False
        self._askbar_visible = False
        self._overlay_show_requested = False
        self._askbar_show_requested = False
        self.overlay = None
        self.overlay_page_ready = threading.Event()
        self.overlay_image_loaded = threading.Event()
        self.askbar = None
        self.askbar_preview = None
        self._askbar_preview_geometry = None
        self._askbar_preview_token = 0
        self._askbar_preview_ready = False
        self.askbar_menu = None
        self._askbar_menu_kind = None
        self._askbar_menu_data = None
        self._askbar_menu_geometry = None
        self._askbar_menu_token = 0
        self._askbar_menu_ready = False
        self.askbar_page_ready = threading.Event()
        self.askbar_image_loaded = threading.Event()
        self.annotate_image_loaded = threading.Event()
        self.result = None
        self.result_session: wc.ResultSession | None = None
        self.settings = None
        self.history = None
        self.achievements = None
        self.pins: list = []
        self._pin_counter = 0
        self.annotate = None
        self.longshot = None
        self._askbar_state = None
        self._askbar_css_h = float(ASKBAR_CSS_H)
        self._settings_page = "account"
        self._shot = None
        self._shot_origin = (0, 0)
        self._shot_screen = (0, 0, 1, 1)
        self._capture_attach = False
        self._hidden_result_for_capture = False
        self._hotkeys = None
        self._tray = None
        self.hotkey_map: dict[str, str] = {}
        self.role_by_id: dict[int, str] = {}
        self._clip_seen = ""
        self._clip_text_seen = ""
        self._clip_seq = 0
        self._speaking = False
        self._pending_toasts: list[tuple[str, bool]] = []
        self._annotate_state = None
        self._longshot_state = None
        self._last_shot = None
        self._prewarm_started = False
        self._capture_token = 0
        self._long_hud_visible = False
        self._reload_hotkeys_needed = False
        self._geo_timers: dict[str, threading.Timer] = {}

        # Hidden controller window so pywebview keeps running in the tray.
        self._master = webview.create_window(
            "SnapAskController", html="<html><body></body></html>",
            width=1, height=1, hidden=True, resizable=False, focus=False)

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    def appearance(self):
        return {"theme": str(self.cfg.get("theme") or "light"),
                "scale": float(self.cfg.get("font_scale", 1.0) or 1.0),
                "motion": bool(self.cfg.get("motion", True)),
                "accent": self.cfg.get("accent", "#5275ed"),
                "intensity": self.cfg.get("intensity", 100),
                "tint": self.cfg.get("tint", False)}

    def _bg(self) -> str:
        return "#1b1d21" if self.cfg.get("theme") == "dark" else "#ffffff"

    def log(self, text):
        try:
            core.log(text)
        except Exception:
            pass

    def push(self, ref, fn: str, *args):
        if ref is None:
            return
        try:
            arg_src = ",".join(json.dumps(a, ensure_ascii=False) for a in args)
            ref.win.evaluate_js(f"window.{fn} && window.{fn}({arg_src})")
        except Exception:
            pass

    def push_visible_toasts(self, ref):
        if ref is None:
            return
        for text, error in list(self._pending_toasts):
            self.push(ref, "__uiToast", text, error)
        self._pending_toasts.clear()

    def toast(self, text: str, ms: int = 2400, error: bool = False):
        """优先弹在已打开的窗口里；都没有时排队等第一个窗口。"""
        if not text:
            return
        # 询问条 > 结果窗 > 设置 / 历史 / 成就
        for ref, visible in ((self.askbar, self._askbar_visible),
                             (self.result, self.result is not None),
                             (self.settings, self.settings is not None),
                             (self.history, self.history is not None),
                             (self.achievements, self.achievements is not None)):
            if visible and ref is not None:
                self.push(ref, "__uiToast", text, error)
                return
        self._pending_toasts.append((text, error))
        if len(self._pending_toasts) > 8:
            self._pending_toasts = self._pending_toasts[-8:]

    # ------------------------------------------------------------------
    # 窗口管理
    # ------------------------------------------------------------------
    def _create_window(self, kind, title, page, api_cls, *, width, height, x=None, y=None,
                       hidden=False, frameless=True, on_top=False, resizable=True,
                       min_size=(360, 240), focus=True, background=None,
                       easy_drag=False):
        api = api_cls(self)
        kw = dict(title=title, url=(UI_DIR / page).as_uri(),
                  width=int(width), height=int(height), hidden=bool(hidden),
                  frameless=bool(frameless), easy_drag=bool(easy_drag), on_top=bool(on_top),
                  resizable=bool(resizable), min_size=min_size, focus=bool(focus),
                  text_select=True, js_api=api, background_color=background or self._bg())
        if x is not None:
            kw["x"] = int(x)
        if y is not None:
            kw["y"] = int(y)
        win = webview.create_window(**kw)
        ref = wc.WinRef(kind, title, win, api)
        api._ref = ref
        try:
            win.events.closed += (lambda r=ref: self._on_window_closed(r))
        except Exception:
            pass
        try:
            if kind == "result":
                win.events.moved += (lambda *a: self._schedule_geo_save("result"))
                win.events.resized += (lambda *a: self._schedule_geo_save("result"))
                win.events.closing += (lambda *a: self._save_result_geometry())
            elif kind in ("settings", "history", "achievements"):
                win.events.moved += (lambda *a, k=kind: self._schedule_geo_save(k))
                win.events.closing += (lambda *a, k=kind: self._save_win_pos(k))
        except Exception:
            pass
        if resizable and frameless:
            try:
                win.events.shown += (lambda *a, t=title: self._apply_resizable_frame(t))
                win.events.maximized += (lambda *a, t=title: self._apply_resizable_frame(t))
                win.events.restored += (lambda *a, t=title: self._apply_resizable_frame(t))
            except Exception:
                pass
            self._apply_resizable_frame(title)
        return ref

    def _apply_resizable_frame(self, title, attempt=0):
        try:
            hwnd = _hwnd(title)
            if hwnd:
                _enable_resizable_frame(hwnd, self._bg())
                return
            if attempt < 12:
                timer = threading.Timer(0.08, self._apply_resizable_frame,
                                        args=(title, attempt + 1))
                timer.daemon = True
                timer.start()
        except Exception:
            pass

    def _sync_window_frame_colors(self):
        try:
            background = self._bg()
            for title in (T_RESULT, T_SETTINGS, T_HISTORY, T_ACHV, T_LONG_PREVIEW):
                hwnd = _hwnd(title)
                if hwnd and U.IsWindow(hwnd):
                    _enable_resizable_frame(hwnd, background)
        except Exception:
            pass

    def _on_window_closed(self, ref):
        try:
            ref.closed = True
            kind = ref.kind
            if kind == "result":
                if self.result is ref:
                    sess = self.result_session
                    self.result = None
                    self.result_session = None
                    self._hidden_result_for_capture = False
                    if sess is not None:
                        sess.close()
                self._speaking = False
            elif kind == "overlay":
                if self.overlay is ref:
                    self.overlay = None
                    if self._overlay_visible:
                        self._overlay_visible = False
                        self._restore_result_after_cancel()
                self._overlay_visible = False
            elif kind == "askbar":
                if self.askbar is ref:
                    self.askbar = None
                    self._askbar_visible = False
                    self._askbar_state = None
                    preview = self.askbar_preview
                    self.askbar_preview = None
                    self._askbar_preview_geometry = None
                    self._askbar_preview_ready = False
                    self._askbar_preview_token += 1
                    if preview is not None:
                        self._close_window(preview)
                    self._close_askbar_menu_window()
                    self._restore_result_after_cancel()
            elif kind == "askbar_preview":
                if self.askbar_preview is ref:
                    self.askbar_preview = None
                    self._askbar_preview_geometry = None
                    self._askbar_preview_ready = False
                    self._askbar_preview_token += 1
                    if self.askbar is not None and not self.closing:
                        try:
                            self.push(self.askbar, "__abPreview", False)
                            if self._askbar_visible:
                                self.push(self.askbar, "__abFocus")
                        except Exception:
                            pass
                        if self._askbar_visible:
                            self._bring_front_async(T_ASKBAR, delay=0.05)
            elif kind == "askbar_menu":
                if self.askbar_menu is ref:
                    menu_kind = self._askbar_menu_kind or ""
                    self.askbar_menu = None
                    self._askbar_menu_kind = None
                    self._askbar_menu_data = None
                    self._askbar_menu_geometry = None
                    self._askbar_menu_ready = False
                    self._askbar_menu_token += 1
                    if self.askbar is not None and not self.closing:
                        try:
                            self.push(self.askbar, "__abMenuClosed", menu_kind, "window")
                        except Exception:
                            pass
                        if self._askbar_visible:
                            self._bring_front_async(T_ASKBAR, delay=0.05)
            elif kind == "settings":
                if self.settings is ref:
                    self.settings = None
            elif kind == "history":
                if self.history is ref:
                    self.history = None
            elif kind == "achievements":
                if self.achievements is ref:
                    self.achievements = None
            elif kind == "pin":
                self.pins = [p for p in self.pins if p is not ref]
            elif kind == "annotate":
                if self.annotate is ref:
                    self.annotate = None
                    st = self._annotate_state
                    if st is not None and st.get("ref") is ref:
                        self._annotate_state = None
                        self._finish_annotate(st)
            elif kind == "longshot":
                st = self._longshot_state
                if st and (st.get("hud") is ref or st.get("preview") is ref):
                    try:
                        st["cancel"].set()
                    except Exception:
                        pass
                    self._longshot_state = None
                    for other in (st.get("hud"), st.get("preview")):
                        if other is not None and other is not ref:
                            self._close_window(other)
                    self.longshot = None
                    self._restore_result_after_cancel()
                elif self.longshot is ref:
                    self.longshot = None
        except Exception:
            self.log("窗口关闭清理失败：\n" + traceback.format_exc())

    def _close_window(self, ref):
        if ref is None:
            return
        try:
            ref.win.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 窗口位置 / 尺寸持久化（与旧 Tk 版共用物理像素格式）
    # ------------------------------------------------------------------
    def _schedule_geo_save(self, key: str):
        try:
            old = self._geo_timers.get(key)
            if old is not None:
                old.cancel()
            if key == "result":
                fn = self._save_result_geometry
            else:
                fn = lambda k=key: self._save_win_pos(k)
            timer = threading.Timer(0.9, fn)
            timer.daemon = True
            self._geo_timers[key] = timer
            timer.start()
        except Exception:
            pass

    def _save_result_geometry(self):
        try:
            hwnd = _hwnd(T_RESULT)
            if not hwnd or U.IsZoomed(hwnd):
                return
            rect = _rect(hwnd)
            if not rect:
                return
            x1, y1, x2, y2 = rect
            geo = f"{x2 - x1}x{y2 - y1}+{x1}+{y1}"
            if self.cfg.get("window_geometry") != geo:
                self.cfg["window_geometry"] = geo
                core.save_config(self.cfg)
        except Exception:
            pass

    def _save_win_pos(self, key: str):
        try:
            title = {"settings": T_SETTINGS, "history": T_HISTORY,
                     "achievements": T_ACHV}.get(key)
            if not title:
                return
            hwnd = _hwnd(title)
            if not hwnd:
                return
            rect = _rect(hwnd)
            if not rect:
                return
            pos = [int(rect[0]), int(rect[1])]
            old = dict(self.cfg.get("win_pos") or {})
            if old.get(key) != pos:
                old[key] = pos
                self.cfg["win_pos"] = old
                core.save_config(self.cfg)
        except Exception:
            pass

    def window_closing(self, ref):
        try:
            if ref is None:
                return
            if ref.kind == "result":
                self._save_result_geometry()
            elif ref.kind in ("settings", "history", "achievements"):
                self._save_win_pos(ref.kind)
        except Exception:
            pass

    def _saved_win_pos(self, key: str):
        try:
            pos = (self.cfg.get("win_pos") or {}).get(key)
            if not (isinstance(pos, (list, tuple)) and len(pos) == 2):
                return None
            x, y = int(pos[0]), int(pos[1])
            scale = _system_scale()
            sw, sh = core.USER32.GetSystemMetrics(0), core.USER32.GetSystemMetrics(1)
            if (-40 * scale <= x <= sw - 120 * scale and
                    -40 * scale <= y <= sh - 80 * scale):
                return (x / scale, y / scale)
        except Exception:
            pass
        return None

    def _saved_result_geometry(self):
        try:
            saved = str(self.cfg.get("window_geometry") or "")
            m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", saved)
            if not m:
                return None
            w, h, x, y = map(int, m.groups())
            scale = _system_scale()
            sw, sh = core.USER32.GetSystemMetrics(0), core.USER32.GetSystemMetrics(1)
            if not (600 * scale <= w <= sw and 400 * scale <= h <= sh and
                    -20 * scale <= x <= sw - 120 * scale and
                    -20 * scale <= y <= sh - 120 * scale):
                return None
            return (w / scale, h / scale, x / scale, y / scale)
        except Exception:
            pass
        return None

    def _center_window_async(self, ref, delay=0.25):
        def work():
            time.sleep(delay)
            hwnd = _hwnd(ref.title)
            if not hwnd:
                for _ in range(20):
                    time.sleep(0.05)
                    hwnd = _hwnd(ref.title)
                    if hwnd:
                        break
            if not hwnd:
                return
            rect = _rect(hwnd)
            if not rect:
                return
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            try:
                wx, wy, ww, wh = core.work_area()
            except Exception:
                return
            x = wx + max(0, (ww - w) // 2)
            y = wy + max(0, (wh - h) // 2 - 20)
            _place(hwnd, x, y, topmost=False, show=False)
        threading.Thread(target=work, daemon=True).start()

    def _apply_tool_window_async(self, title):
        def work():
            for _ in range(30):
                hwnd = _hwnd(title)
                if hwnd:
                    _mark_tool_window(hwnd)
                    break
                time.sleep(0.05)
        threading.Thread(target=work, daemon=True).start()

    def _bring_front_async(self, title, delay=0.35):
        def work():
            time.sleep(delay)
            hwnd = _hwnd(title)
            if not hwnd:
                for _ in range(30):
                    time.sleep(0.05)
                    hwnd = _hwnd(title)
                    if hwnd:
                        break
            if hwnd:
                _bring_front(hwnd)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------
    # 启动 / 主循环
    # ------------------------------------------------------------------
    def _on_started(self):
        try:
            threading.Thread(target=self._dispatcher_loop, daemon=True).start()
            self._start_signals()
            self._start_hotkeys()
            self._start_tray()
            self._prewarm_controls()
            threading.Thread(target=self._clipboard_loop, daemon=True).start()
            if self.dev_window:
                threading.Thread(target=self._open_dev_window, daemon=True).start()
        except Exception:
            self.log("Web UI 启动失败：\n" + traceback.format_exc())

    def _open_dev_window(self):
        time.sleep(0.5)
        try:
            for name in str(self.dev_window or "").split(","):
                name = name.strip()
                if name == "settings":
                    self.open_settings("account")
                elif name == "history":
                    self.open_history()
                elif name == "achievements":
                    self.open_achievements()
                elif name == "capture":
                    self.begin_capture(False)
                elif name == "fullscreen":
                    self.begin_capture(True)
        except Exception:
            self.log("打开开发窗口失败：\n" + traceback.format_exc())

    # ------------------------------------------------------------------
    # 热键 / 托盘 / 单实例信号
    # ------------------------------------------------------------------
    def _start_hotkeys(self):
        bindings = []
        self.hotkey_map = {}
        self.role_by_id = {}
        hid = 1
        specs = (
            ("capture", "hotkey", core.HOTKEY_FALLBACKS["capture"]),
            ("fullscreen", "fullscreen_hotkey", core.HOTKEY_FALLBACKS["fullscreen"]),
            ("attach", "attach_hotkey", core.HOTKEY_FALLBACKS["attach"]),
            ("save", "save_hotkey", core.HOTKEY_FALLBACKS["save"]),
            ("quit", "quit_hotkey", core.HOTKEY_FALLBACKS["quit"]),
        )
        for role, cfg_key, fallbacks in specs:
            wanted = str(self.cfg.get(cfg_key) or core.DEFAULTS.get(cfg_key, ""))
            candidates = [wanted] + [c for c in fallbacks if c != wanted]
            chosen = None
            for spec in candidates:
                try:
                    mods, vk = core.parse_hotkey(spec)
                except ValueError as exc:
                    self.log(f"{cfg_key} 解析失败（{spec}）：{exc}")
                    continue
                if core.USER32.RegisterHotKey(None, 90 + hid, mods | core.MOD_NOREPEAT, vk):
                    core.USER32.UnregisterHotKey(None, 90 + hid)
                    chosen = (mods, vk, spec)
                    break
                self.log(f"快捷键 {spec} 已被占用，尝试下一个")
            if chosen is None:
                self.log(f"{role} 没有可用的快捷键")
                continue
            mods, vk, spec = chosen
            bindings.append((hid, mods, vk, spec))
            self.hotkey_map[role] = spec
            self.role_by_id[hid] = role
            hid += 1

        old = self._hotkeys
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
            time.sleep(0.12)
        self._hotkeys = core.HotkeyThread(bindings, self.q)
        self._hotkeys.start()
        self._sync_tray_state()
        self.log(f"实际快捷键: {self.hotkey_map}")
        if self.hotkey_map.get("capture") and self.hotkey_map["capture"] != self.cfg.get("hotkey"):
            self.q.put(("hotkey_fallback", self.hotkey_map["capture"]))

    def _start_tray(self):
        tip = f"{APP_NAME} · {str(self.hotkey_map.get('capture', '')).upper()} 框选"
        try:
            self._tray = core.TrayIcon(tip, lambda cmd: self.q.put(("tray", cmd)))
            self._sync_tray_state()
        except Exception:
            self.log("托盘初始化失败：\n" + traceback.format_exc())
            self._tray = None

    def _sync_tray_state(self):
        try:
            if self._tray is not None:
                self._tray.capture_key = self.hotkey_map.get("capture", "")
                self._tray.is_dark = str(self.cfg.get("theme")) == "dark"
                self._tray.startup_on = bool(core.startup_enabled())
        except Exception:
            pass

    def _start_signals(self):
        def watch():
            try:
                quit_ev = core.KERNEL32.CreateEventW(None, True, False, core.QUIT_EVENT)
                cap_ev = core.KERNEL32.CreateEventW(None, True, False, core.CAPTURE_EVENT)
                arr = (wintypes.HANDLE * 2)(quit_ev, cap_ev)
                while not self.closing:
                    r = core.KERNEL32.WaitForMultipleObjects(2, arr, False, 500)
                    if r == 0:
                        self.q.put(("quit", None))
                        break
                    if r == 1:
                        core.KERNEL32.ResetEvent(cap_ev)
                        self.q.put(("capture", "region"))
            except Exception:
                self.log("信号监听失败：\n" + traceback.format_exc())
        threading.Thread(target=watch, daemon=True).start()

    # ------------------------------------------------------------------
    # 事件队列
    # ------------------------------------------------------------------
    def _dispatcher_loop(self):
        while not self.closing:
            try:
                item = self.q.get(timeout=0.25)
            except queue.Empty:
                continue
            except Exception:
                break
            try:
                kind = item[0]
                payload = item[1] if len(item) > 1 else None
                if kind == "hotkey":
                    self._hotkey_role(self.role_by_id.get(int(payload), ""))
                elif kind == "hotkey_fail":
                    self.toast(f"快捷键 {payload} 被占用，可在设置里修改")
                elif kind == "hotkey_fallback":
                    self.toast(f"原快捷键被占用，已改用 {payload}")
                elif kind == "capture":
                    self.begin_capture(payload == "fullscreen")
                elif kind == "tray":
                    self._handle_tray(payload)
                elif kind == "quit":
                    self.quit()
                elif kind == "longshot_progress":
                    self._longshot_progress(*payload)
                elif kind == "longshot_done":
                    pass
            except Exception:
                self.log("事件处理失败：\n" + traceback.format_exc())

    def _hotkey_role(self, role):
        if role == "capture":
            self.begin_capture(False)
        elif role == "fullscreen":
            self.begin_capture(True)
        elif role == "attach":
            if self.result is None:
                self.begin_capture(False)
            elif self.result_session is not None and self.result_session.busy:
                self.toast("正在回答，稍后再引用", error=True)
            else:
                self.begin_capture(False, attach=True)
        elif role == "save":
            self._save_current_image()
        elif role == "quit":
            self.quit()

    def _handle_tray(self, cmd):
        if cmd == "capture":
            self.begin_capture(False)
        elif cmd == "fullscreen":
            self.begin_capture(True)
        elif cmd == "history":
            self.open_history()
        elif cmd == "settings":
            self.open_settings("account")
        elif cmd == "theme":
            self.toggle_theme()
        elif cmd == "startup":
            on = not core.startup_enabled()
            ok = _set_web_startup(on)
            self._sync_tray_state()
            self.toast(("已开启开机自启" if on else "已关闭开机自启") if ok
                       else "设置开机自启失败，详见 app.log")
        elif cmd == "achievements":
            self.open_achievements()
        elif cmd == "data":
            result = self.open_data_folder()
            if not result["ok"]:
                self.toast(result["error"], error=True)
        elif cmd == "restart":
            if not self.closing:
                core.restart_app(self, __file__)
        elif cmd == "quit":
            self.quit()

    # ------------------------------------------------------------------
    # 主题
    # ------------------------------------------------------------------
    def toggle_theme(self):
        new = "light" if str(self.cfg.get("theme") or "light") == "dark" else "dark"
        self.cfg["theme"] = new
        try:
            core.save_config(self.cfg)
        except Exception:
            self.log("保存主题失败：\n" + traceback.format_exc())
        self._sync_tray_state()
        for ref in (self.overlay, self.askbar, self.result, self.settings,
                    self.history, self.achievements, self.annotate, self.longshot, *self.pins):
            if ref is not None:
                self.push(ref, "__setTheme", new)
        self._sync_window_frame_colors()
        return new

    def settings_set_theme(self, theme):
        new = "dark" if theme == "dark" else "light"
        if self.cfg.get("theme") != new:
            self.cfg["theme"] = new
            core.save_config(self.cfg)
            self._sync_tray_state()
            for ref in (self.overlay, self.askbar, self.result, self.settings,
                        self.history, self.achievements, self.annotate, self.longshot, *self.pins):
                if ref is not None:
                    self.push(ref, "__setTheme", new)
            self._sync_window_frame_colors()
        return new

    # ------------------------------------------------------------------
    # 成就
    # ------------------------------------------------------------------
    def achv_state(self):
        data = self.stats.data if getattr(self, "stats", None) is not None else {}
        n, total, nxt = achievement_progress(data)
        text = f"★ {n}/{total}"
        tip = f"已解锁 {n}/{total}"
        if nxt:
            title, cur, target = nxt
            text += f" · {title} {min(cur, target)}/{target}"
            tip += f"\n下一枚：{title} {min(cur, target)}/{target}"
        return {"text": text, "tip": tip, "unlocked": n, "total": total}

    def _refresh_achv_ui(self):
        state = self.achv_state()
        for ref in (self.result, self.settings, self.history, self.achievements):
            if ref is not None:
                self.push(ref, "__uiAchv", state)

    def _stats_event(self, key: str):
        try:
            newly = self.stats.bump(key)
        except Exception:
            newly = []
            self.log("更新统计失败：\n" + traceback.format_exc())
        for msg in newly or []:
            self.toast(msg, 3600)
        if newly:
            self._refresh_achv_ui()
            for ref in (self.result, self.settings, self.history, self.achievements):
                self.push(ref, "__celebrate")
        return newly

    # ------------------------------------------------------------------
    # 剪贴板监听
    # ------------------------------------------------------------------
    @staticmethod
    def _clip_signature(img: Image.Image) -> str:
        try:
            small = img.convert("RGB").resize((32, 32), Image.LANCZOS)
            return hashlib.md5(small.tobytes()).hexdigest()
        except Exception:
            return ""

    def _mark_clip(self, img):
        self._clip_seen = self._clip_signature(img)

    def _clipboard_loop(self):
        while not self.closing:
            time.sleep(0.4)
            try:
                self._clip_tick()
            except Exception:
                self.log("剪贴板监听失败：\n" + traceback.format_exc())

    def _clip_tick(self):
        if not self.cfg.get("clipboard_watch", True):
            return
        if self._askbar_visible or self._overlay_visible or self._capturing or self.closing:
            return
        if self._askbar_state is not None:
            return
        seq = 0
        try:
            seq = int(core.USER32.GetClipboardSequenceNumber())
        except Exception:
            pass
        if seq and seq == self._clip_seq:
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
                    if path.lower().endswith(IMAGE_EXTS):
                        img = Image.open(path)
                        img.load()
                        break
                except Exception:
                    continue
        if img is not None and img.width >= 8 and img.height >= 8:
            sig = self._clip_signature(img)
            if sig and sig != self._clip_seen:
                self._clip_seen = sig
                owner = core.clipboard_owner_exe()
                if not any(o in owner for o in CLIP_IGNORE):
                    self._open_askbar_from_clip(img)
            return
        if self.cfg.get("clipboard_text_watch", True):
            text = core.clipboard_get_text()
            if text is None:
                self._clip_seq = 0
                return
            if len(text.strip()) >= 6:
                sig = hashlib.md5(text.encode("utf-8", "ignore")).hexdigest()
                if sig != self._clip_text_seen:
                    self._clip_text_seen = sig
                    owner = core.clipboard_owner_exe()
                    if not any(o in owner for o in CLIP_IGNORE):
                        self._open_askbar_from_text(text)

    def _cursor_pos(self):
        pt = wintypes.POINT()
        try:
            if U.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        return 400, 300

    def _open_askbar_from_clip(self, img: Image.Image):
        limit = int(self.cfg.get("image_max_px", 1400) or 1400)
        img = wc.image_for_model(img, limit)
        ax, ay = self._cursor_pos()
        self._show_askbar(image=img, bbox=None, anchor=(ax, ay), source="clip_image")

    def _open_askbar_from_text(self, text: str):
        ax, ay = self._cursor_pos()
        self._show_askbar(text=text, bbox=None, anchor=(ax, ay), source="clip_text")

    # ------------------------------------------------------------------
    # 截图
    # ------------------------------------------------------------------
    def begin_capture(self, fullscreen: bool = False, attach: bool = False):
        if self.closing:
            return
        if self._annotate_state is not None or self._longshot_state is not None:
            return
        with self._lock:
            if self._capturing or self._overlay_visible or self._askbar_visible:
                return
            if attach:
                if self.result is None or self.result_session is None:
                    attach = False
                elif self.result_session.busy:
                    self.toast("正在回答，稍后再引用", error=True)
                    return
            self._capturing = True
            self._capture_attach = bool(attach)
            self._capture_fullscreen = bool(fullscreen)
            self._capture_token += 1
            token = self._capture_token
            ref = self.result
            hidden = False
            if ref is not None:
                try:
                    ref.win.hide()
                    hidden = True
                    self._hidden_result_for_capture = True
                except Exception:
                    hidden = False
            self.log(f"开始截图 fullscreen={fullscreen} attach={attach} hidden_result={hidden}")
        threading.Thread(target=self._capture_worker, args=(fullscreen, attach, token),
                         daemon=True).start()

    def _capture_worker(self, fullscreen: bool, attach: bool, token: int):
        # 等一帧，让被隐藏的结果窗从桌面上消失
        if self._hidden_result_for_capture:
            time.sleep(0.06)
        try:
            shot = ImageGrab.grab(all_screens=True)
        except Exception as exc:
            self.log("截图失败：\n" + traceback.format_exc())
            with self._lock:
                self._capturing = False
            self._restore_result_after_cancel()
            self.toast(f"截图失败：{exc}", error=True)
            return
        vx = int(core.USER32.GetSystemMetrics(core.SM_XVIRTUALSCREEN))
        vy = int(core.USER32.GetSystemMetrics(core.SM_YVIRTUALSCREEN))
        vw = int(core.USER32.GetSystemMetrics(core.SM_CXVIRTUALSCREEN)) or shot.width
        vh = int(core.USER32.GetSystemMetrics(core.SM_CYVIRTUALSCREEN)) or shot.height
        self._shot = shot
        self._shot_origin = (vx, vy)
        self._shot_screen = (vx, vy, vw, vh)
        if fullscreen:
            with self._lock:
                self._capturing = False
            self._handle_region((0, 0, shot.width, shot.height),
                                (vx, vy, vx + vw, vy + vh), attach)
            return
        self._show_overlay(shot, attach)

    def _ensure_overlay(self):
        if self.overlay is not None and not self.overlay.closed:
            return True
        try:
            self.overlay_page_ready.clear()
            self.overlay = self._create_window(
                "overlay", T_OVERLAY, "overlay.html", wc.OverlayApi,
                width=1, height=1, x=0, y=0, hidden=False, frameless=True,
                on_top=True, resizable=False, min_size=(1, 1), focus=False,
                background="#000000")
            self._apply_tool_window_async(T_OVERLAY)
            return True
        except Exception:
            self.log("创建框选窗口失败：\n" + traceback.format_exc())
            return False

    def _show_overlay(self, shot: Image.Image, attach: bool):
        with self._control_lock:
            self._overlay_show_requested = True
        if not self._ensure_overlay():
            with self._lock:
                self._capturing = False
            self._restore_result_after_cancel()
            return
        if not self.overlay_page_ready.wait(6.0):
            self.log("框选页面加载超时")
            with self._lock:
                self._capturing = False
            with self._control_lock:
                self._overlay_show_requested = False
            self._restore_result_after_cancel()
            return
        try:
            data = wc.image_data_url(shot)
        except Exception:
            self.log("框选截图编码失败：\n" + traceback.format_exc())
            with self._lock:
                self._capturing = False
            self._restore_result_after_cancel()
            return
        hwnd = _hwnd(T_OVERLAY)
        if not hwnd:
            self.log("显示框选窗口失败：找不到窗口")
            with self._lock:
                self._capturing = False
            with self._control_lock:
                self._overlay_show_requested = False
            self._restore_result_after_cancel()
            return
        vx, vy, vw, vh = self._shot_screen
        try:
            _mark_tool_window(hwnd)
            # 先隐藏窗口，在屏幕外完成尺寸调整和图片首帧绘制，再移回屏幕内，
            # 避免 WebView2 首次显示时闪出一个黑色空帧。
            U.ShowWindow(hwnd, 0)
            if not _place(hwnd, vx + vw + 1000, vy, vw, vh, topmost=True, show=False):
                raise RuntimeError("定位屏幕外框选窗口失败")
            U.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        except Exception:
            self.log("准备框选窗口失败：\n" + traceback.format_exc())
            try:
                U.ShowWindow(hwnd, 0)
            except Exception:
                pass
            with self._lock:
                self._capturing = False
            with self._control_lock:
                self._overlay_show_requested = False
            self._restore_result_after_cancel()
            return
        time.sleep(0.05)
        self.overlay_image_loaded.clear()
        self.push(self.overlay, "__ovSetImage", {
            "image": data, "attach": bool(attach),
            "w": shot.width, "h": shot.height,
        })
        if not self.overlay_image_loaded.wait(3.0):
            self.log("框选截图载入超时")
            try:
                U.ShowWindow(hwnd, 0)
            except Exception:
                pass
            with self._lock:
                self._capturing = False
            with self._control_lock:
                self._overlay_show_requested = False
            self._restore_result_after_cancel()
            return
        # 留几帧给 WebView2 把画布内容提交到窗口表面，再移入屏幕。
        time.sleep(0.1)
        _place(hwnd, vx, vy, vw, vh, topmost=True, show=False)
        _bring_front(hwnd)
        with self._lock:
            self._overlay_visible = True
            self._capturing = False
        with self._control_lock:
            self._overlay_show_requested = False

    def _hide_overlay(self):
        with self._lock:
            was = self._overlay_visible
            self._overlay_visible = False
        if self.overlay is not None:
            try:
                self.overlay.win.hide()
            except Exception:
                pass
        hwnd = _hwnd(T_OVERLAY)
        if hwnd:
            try:
                U.ShowWindow(hwnd, 0)
            except Exception:
                pass
        return was

    def _restore_result_after_cancel(self):
        ref = self.result
        if ref is not None and self._hidden_result_for_capture:
            try:
                ref.win.show()
                hwnd = _hwnd(T_RESULT)
                if hwnd:
                    _bring_front(hwnd)
            except Exception:
                pass
        self._hidden_result_for_capture = False

    def _hide_result_for_capture(self):
        ref = self.result
        if ref is not None:
            try:
                ref.win.hide()
                self._hidden_result_for_capture = True
            except Exception:
                pass

    # ---------------- 框选回调 ----------------
    def overlay_hover(self, fx: float, fy: float):
        if not self._overlay_visible or self._shot is None:
            return {"found": False}
        try:
            vx, vy, vw, vh = self._shot_screen
            x = int(vx + max(0.0, min(1.0, fx)) * vw)
            y = int(vy + max(0.0, min(1.0, fy)) * vh)
            exclude = set()
            h = _hwnd(T_OVERLAY)
            if h:
                exclude.add(h)
            found = core.deepest_window_at(x, y, exclude)
            if not found:
                return {"found": False}
            _hwnd_found, (l, t, r, b) = found
            if r - l < 4 or b - t < 4:
                return {"found": False}
            rect = [(l - vx) / max(1, vw), (t - vy) / max(1, vh),
                    (r - vx) / max(1, vw), (b - vy) / max(1, vh)]
            rect = [max(0.0, min(1.0, v)) for v in rect]
            return {"found": True, "rect": rect, "w": r - l, "h": b - t}
        except Exception:
            self.log("悬停选区失败：\n" + traceback.format_exc())
            return {"found": False}

    def _norm_rect_to_image(self, rect):
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            return None
        try:
            fx1, fy1, fx2, fy2 = [float(v) for v in rect]
        except Exception:
            return None
        fx1, fx2 = sorted((max(0.0, min(1.0, fx1)), max(0.0, min(1.0, fx2))))
        fy1, fy2 = sorted((max(0.0, min(1.0, fy1)), max(0.0, min(1.0, fy2))))
        shot = self._shot
        if shot is None:
            return None
        w, h = shot.size
        x1, y1 = int(round(fx1 * w)), int(round(fy1 * h))
        x2, y2 = int(round(fx2 * w)), int(round(fy2 * h))
        x2, y2 = max(x1 + 4, x2), max(y1 + 4, y2)
        return (max(0, x1), max(0, y1), min(w, x2), min(h, y2))

    def _norm_rect_to_screen(self, rect):
        vx, vy, vw, vh = self._shot_screen
        try:
            x1, x2 = sorted((float(rect[0]), float(rect[2])))
            y1, y2 = sorted((float(rect[1]), float(rect[3])))
        except Exception:
            return (vx, vy, vx + vw, vy + vh)
        x1, x2 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))
        y1, y2 = max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))
        return (int(round(vx + x1 * vw)), int(round(vy + y1 * vh)),
                int(round(vx + x2 * vw)), int(round(vy + y2 * vh)))

    def overlay_select(self, rect):
        try:
            norm = [float(v) for v in (rect or [])]
        except Exception:
            norm = []
        if len(norm) == 4 and norm[2] < norm[0]:
            norm[0], norm[2] = norm[2], norm[0]
        if len(norm) == 4 and norm[3] < norm[1]:
            norm[1], norm[3] = norm[3], norm[1]
        self._hide_overlay()
        if len(norm) != 4:
            self._restore_result_after_cancel()
            with self._lock:
                self._capturing = False
            return False
        box = self._norm_rect_to_image(norm)
        sbox = self._norm_rect_to_screen(norm)
        if box is None:
            self._restore_result_after_cancel()
            return False
        with self._lock:
            self._capturing = False
        self._handle_region(box, sbox, self._capture_attach)
        return True

    def overlay_cancel(self):
        self._hide_overlay()
        with self._lock:
            self._capturing = False
        self._restore_result_after_cancel()
        return True

    def overlay_longshot(self, rect):
        try:
            norm = [float(v) for v in (rect or [])]
        except Exception:
            norm = [0, 0, 1, 1]
        self._hide_overlay()
        with self._lock:
            self._capturing = False
        if len(norm) == 4:
            norm = [max(0.0, min(1.0, v)) for v in norm]
            sbox = self._norm_rect_to_screen(norm)
        else:
            vx, vy, vw, vh = self._shot_screen
            sbox = (vx, vy, vx + vw, vy + vh)
        return self._start_longshot(sbox, self._capture_attach)

    def _handle_region(self, image_bbox, screen_bbox, attach: bool):
        shot = self._shot
        if shot is None:
            self._restore_result_after_cancel()
            return
        try:
            crop = shot.crop(tuple(int(v) for v in image_bbox))
        except Exception:
            self.log("裁剪选区失败：\n" + traceback.format_exc())
            self._restore_result_after_cancel()
            return
        if crop.width < 4 or crop.height < 4:
            self._restore_result_after_cancel()
            return
        self._after_capture_image(crop, screen_bbox, attach)

    def _after_capture_image(self, crop, screen_bbox, attach: bool):
        if self.cfg.get("copy_image", True):
            try:
                core.copy_image_to_clipboard(crop)
                self._mark_clip(crop)
            except Exception:
                self.log("写入剪贴板失败：\n" + traceback.format_exc())
        if attach and self.result_session is not None and self.result is not None:
            res = self.result_session.attach(crop)
            self._hidden_result_for_capture = False
            try:
                self.result.win.show()
                hwnd = _hwnd(T_RESULT)
                if hwnd:
                    _bring_front(hwnd)
            except Exception:
                pass
            if res.get("error"):
                self.toast(res["error"], error=True)
            return
        self._stats_event("captures")
        try:
            self._last_shot = crop.copy()
        except Exception:
            self._last_shot = crop
        if self.cfg.get("ask_before_analyze", True):
            self._show_askbar(image=crop, bbox=screen_bbox, source="capture")
            return
        # 直接分析
        self._hidden_result_for_capture = False
        self.open_result(image=crop, question=self.initial_prompt, bbox=screen_bbox)

    # ---------------- 询问条 ----------------
    def _ensure_askbar(self):
        if self.askbar is not None and not self.askbar.closed:
            return True
        try:
            self.askbar_page_ready.clear()
            self.askbar = self._create_window(
                "askbar", T_ASKBAR, "askbar.html", wc.AskBarApi,
                width=1, height=1, x=0, y=0, hidden=False, frameless=True,
                on_top=True, resizable=False, min_size=(1, 1), focus=False)
            self._apply_tool_window_async(T_ASKBAR)
            return True
        except Exception:
            self.log("创建提问条失败：\n" + traceback.format_exc())
            return False

    def _show_askbar(self, *, image=None, text=None, bbox=None, anchor=None, source="capture"):
        with self._control_lock:
            self._askbar_show_requested = True
        if not self._ensure_askbar():
            with self._control_lock:
                self._askbar_show_requested = False
            self._restore_result_after_cancel()
            return
        if not self.askbar_page_ready.wait(6.0):
            self.log("提问条页面加载超时")
            with self._control_lock:
                self._askbar_show_requested = False
            self._restore_result_after_cancel()
            return
        self._askbar_state = {
            "image": image, "text": (text or ""), "source": source,
            "bbox": bbox, "anchor": anchor,
        }
        payload = self.askbar_payload()
        if payload is None:
            return
        hwnd = _hwnd(T_ASKBAR)
        if hwnd:
            _mark_tool_window(hwnd)
            self._askbar_position(hwnd)
        self.askbar_image_loaded.clear()
        self.push(self.askbar, "__abSetState", payload)
        if image is not None:
            self.askbar_image_loaded.wait(1.5)
        hwnd = _hwnd(T_ASKBAR)
        if hwnd:
            self._askbar_position(hwnd)
        try:
            self.askbar.win.show()
        except Exception:
            self.log("显示提问条失败：\n" + traceback.format_exc())
        if hwnd:
            _bring_front(hwnd)
        with self._lock:
            self._askbar_visible = True
        with self._control_lock:
            self._askbar_show_requested = False
        self.push_visible_toasts(self.askbar)

    def _askbar_position(self, hwnd):
        try:
            st = self._askbar_state or {}
            bbox = st.get("bbox")
            anchor = st.get("anchor")
            scale = _dpi_scale(hwnd)
            w = int(ASKBAR_CSS_W * scale)
            h = int(max(80.0, self._askbar_css_h) * scale)
            if anchor:
                cx, cy = anchor
            elif bbox:
                cx, cy = (bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2
            else:
                cx, cy = 400, 300
            wx, wy, ww, wh = core.monitor_work_area(cx, cy)
            x = cx - w // 2
            if bbox:
                y = bbox[3] + int(10 * scale)
                if y + h > wy + wh:
                    y = bbox[1] - h - int(10 * scale)
            else:
                y = cy + int(16 * scale)
                if y + h > wy + wh:
                    y = cy - h - int(16 * scale)
            x = max(wx + 8, min(x, wx + ww - w - 8))
            if h > wh - 16:
                h = wh - 16
            y = max(wy + 8, min(y, wy + wh - h - 8))
            _place(hwnd, x, y, w, h, topmost=True, show=False)
        except Exception:
            self.log("定位提问条失败：\n" + traceback.format_exc())

    def askbar_resize(self, height):
        try:
            h = float(height)
        except Exception:
            return {"ok": False}
        self._askbar_css_h = max(80.0, min(2000.0, h))
        if self._askbar_visible and self.askbar is not None:
            hwnd = _hwnd(T_ASKBAR)
            if hwnd:
                self._askbar_position(hwnd)
        return {"ok": True}

    def askbar_payload(self):
        st = self._askbar_state
        if not st:
            return None
        img = st.get("image")
        bbox = st.get("bbox")
        source = st.get("source", "")
        cfg = self.cfg
        return {
            "mode": "image" if img is not None else "text",
            "image": wc.image_data_url(img, max_side=int(cfg.get("image_max_px", 1400) or 1400))
                     if img is not None else None,
            "text": st.get("text", ""),
            "source": source,
            "presets": list(cfg.get("ask_presets") or core.DEFAULTS["ask_presets"]),
            "persona": str(cfg.get("persona") or "正经"),
            "personas": list((cfg.get("personas") or {}).keys()),
            "target": str(cfg.get("translate_target") or "自动"),
            "targets": TARGETS,
            "idle_sec": int(cfg.get("askbar_idle_sec", 25) or 0),
            "can_annotate": img is not None,
            "can_pin": img is not None,
            "can_ocr": img is not None,
            "can_longshot": bool(bbox) and source == "capture",
            "longshot_max": int(cfg.get("longshot_max", 8) or 8),
        }

    def _hide_askbar(self, clear=True):
        with self._lock:
            self._askbar_visible = False
        if self.askbar_menu is not None:
            menu_kind = self._askbar_menu_kind or ""
            if self.askbar is not None:
                try:
                    self.push(self.askbar, "__abMenuClosed", menu_kind, "askbar")
                except Exception:
                    pass
            self._close_askbar_menu_window()
        preview = self.askbar_preview
        if preview is not None and not getattr(preview, "closed", False):
            if self.askbar is not None:
                try:
                    self.push(self.askbar, "__abPreview", False)
                except Exception:
                    pass
            self.askbar_preview = None
            self._askbar_preview_geometry = None
            self._askbar_preview_ready = False
            self._askbar_preview_token += 1
            self._close_window(preview)
        if self.askbar is not None:
            try:
                self.askbar.win.hide()
            except Exception:
                pass
        if clear:
            self._askbar_state = None
            self.push(self.askbar, "__abSetState", None)

    def _askbar_preview_plan(self, img, sw, sh):
        factor = min(sw * 0.82 / max(1, img.width),
                     sh * 0.82 / max(1, img.height), 1.0)
        pw = max(1, int(round(img.width * factor)))
        ph = max(1, int(round(img.height * factor)))
        scale = _system_scale() or 1.0
        lw = max(1, int(round(pw / scale)))
        lh = max(1, int(round(ph / scale)))
        return img, lw, lh, pw, ph, factor

    def askbar_preview_payload(self, index=None):
        try:
            geom = self._askbar_preview_geometry
            if geom is None:
                return {"ok": False, "image": ""}
            images = geom["images"]
            if index is None:
                index = geom["index"]
            if type(index) is not int or not 0 <= index < len(images):
                return {"ok": False}
            return {"ok": True, "image": wc.image_data_url(images[index]),
                    "index": index, "count": len(images), "token": self._askbar_preview_token}
        except Exception:
            self.log("准备截图预览失败：\n" + traceback.format_exc())
            return {"ok": False, "image": ""}

    def _watch_askbar_preview_async(self, token):
        def work():
            time.sleep(4.0)
            if (self.askbar_preview is not None and
                    self._askbar_preview_token == token and
                    not self._askbar_preview_ready):
                self.log("截图预览载入超时")
                ref = self.askbar_preview
                self.askbar_preview = None
                self._askbar_preview_geometry = None
                self._askbar_preview_ready = False
                self._askbar_preview_token += 1
                if self.askbar is not None and not self.closing:
                    try:
                        self.push(self.askbar, "__abPreview", False)
                    except Exception:
                        pass
                if ref is not None:
                    self._close_window(ref)
        threading.Thread(target=work, daemon=True).start()

    def _reveal_askbar_preview_async(self, token):
        def work():
            if (self.askbar_preview is None or
                    self._askbar_preview_token != token or
                    not self._askbar_preview_ready):
                return
            geom = self._askbar_preview_geometry
            hwnd = _hwnd(T_ASKBAR_PREVIEW)
            if not geom or not hwnd:
                return
            if DWM:
                disabled = wintypes.BOOL(True)
                DWM.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(disabled), ctypes.sizeof(disabled))
            _allow_popup_activation(hwnd)
            _place(hwnd, geom["x"], geom["y"], geom["w"], geom["h"],
                   topmost=True, show=False)
            _bring_front(hwnd)
        threading.Thread(target=work, daemon=True).start()

    def askbar_preview_ready(self, token=None):
        try:
            if self.askbar_preview is None:
                return {"ok": False}
            if token is not None and str(token) != str(self._askbar_preview_token):
                return {"ok": False}
            if self._askbar_preview_ready:
                return {"ok": True}
            geom = self._askbar_preview_geometry
            hwnd = _hwnd(T_ASKBAR_PREVIEW)
            if not geom or not hwnd:
                return {"ok": False}
            self._askbar_preview_ready = True
            self._reveal_askbar_preview_async(self._askbar_preview_token)
            return {"ok": True}
        except Exception:
            self.log("准备显示截图预览失败：\n" + traceback.format_exc())
            return {"ok": False}

    def askbar_drag_preview(self, ref, x, y):
        if ref is None or ref is not self.askbar_preview or not self._askbar_preview_ready:
            return False
        hwnd = _hwnd(T_ASKBAR_PREVIEW)
        if not hwnd:
            return False
        pt = wintypes.POINT()
        if not U.GetCursorPos(ctypes.byref(pt)):
            return False
        return _place(hwnd, pt.x - x, pt.y - y, show=False)

    def askbar_open_preview(self):
        return self._open_image_preview((self._askbar_state or {}).get("image"))

    def result_open_preview(self, index):
        session = self.result_session
        images = tuple(session.images) if session is not None else ()
        if type(index) is not int or not 0 <= index < len(images):
            return {"ok": False, "error": "截图已不存在"}
        return self._open_image_preview(images[index], images, index)

    def _open_image_preview(self, image, images=(), index=0):
        try:
            if image is None:
                return {"ok": False, "error": "没有可预览的图片"}
            if self.askbar_menu is not None:
                menu_kind = self._askbar_menu_kind or ""
                self._close_askbar_menu_window()
                if self.askbar is not None:
                    try:
                        self.push(self.askbar, "__abMenuClosed", menu_kind, "preview")
                    except Exception:
                        pass
            preview = self.askbar_preview
            geom = self._askbar_preview_geometry
            if preview is not None and geom and geom["plan"][0] is not image:
                self.askbar_preview = None
                self._askbar_preview_token += 1
                self._close_window(preview)
                preview = None
            if preview is not None and not getattr(preview, "closed", False):
                if self._askbar_preview_ready:
                    self._bring_front_async(T_ASKBAR_PREVIEW, delay=0.05)
                if self.askbar is not None:
                    self.push(self.askbar, "__abPreview", True)
                return {"ok": True}
            wx, wy, ww, wh = core.monitor_work_area(*self._cursor_pos())
            plan = self._askbar_preview_plan(image, ww, wh)
            _img, lw, lh, pw, ph, _factor = plan
            px = wx + max(0, (ww - pw) // 2)
            py = wy + max(0, (wh - ph) // 2)
            vx, vy, vw, _vh = _virtual_screen_rect()
            off_x = vx + vw + 1000
            scale = _system_scale() or 1.0
            self._askbar_preview_token += 1
            token = self._askbar_preview_token
            self._askbar_preview_geometry = {
                "images": images or (image,), "index": index, "plan": plan, "x": int(px), "y": int(py), "w": int(pw), "h": int(ph),
            }
            self._askbar_preview_ready = False
            ref = self._create_window(
                "askbar_preview", T_ASKBAR_PREVIEW, "askbar_preview.html",
                wc.AskBarPreviewApi, width=lw, height=lh, hidden=False,
                x=int(round(off_x / scale)),
                y=int(round(vy / scale)),
                frameless=True, on_top=True, resizable=False, min_size=(1, 1),
                focus=False, background="#000000")
            self.askbar_preview = ref
            self._apply_tool_window_async(T_ASKBAR_PREVIEW)
            hwnd = _hwnd(T_ASKBAR_PREVIEW)
            if hwnd:
                _mark_tool_window(hwnd)
            self._watch_askbar_preview_async(token)
            if self.askbar is not None:
                self.push(self.askbar, "__abPreview", True)
            return {"ok": True}
        except Exception:
            self.log("打开截图预览失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "打开截图预览失败"}

    def _askbar_menu_fields(self, kind):
        cfg = self.cfg
        if kind == "persona":
            names = [str(x) for x in (cfg.get("personas") or {}).keys()]
            current = str(cfg.get("persona") or "正经")
            title = "人格"
        elif kind == "target":
            names = [str(x) for x in TARGETS]
            current = str(cfg.get("translate_target") or "自动")
            title = "译至"
        else:
            return None
        if not names:
            return None
        if current not in names:
            current = names[0]
        return {"kind": kind, "title": title, "options": names, "value": current}

    def _askbar_menu_layout(self, fields, anchor):
        hwnd = _hwnd(T_ASKBAR)
        if not hwnd or not isinstance(anchor, dict):
            return None
        try:
            left = float(anchor.get("left", 0) or 0)
            top = float(anchor.get("top", 0) or 0)
            bottom = float(anchor.get("bottom", 0) or 0)
        except Exception:
            return None
        origin = wintypes.POINT(0, 0)
        if not U.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None
        scale = _dpi_scale(hwnd) or 1.0
        ax_left = origin.x + int(round(left * scale))
        ax_top = origin.y + int(round(top * scale))
        ax_bottom = origin.y + int(round(bottom * scale))
        count = max(1, len(fields.get("options") or []))
        w_css = 216.0
        # 与 askbar_menu.css 的盒子尺寸保持一致（标题/容器 + 每项 30px/2px）。
        h_css = min(360.0, 33.0 + 32.0 * count)
        try:
            wx, wy, ww, wh = core.monitor_work_area(
                ax_left, (ax_top + ax_bottom) // 2)
        except Exception:
            try:
                wx, wy, ww, wh = core.work_area()
            except Exception:
                return None
        w = max(1, int(round(w_css * scale)))
        h = max(1, int(round(h_css * scale)))
        margin = max(1, int(round(8 * scale)))
        if w > ww - margin * 2:
            w = max(1, ww - margin * 2)
        if h > wh - margin * 2:
            h = max(1, wh - margin * 2)
        x = max(wx + margin, min(ax_left, wx + ww - w - margin))
        y = ax_bottom + int(round(6 * scale))
        if y + h > wy + wh - margin:
            y = ax_top - h - int(round(6 * scale))
        y = max(wy + margin, min(y, wy + wh - h - margin))
        return {
            "x": int(x), "y": int(y), "w": int(w), "h": int(h),
            "w_css": w / scale, "h_css": h / scale, "scale": scale,
        }

    def _close_askbar_menu_window(self):
        ref = self.askbar_menu
        self.askbar_menu = None
        self._askbar_menu_kind = None
        self._askbar_menu_data = None
        self._askbar_menu_geometry = None
        self._askbar_menu_ready = False
        self._askbar_menu_token += 1
        if ref is not None and not getattr(ref, "closed", False):
            self._close_window(ref)
        return ref

    def askbar_menu_payload(self):
        data = self._askbar_menu_data
        if not data:
            return {"ok": False}
        return {"ok": True, **data}

    def _watch_askbar_menu_async(self, token):
        def work():
            time.sleep(2.5)
            if (self.askbar_menu is not None and
                    self._askbar_menu_token == token and
                    not self._askbar_menu_ready):
                self.log("提问条菜单载入超时")
                self.askbar_menu_dismiss("timeout", focus_askbar=False)
        threading.Thread(target=work, daemon=True).start()

    def _reveal_askbar_menu_async(self, token):
        def work():
            time.sleep(0.08)
            if (self.askbar_menu is None or
                    self._askbar_menu_token != token or
                    not self._askbar_menu_ready):
                return
            layout = self._askbar_menu_geometry
            hwnd = _hwnd(T_ASKBAR_MENU)
            if not hwnd or not layout:
                return
            ab_hwnd = _hwnd(T_ASKBAR)
            fg = U.GetForegroundWindow()
            if not ab_hwnd or not self._askbar_visible:
                self.askbar_menu_dismiss("outside", focus_askbar=False)
                return
            if fg and fg != ab_hwnd and fg != hwnd:
                self.askbar_menu_dismiss("focus-lost", focus_askbar=False)
                return
            _allow_popup_activation(hwnd)
            _place(hwnd, layout["x"], layout["y"], layout["w"], layout["h"],
                   topmost=True, show=False)
            _bring_front(hwnd)
        threading.Thread(target=work, daemon=True).start()

    def askbar_menu_ready(self, token=None):
        try:
            data = self._askbar_menu_data
            if self.askbar_menu is None or not data:
                return {"ok": False}
            if token is not None and str(token) != str(data.get("token")):
                return {"ok": False}
            if self._askbar_menu_ready:
                return {"ok": True}
            layout = self._askbar_menu_geometry
            hwnd = _hwnd(T_ASKBAR_MENU)
            if not layout or not hwnd:
                return {"ok": False}
            self._askbar_menu_ready = True
            _place(hwnd, layout["off_x"], layout["off_y"],
                   layout["w"], layout["h"], topmost=True, show=False)
            self._reveal_askbar_menu_async(self._askbar_menu_token)
            return {"ok": True}
        except Exception:
            self.log("准备显示提问条菜单失败：\n" + traceback.format_exc())
            return {"ok": False}

    def askbar_open_menu(self, kind, anchor=None):
        try:
            kind = str(kind or "")
            fields = self._askbar_menu_fields(kind)
            if fields is None:
                return {"ok": False, "error": "当前没有可切换的选项"}
            if self.askbar_preview is not None:
                preview = self.askbar_preview
                self.askbar_preview = None
                self._askbar_preview_geometry = None
                self._askbar_preview_ready = False
                self._askbar_preview_token += 1
                if self.askbar is not None:
                    try:
                        self.push(self.askbar, "__abPreview", False)
                    except Exception:
                        pass
                if preview is not None and not getattr(preview, "closed", False):
                    self._close_window(preview)
            existing = self.askbar_menu
            if existing is not None and not getattr(existing, "closed", False):
                if self._askbar_menu_kind == kind:
                    if self._askbar_menu_ready:
                        hwnd = _hwnd(T_ASKBAR_MENU)
                        layout = self._askbar_menu_geometry
                        if hwnd and layout:
                            _allow_popup_activation(hwnd)
                            _place(hwnd, layout["x"], layout["y"],
                                   layout["w"], layout["h"], topmost=True, show=False)
                            _bring_front_async(T_ASKBAR_MENU, delay=0.04)
                    return {"ok": True}
                self._close_askbar_menu_window()
            layout = self._askbar_menu_layout(fields, anchor)
            if layout is None:
                return {"ok": False, "error": "无法定位菜单"}
            vx, vy, vw, _vh = _virtual_screen_rect()
            layout["off_x"] = vx + vw + 1000
            layout["off_y"] = vy
            self._askbar_menu_token += 1
            token = self._askbar_menu_token
            fields = dict(fields)
            fields["token"] = token
            self._askbar_menu_kind = kind
            self._askbar_menu_data = fields
            self._askbar_menu_geometry = layout
            self._askbar_menu_ready = False
            scale = layout.get("scale") or 1.0
            ref = self._create_window(
                "askbar_menu", T_ASKBAR_MENU, "askbar_menu.html",
                wc.AskBarMenuApi,
                width=max(1, int(round(layout["w_css"]))),
                height=max(1, int(round(layout["h_css"]))),
                x=int(round(layout["off_x"] / scale)),
                y=int(round(layout["off_y"] / scale)),
                hidden=False, frameless=True, on_top=True, resizable=False,
                min_size=(1, 1), focus=False, background=self._bg())
            self.askbar_menu = ref
            self._apply_tool_window_async(T_ASKBAR_MENU)
            hwnd = _hwnd(T_ASKBAR_MENU)
            if hwnd:
                _mark_tool_window(hwnd)
                _place(hwnd, layout["off_x"], layout["off_y"],
                       layout["w"], layout["h"],
                       topmost=True, show=False)
            self._watch_askbar_menu_async(token)
            return {"ok": True}
        except Exception:
            self.log("打开提问条菜单失败：\n" + traceback.format_exc())
            self._close_askbar_menu_window()
            return {"ok": False, "error": "打开菜单失败"}

    def askbar_menu_choose(self, kind, value):
        data = self._askbar_menu_data
        if not data or data.get("kind") != kind:
            return {"ok": False, "error": "菜单已关闭"}
        if value not in (data.get("options") or []):
            return {"ok": False, "error": "无效的选项"}
        self._close_askbar_menu_window()
        if self.askbar is not None and not self.closing:
            try:
                self.push(self.askbar, "__abMenuChoose", kind, value)
            except Exception:
                pass
            if self._askbar_visible:
                self._bring_front_async(T_ASKBAR, delay=0.05)
        return {"ok": True}

    def askbar_menu_dismiss(self, reason="", focus_askbar=False):
        kind = self._askbar_menu_kind or ""
        if self.askbar_menu is None:
            return {"ok": True}
        self._close_askbar_menu_window()
        if self.askbar is not None and not self.closing:
            try:
                self.push(self.askbar, "__abMenuClosed", kind, str(reason or ""))
            except Exception:
                pass
            if focus_askbar and self._askbar_visible:
                self._bring_front_async(T_ASKBAR, delay=0.05)
        return {"ok": True}

    # ---------------- 询问条动作 ----------------
    def askbar_ask(self, question: str):
        st = self._askbar_state
        if not st:
            return {"error": "提问条已关闭"}
        q = (question or "").strip() or self.initial_prompt
        img = st.get("image")
        text = st.get("text") or ""
        bbox = st.get("bbox")
        self._hide_askbar()
        self._hidden_result_for_capture = False
        self.open_result(image=img, text=text, question=q, bbox=bbox)
        return {"ok": True}

    def askbar_explain(self, question: str):
        st = self._askbar_state
        if not st:
            return {"error": "提问条已关闭"}
        q = (question or "").strip() or (
            "请结合这张截图进一步解释：它的背景、出处、可能的问题或相关知识点。")
        img = st.get("image")
        text = st.get("text") or ""
        bbox = st.get("bbox")
        self._hide_askbar()
        self._hidden_result_for_capture = False
        self.open_result(image=img, text=text, question=q, bbox=bbox)
        return {"ok": True}

    def askbar_close(self):
        if self._annotate_state is not None:
            return {"ok": True, "ignored": True}
        if not self._askbar_visible:
            return {"ok": True, "ignored": True}
        self._hide_askbar()
        self._restore_result_after_cancel()
        return {"ok": True}

    def askbar_recapture(self):
        self._hide_askbar()
        self.begin_capture(False)
        return {"ok": True}

    def askbar_set_persona(self, name: str):
        if name in (self.cfg.get("personas") or {}):
            self.cfg["persona"] = name
            core.save_config(self.cfg)
        return {"persona": str(self.cfg.get("persona") or "正经")}

    def askbar_set_target(self, target: str):
        if target:
            self.cfg["translate_target"] = target
            core.save_config(self.cfg)
        return {"target": str(self.cfg.get("translate_target") or "自动")}

    # ---- 翻译 / OCR（先用客户端的数组方法，Ollama 用 chat_stream 兜底） ----
    def _ask_json(self, client, parts, max_tokens=1200) -> dict:
        try:
            if hasattr(client, "json_completion"):
                return wc.parse_json_completion(
                    client.json_completion([{"role": "user", "content": parts}],
                                           max_tokens=max_tokens))
            cancel = threading.Event()
            text, _usage = client.chat_stream(
                [{"role": "user", "content": parts}], lambda _d: None, cancel)
            return wc.parse_json_completion(text)
        except core.ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(str(exc)) from exc

    @staticmethod
    def _translate_rule(target: str) -> str:
        target = (target or "").strip()
        auto = target in ("", "自动", "auto", "Auto")
        if auto:
            return "原文是中文就翻成英文，其他语言一律翻成中文。"
        return f"一律翻译成{target}（即使原文已经是{target}，也要给出更自然的{target}表达）。"

    def _translate_image_via(self, client, image, target):
        prompt = (
            "你是翻译工具。第一步：识别图片中的全部文字，保留原有换行与标点；"
            f"第二步：翻译它——{self._translate_rule(target)}"
            "只输出 JSON，不要任何解释，字段固定为："
            '{"lang": "原文语言（中文/英文/日文…）", "original": "识别出的原文", '
            '"translation": "译文"}'
        )
        parts = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {
                "url": core.image_to_data_url(wc.image_for_model(
                    image, int(self.cfg.get("image_max_px", 1400) or 1400))),
                "detail": "original"}},
        ]
        data = self._ask_json(client, parts, max_tokens=1000)
        translation = str(data.get("translation") or "").strip()
        if not translation:
            raise core.ApiError("没有拿到译文，换个区域再试")
        return {"lang": str(data.get("lang") or "").strip() or "原文",
                "original": str(data.get("original") or "").strip(),
                "translation": translation}

    def _translate_text_via(self, client, text, target):
        prompt = (
            "你是翻译工具。请翻译下面这段文字；只输出 JSON，不要任何解释。"
            f"翻译规则：{self._translate_rule(target)}"
            '字段固定为：{"lang": "原文语言", "original": "原文", "translation": "译文"}\n\n'
            "原文：\n" + (text or "")
        )
        data = self._ask_json(client, [{"type": "text", "text": prompt}], max_tokens=1200)
        translation = str(data.get("translation") or "").strip()
        if not translation:
            raise core.ApiError("没有拿到译文，换个区域再试")
        return {"lang": str(data.get("lang") or "").strip() or "原文",
                "original": str(data.get("original") or text or "").strip(),
                "translation": translation}

    def _ocr_image_via(self, client, image):
        prompt = (
            "识别图片中的全部文字，按原有换行原样输出；如果图中包含数学公式，"
            "把公式在文字中的位置写成占位符 [公式1]、[公式2]…，并给出对应的 LaTeX。"
            "只输出 JSON，不要任何解释，字段固定为："
            '{"text": "识别到的文字（公式位置用 [公式N] 占位）", '
            '"formulas": [{"index": 1, "latex": "LaTeX 代码"}]}'
            "；没有公式时 formulas 给空数组。"
        )
        parts = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {
                "url": core.image_to_data_url(wc.image_for_model(
                    image, int(self.cfg.get("image_max_px", 1400) or 1400))),
                "detail": "original"}},
        ]
        data = self._ask_json(client, parts, max_tokens=1600)
        text = str(data.get("text") or "").strip()
        if not text:
            raise core.ApiError("没有识别到文字")
        formulas = []
        for item in (data.get("formulas") or []):
            try:
                latex = str(item.get("latex") or "").strip()
                if latex:
                    formulas.append(latex)
            except Exception:
                continue
        return {"text": text, "formulas": formulas}

    def askbar_translate(self, target: str = ""):
        st = self._askbar_state
        if not st:
            return {"error": "提问条已关闭"}
        if target:
            self.askbar_set_target(target)
        client = self.ensure_ai_client()
        if client is None:
            return {"error": "还没有配置 DeepSeek API Key，请在设置里填写"}
        try:
            if st.get("image") is not None:
                data = self._translate_image_via(client, st["image"], target)
            else:
                data = self._translate_text_via(client, st.get("text") or "", target)
        except core.ApiError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            self.log("翻译失败：\n" + traceback.format_exc())
            return {"error": f"翻译失败：{exc}"}
        self._stats_event("translates")
        return {"ok": True, **data}

    def askbar_ocr(self):
        st = self._askbar_state
        if not st:
            return {"error": "提问条已关闭"}
        if st.get("image") is None:
            text = (st.get("text") or "").strip()
            return {"ok": True, "text": text, "formulas": []}
        client = self.ensure_ai_client()
        if client is None:
            return {"error": "还没有配置 DeepSeek API Key，请在设置里填写"}
        try:
            data = self._ocr_image_via(client, st["image"])
        except core.ApiError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            self.log("OCR 失败：\n" + traceback.format_exc())
            return {"error": f"识别失败：{exc}"}
        return {"ok": True, **data}

    def askbar_annotate(self):
        return self.open_annotate(source="askbar")

    def askbar_pin(self):
        st = self._askbar_state
        if not st or st.get("image") is None:
            return {"ok": False, "message": "没有可贴的图片"}
        return self.open_pin(st["image"], from_askbar=True)

    def askbar_longshot(self, frames: int = 0):
        st = self._askbar_state
        if not st or not st.get("bbox"):
            return {"error": "只有从截图打开的提问条才支持长截图"}
        bbox = st["bbox"]
        try:
            frames = int(frames or 0)
        except Exception:
            frames = 0
        if frames:
            if int(self.cfg.get("longshot_max", 8) or 8) != frames:
                self.cfg["longshot_max"] = frames
                try:
                    core.save_config(self.cfg)
                except Exception:
                    pass
        else:
            frames = int(self.cfg.get("longshot_max", 8) or 8)
        self._hide_askbar()
        return self._start_longshot(bbox, self._capture_attach, frames=frames)

    # ------------------------------------------------------------------
    # 结果窗口
    # ------------------------------------------------------------------
    def open_result(self, *, image=None, text=None, question=None, bbox=None):
        self._close_result()
        if self._askbar_visible:
            self._hide_askbar()
        geom = self._saved_result_geometry()
        if geom:
            win_w, win_h, win_x, win_y = geom
        else:
            win_w = float(self.cfg.get("window_width", 940) or 940)
            win_h = float(self.cfg.get("window_height", 700) or 700)
            win_x = win_y = None
        try:
            ref = self._create_window(
                "result", T_RESULT, "result.html", wc.ResultApi,
                width=int(round(win_w)), height=int(round(win_h)),
                x=(int(round(win_x)) if win_x is not None else None),
                y=(int(round(win_y)) if win_y is not None else None),
                hidden=False, frameless=True, on_top=False, resizable=True,
                min_size=(640, 440), focus=True)
        except Exception:
            self.log("创建结果窗口失败：\n" + traceback.format_exc())
            self.toast("创建结果窗口失败，详见 app.log", error=True)
            return {"error": "创建结果窗口失败"}
        with self._lock:
            self.result = ref
            self.result_session = wc.ResultSession(self, ref, image=image, text=text,
                                                   bbox=bbox, question=question)
        if not geom:
            self._center_window_async(ref)
        hwnd = _hwnd(T_RESULT)
        if hwnd:
            _bring_front(hwnd)
        return {"ok": True}

    def _close_result(self):
        self._save_result_geometry()
        ref, sess = self.result, self.result_session
        self.result = None
        self.result_session = None
        self._hidden_result_for_capture = False
        self._speaking = False
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        if ref is not None:
            try:
                ref.win.destroy()
            except Exception:
                pass
        try:
            core.stop_speaking()
        except Exception:
            pass

    def push_result_thumbs(self, session):
        if session is None or self.result_session is not session:
            return
        self.push(self.result, "__rsThumbs", session.thumbs_payload())

    def result_send(self, question: str, quote: str, force: bool):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        if s.busy:
            return {"error": "正在生成回答，请稍候"}
        q = (question or "").strip()
        quote = (quote or "").strip()
        if quote:
            q = f"> {quote}\n\n" + (q or "请解释这段内容。")
        if not q and not s.pending:
            return {"error": "先输入问题"}
        if not self.cfg.get("privacy_mask", True) and not force:
            try:
                hits = core.sensitive_hits(" ".join([question or "", quote]))
            except Exception:
                hits = []
            if hits:
                return {"confirm": {"hits": hits}}
        if not q and s.pending:
            q = str(self.cfg.get("attach_prompt") or core.DEFAULTS["attach_prompt"])
        self._stats_event("attachments") if False else None
        res = s.send(q)
        if res.get("ok"):
            try:
                core.stop_speaking()
            except Exception:
                pass
            self._speaking = False
        return res

    def result_stop(self):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        return {"ok": bool(s.stop())}

    def result_retry(self):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        return s.retry()

    def result_attach(self):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        if s.busy:
            return {"error": "正在回答，稍后再引用"}
        self.begin_capture(False, attach=True)
        return {"ok": True}

    def result_remove_image(self, index):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        return s.remove_image(index)

    def result_fit_window(self, inner, want, grow_only=False):
        """按页面内容调整结果窗高度。inner/want 都是页面 CSS 像素。"""
        try:
            if not self.cfg.get("auto_fit", True):
                return {"ok": True, "changed": False}
            inner = float(inner)
            want = float(want)
            if not (math.isfinite(inner) and math.isfinite(want)):
                return {"ok": True, "changed": False}
            hwnd = _hwnd(T_RESULT)
            if not hwnd or not U.IsWindow(hwnd):
                return {"ok": True, "changed": False}
            try:
                if U.IsZoomed(hwnd):
                    return {"ok": True, "changed": False}
            except Exception:
                pass
            scale = _system_scale()
            rect = _rect(hwnd)
            if not rect:
                return {"ok": True, "changed": False}
            x1, y1, x2, y2 = rect
            cur_h = y2 - y1
            cur_w = x2 - x1
            delta = (want - inner) * scale
            if grow_only and delta <= 0:
                return {"ok": True, "changed": False}
            if abs(delta) < 8 * scale:
                return {"ok": True, "changed": False}
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            wa_x, wa_y, wa_w, wa_h = core.monitor_work_area(cx, cy)
            new_h = max(int(440 * scale), min(int(cur_h + delta), int(wa_h - 40 * scale)))
            if grow_only and new_h <= cur_h + int(6 * scale):
                return {"ok": True, "changed": False}
            if not grow_only and abs(new_h - cur_h) < int(12 * scale):
                return {"ok": True, "changed": False}
            new_y = y1
            if y1 + new_h > wa_y + wa_h - int(20 * scale):
                new_y = max(wa_y + int(10 * scale), wa_y + wa_h - int(20 * scale) - new_h)
            flags = SWP_NOZORDER | SWP_NOACTIVATE
            U.SetWindowPos(hwnd, 0, int(x1), int(new_y), int(cur_w), int(new_h), flags)
            return {"ok": True, "changed": True, "height": round(new_h / scale)}
        except Exception:
            self.log("调整结果窗口大小失败：\n" + traceback.format_exc())
            return {"ok": False, "changed": False}

    def result_quote_region(self):
        s = self.result_session
        if s is None:
            return {"error": "窗口已关闭"}
        if s.busy:
            return {"error": "正在生成回答，稍后再引用"}
        if not s.images:
            return {"error": "没有可引用的原图"}
        return self.open_annotate(source="result")

    def result_close(self):
        self._save_result_geometry()
        self._close_result()
        return True

    # ---- 导出 / 朗读 / 贴图 ----
    def _export_markdown_text(self, text):
        if not text.strip():
            return {"ok": False, "message": "还没有内容可以导出"}
        try:
            out = core.desktop_dir() / f"截问_{time.strftime('%Y%m%d_%H%M%S')}.md"
            if out.exists():
                out = out.with_name(f"{out.stem}_{time.time_ns()}{out.suffix}")
            head = f"# 截问 SnapAsk · {time.strftime('%Y-%m-%d %H:%M')}\n\n"
            out.write_text(head + text, encoding="utf-8")
            self._stats_event("exports")
            return {"ok": True, "message": f"已导出 {out.name}"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出 Markdown 失败：\n" + traceback.format_exc())
            return {"ok": False, "message": f"导出失败：{exc}"}

    def _export_card(self, s):
        text = wc.plain_answer(s.doc)
        if not text.strip():
            return {"ok": False, "message": "还没有内容可以导出"}
        try:
            S = core.S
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
            q = (s.question or "").strip()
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
            out = core.desktop_dir() / f"截问卡片_{time.strftime('%Y%m%d_%H%M%S')}.png"
            canvas.convert("RGB").save(out)
            self._stats_event("exports")
            return {"ok": True, "message": f"已导出卡片 {out.name}"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出卡片失败：\n" + traceback.format_exc())
            return {"ok": False, "message": f"导出卡片失败：{exc}"}

    def _export_csv(self, s):
        rows_all, block = [], []
        in_code = False
        for line in s.doc.splitlines():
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
                    continue
                cells.append([c.strip() for c in stripped.split("|")])
            if len(cells) >= 2:
                tables.append(cells)
        if not tables:
            return {"ok": False, "message": "回答里没有表格"}
        try:
            out_dir = core.desktop_dir()
            ts = time.strftime("%Y%m%d_%H%M%S")
            paths = []
            for i, rows in enumerate(tables, 1):
                if i > 20:
                    break
                suffix = f"_{i}" if len(tables) > 1 else ""
                out = out_dir / f"截问表格_{ts}{suffix}.csv"
                with open(out, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerows(rows)
                paths.append(out)
            self._stats_event("exports")
            return {"ok": True, "message": f"已导出 {len(paths)} 个 CSV 到桌面"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出表格失败：\n" + traceback.format_exc())
            return {"ok": False, "message": f"导出表格失败：{exc}"}

    def result_export_markdown(self):
        s = self.result_session
        if s is None:
            return {"ok": False, "message": "窗口已关闭"}
        return self._export_markdown_text(s.doc)

    def result_export_card(self):
        s = self.result_session
        if s is None:
            return {"ok": False, "message": "窗口已关闭"}
        return self._export_card(s)

    def result_export_csv(self):
        s = self.result_session
        if s is None:
            return {"ok": False, "message": "窗口已关闭"}
        return self._export_csv(s)

    def result_speak(self, message=None):
        s = self.result_session
        if s is None:
            return False
        try:
            if self._speaking:
                core.stop_speaking()
                self._speaking = False
                return False
            text = wc.plain_answer(message if message is not None else s.doc)
            if not text:
                return {"ok": False, "message": "还没有可朗读的内容"}
            ok = core.speak_text(text)
            self._speaking = bool(ok)
            return bool(ok)
        except Exception:
            self.log("朗读失败：\n" + traceback.format_exc())
            return {"ok": False, "message": "朗读失败"}

    def result_pin(self):
        s = self.result_session
        if s is None or not s.images:
            return {"ok": False, "message": "还没有可贴的图片"}
        return self.open_pin(s.images[-1], from_askbar=False)

    def save_result_history(self, session, text):
        if not self.cfg.get("history_enabled", True):
            return
        try:
            imgs = session.images
            with self._history_lock:
                core.history_append({
                    "ts": time.strftime("%Y-%m-%d %H:%M"),
                    "question": (session.question or "").strip(),
                    "answer": session.doc or "",
                    "model": session.model_name(),
                    "persona": str(self.cfg.get("persona") or ""),
                    "images": len(imgs),
                    "thumb": core._thumb_b64(imgs[-1]) if imgs else "",
                })
        except Exception:
            self.log("保存历史失败：\n" + traceback.format_exc())

    # ------------------------------------------------------------------
    # 设置 / 历史 / 成就窗口
    # ------------------------------------------------------------------
    def open_settings(self, page="account"):
        if page:
            self._settings_page = page
        if self.settings is not None and not self.settings.closed:
            try:
                self.settings.win.show()
            except Exception:
                pass
            self._bring_front_async(T_SETTINGS, delay=0.05)
            self.push(self.settings, "__settingsGo", self._settings_page)
            return {"ok": True}
        pos = self._saved_win_pos("settings")
        try:
            ref = self._create_window(
                "settings", T_SETTINGS, "settings.html", wc.SettingsApi,
                width=450, height=700, hidden=False, frameless=True, on_top=False,
                resizable=True, min_size=(390, 480), focus=True,
                x=(pos[0] if pos else None), y=(pos[1] if pos else None))
        except Exception:
            self.log("创建设置窗口失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "创建设置窗口失败"}
        self.settings = ref
        if not pos:
            self._center_window_async(ref)
        self._bring_front_async(T_SETTINGS)
        return {"ok": True}

    def open_history(self):
        if self.history is not None and not self.history.closed:
            try:
                self.history.win.show()
            except Exception:
                pass
            self._bring_front_async(T_HISTORY, delay=0.05)
            self.push(self.history, "__uiRefresh")
            return {"ok": True}
        pos = self._saved_win_pos("history")
        try:
            ref = self._create_window(
                "history", T_HISTORY, "history.html", wc.HistoryApi,
                width=960, height=620, hidden=False, frameless=True, on_top=False,
                resizable=True, min_size=(720, 460), focus=True,
                x=(pos[0] if pos else None), y=(pos[1] if pos else None))
        except Exception:
            self.log("创建历史窗口失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "创建历史窗口失败"}
        self.history = ref
        if not pos:
            self._center_window_async(ref)
        self._bring_front_async(T_HISTORY)
        return {"ok": True}

    def open_achievements(self):
        if self.achievements is not None and not self.achievements.closed:
            try:
                self.achievements.win.show()
            except Exception:
                pass
            self._bring_front_async(T_ACHV, delay=0.05)
            self.push(self.achievements, "__uiRefresh")
            return {"ok": True}
        pos = self._saved_win_pos("achievements")
        try:
            ref = self._create_window(
                "achievements", T_ACHV, "achievements.html", wc.AchievementsApi,
                width=440, height=600, hidden=False, frameless=True, on_top=False,
                resizable=True, min_size=(380, 460), focus=True,
                x=(pos[0] if pos else None), y=(pos[1] if pos else None))
        except Exception:
            self.log("创建成就窗口失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "创建成就窗口失败"}
        self.achievements = ref
        if not pos:
            self._center_window_async(ref)
        self._bring_front_async(T_ACHV)
        return {"ok": True}

    def open_annotate(self, source="askbar"):
        if self.annotate is not None:
            self._bring_front_async(T_ANNOTATE, delay=0.05)
            return {"ok": True}
        hide_askbar = False
        st = None
        if source == "askbar":
            st = self._askbar_state
            if not st or st.get("image") is None:
                return {"error": "没有可标注的图片"}
            state = {"source": "askbar", "image": st["image"], "ref": None}
            hide_askbar = True
        elif source == "result":
            sess = self.result_session
            if sess is None:
                return {"error": "结果窗口已关闭"}
            if sess.busy:
                return {"error": "正在生成回答，稍后再引用"}
            if not sess.images:
                return {"error": "没有可引用的原图"}
            state = {"source": "result", "image": sess.images[0], "ref": None,
                     "session": sess}
        else:
            return {"error": "不支持的标注来源"}
        self._annotate_state = state
        if hide_askbar and self._askbar_visible and self.askbar is not None:
            try:
                self.askbar.win.hide()
            except Exception:
                pass
            self._askbar_visible = False
        scale = _system_scale()
        try:
            ann_img = wc.image_for_model(state["image"], 1600)
            img_css_w = ann_img.width / scale
            img_css_h = ann_img.height / scale
            bbox = st.get("bbox") if source == "askbar" else None
            if bbox:
                wx, wy, ww, wh = core.monitor_work_area(
                    int((bbox[0] + bbox[2]) / 2), int((bbox[1] + bbox[3]) / 2))
            elif source == "result":
                rh = _hwnd(T_RESULT)
                rect = _rect(rh) if rh else None
                if rect:
                    wx, wy, ww, wh = core.monitor_work_area(
                        (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
                else:
                    cx, cy = self._cursor_pos()
                    wx, wy, ww, wh = core.monitor_work_area(cx, cy)
            else:
                cx, cy = self._cursor_pos()
                wx, wy, ww, wh = core.monitor_work_area(cx, cy)
            work_log_w, work_log_h = ww / scale, wh / scale
            req_w = min(max(img_css_w + 52.0, 660.0), max(700.0, work_log_w - 80.0))
            req_h = min(max(img_css_h + 200.0, 460.0), max(520.0, work_log_h - 80.0))
            ref = self._create_window(
                "annotate", T_ANNOTATE, "annotate.html", wc.AnnotateApi,
                width=int(req_w), height=int(req_h), hidden=False, frameless=True,
                on_top=False, resizable=False, min_size=(660, 440), focus=True)
        except Exception:
            self._annotate_state = None
            self.log("创建标注窗口失败：\n" + traceback.format_exc())
            self._finish_annotate(state)
            return {"error": "创建标注窗口失败"}
        ref.mode = "annotate"
        self._annotate_state["ref"] = ref
        self.annotate = ref
        self._center_window_async(ref)
        self._bring_front_async(T_ANNOTATE)
        return {"ok": True}

    def _restore_askbar_after_annotate(self, image=None):
        st = self._askbar_state
        if st is None:
            self._restore_result_after_cancel()
            return
        if image is not None:
            st["image"] = image
        self._show_askbar(image=st.get("image"), text=st.get("text", ""),
                          bbox=st.get("bbox"), anchor=st.get("anchor"),
                          source=st.get("source", "capture"))

    def _finish_annotate(self, state, image=None):
        source = (state or {}).get("source")
        if source == "result":
            ref = self.result
            if ref is not None:
                try:
                    ref.win.show()
                except Exception:
                    pass
                hwnd = _hwnd(T_RESULT)
                if hwnd:
                    _bring_front(hwnd)
            return
        self._restore_askbar_after_annotate(image)

    def open_pin(self, image, from_askbar=False):
        if image is None:
            return {"ok": False, "message": "没有可贴的图片"}
        try:
            im = wc.image_for_model(image, 1400)
            max_w, max_h = 860.0, 640.0
            ratio = min(1.0, max_w / max(1, im.width), max_h / max(1, im.height))
            disp_w = max(120, int(im.width * ratio))
            disp_h = max(80, int(im.height * ratio))
            self._pin_counter += 1
            title = f"{T_PIN} {self._pin_counter}"
            ref = self._create_window(
                "pin", title, "pin.html", wc.PinApi,
                width=disp_w, height=disp_h, hidden=False, frameless=True,
                on_top=True, resizable=False, min_size=(80, 60), focus=True,
                easy_drag=True)
            ref.pinned_image = im
            self.pins.append(ref)
            self._center_window_async(ref, delay=0.2)
            self._bring_front_async(title, delay=0.3)
            self._stats_event("pins")
            return {"ok": True, "message": "已贴到屏幕 · 右键或 Esc 关闭"}
        except Exception:
            self.log("创建贴图窗口失败：\n" + traceback.format_exc())
            return {"ok": False, "message": "贴图失败"}

    def _start_longshot(self, bbox, attach=False, frames=0):
        with self._lock:
            if self._longshot_state is not None:
                return {"error": "长截图正在进行中"}
            try:
                x1, y1, x2, y2 = [int(v) for v in bbox]
            except Exception:
                return {"error": "选区无效"}
            if x2 - x1 < 20 or y2 - y1 < 20:
                return {"error": "选区太小，无法长截图"}
            try:
                frames = int(frames or 0)
            except Exception:
                frames = 0
            if frames <= 0:
                frames = int(self.cfg.get("longshot_max", 8) or 8)
            frames = max(1, min(24, frames))
            state = {
                "bbox": (x1, y1, x2, y2), "attach": bool(attach),
                "frames": frames, "cancel": threading.Event(),
                "hud": None, "preview": None, "hud_ready": threading.Event(),
                "shot": None, "frames_done": 0, "height": 0,
                "status": "等待画面稳定…",
                "screen_h": max(1, y2 - y1),
            }
            self._longshot_state = state
        try:
            x, y = self._longshot_hud_xy(state["bbox"])
            ref = self._create_window(
                "longshot", T_LONG, "longshot.html", wc.LongShotApi,
                width=360, height=112, x=x, y=y, hidden=False, frameless=True,
                on_top=True, resizable=False, min_size=(280, 80), focus=False)
            ref.mode = "hud"
            state["hud"] = ref
            self.longshot = ref
            self._apply_tool_window_async(T_LONG)
        except Exception:
            with self._lock:
                self._longshot_state = None
            self.log("创建长截图窗口失败：\n" + traceback.format_exc())
            self._restore_result_after_cancel()
            return {"error": "创建长截图窗口失败"}
        threading.Thread(target=self._longshot_worker, args=(state,),
                         daemon=True).start()
        return {"ok": True}

    def _longshot_hud_xy(self, bbox):
        scale = _system_scale()
        w_css, h_css = 360.0, 112.0
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        wx, wy, ww, wh = core.monitor_work_area(int(cx), int(cy))
        x = cx - w_css * scale / 2.0
        y = bbox[1] - h_css * scale - 14 * scale
        x = max(wx + 8, min(x, wx + ww - w_css * scale - 8))
        y = max(wy + 8, min(y, wy + wh - h_css * scale - 8))
        return int(x / scale), int(y / scale)

    def _longshot_preview_xy(self, bbox):
        scale = _system_scale()
        w_css, h_css = 860.0, 680.0
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        wx, wy, ww, wh = core.monitor_work_area(int(cx), int(cy))
        x = wx + (ww - w_css * scale) / 2.0
        y = wy + (wh - h_css * scale) / 2.0
        x = max(wx + 8, min(x, wx + ww - w_css * scale - 8))
        y = max(wy + 8, min(y, wy + wh - h_css * scale - 8))
        return int(x / scale), int(y / scale)

    def _longshot_progress(self, state, frames, height):
        if self._longshot_state is not state:
            return
        state["frames_done"] = int(frames or 0)
        state["height"] = int(height or 0)
        self.push(state.get("hud"), "__lsProgress",
                  {"frames": state["frames_done"], "height": state["height"]})

    def _longshot_status(self, state, text):
        if self._longshot_state is not state:
            return
        state["status"] = str(text or "")
        self.push(state.get("hud"), "__lsStatus", state["status"])

    def _longshot_worker(self, state):
        state["hud_ready"].wait(3.0)
        time.sleep(0.12)
        if self._longshot_state is not state or state["cancel"].is_set():
            self._longshot_finished(state, None)
            return
        try:
            shot = core.scroll_capture(
                state["bbox"], max_frames=state["frames"],
                cancel=state["cancel"],
                on_progress=lambda n, h: self._longshot_progress(state, n, h),
                on_status=lambda s: self._longshot_status(state, s))
        except Exception:
            self.log("长截图失败：\n" + traceback.format_exc())
            shot = None
        self._longshot_finished(state, shot)

    def _longshot_finished(self, state, shot):
        if self._longshot_state is not state:
            return
        hud = state.get("hud")
        state["hud"] = None
        if hud is not None:
            self._close_window(hud)
            if self.longshot is hud:
                self.longshot = None
        if shot is None:
            with self._lock:
                self._longshot_state = None
            self.toast("长截图失败：这块区域可能不是可滚动内容", error=True)
            self._restore_result_after_cancel()
            return
        state["shot"] = shot
        try:
            x, y = self._longshot_preview_xy(state["bbox"])
            ref = self._create_window(
                "longshot", T_LONG_PREVIEW, "longshot.html", wc.LongShotApi,
                width=860, height=680, x=x, y=y, hidden=False, frameless=True,
                on_top=True, resizable=True, min_size=(620, 460), focus=True)
            ref.mode = "preview"
            state["preview"] = ref
            self.longshot = ref
            self._apply_tool_window_async(T_LONG_PREVIEW)
            self._bring_front_async(T_LONG_PREVIEW, delay=0.25)
        except Exception:
            with self._lock:
                self._longshot_state = None
            self.log("创建长截图预览失败：\n" + traceback.format_exc())
            self.toast("创建长截图预览失败", error=True)
            self._restore_result_after_cancel()

    # ------------------------------------------------------------------
    # 设置 API 的暂存实现（供后续 Web 设置页使用）
    # ------------------------------------------------------------------
    def settings_state(self):
        cfg = dict(self.cfg)
        key = str(cfg.get("api_key") or "")
        key_hint = (key[:4] + "…" + key[-4:]) if len(key) > 8 else ("已保存" if key else "")
        try:
            cfg["api_key"] = key_hint
        except Exception:
            pass
        model = str(cfg.get("model") or "")
        models = [m for m in (cfg.get("models") or []) if m]
        if model and model not in models:
            models = [model] + models
        return {
            "cfg": cfg, "version": APP_VERSION, "models": models,
            "hotkey_map": dict(self.hotkey_map),
            "startup": bool(core.startup_enabled()),
            "achv": self.achv_state(),
            "targets": TARGETS,
            "data_dir": str(core.DATA_DIR),
            "page": self._settings_page,
            "key_set": bool(key), "key_hint": key_hint,
            "mode": "local" if self.key == "local" else "deepseek",
            "hotkey_roles": [
                ["hotkey", "截图并提问"], ["fullscreen_hotkey", "全屏截图"],
                ["attach_hotkey", "追加截图"], ["save_hotkey", "保存当前截图"],
                ["quit_hotkey", "退出程序"],
            ],
            "ollama_model": str(cfg.get("ollama_model") or "qwen2.5vl:7b"),
        }

    def settings_update(self, patch):
        patch = dict(patch or {})
        allowed = {
            "prompt", "max_tokens", "copy_image", "auto_fit", "ask_before_analyze",
            "typing_sound", "clipboard_watch", "clipboard_text_watch", "privacy_mask",
            "history_enabled", "ask_presets", "attach_prompt", "persona", "personas",
            "translate_target", "longshot_max", "askbar_idle_sec", "image_max_px",
            "magnifier", "ollama_base", "ollama_model", "ollama_fallback",
            "hotkey", "fullscreen_hotkey", "attach_hotkey", "save_hotkey", "quit_hotkey",
            "api_base", "model", "max_tokens", "font_scale", "dark_theme", "theme", "motion",
            "accent", "intensity", "tint",
        }
        hotkey_keys = {"hotkey", "fullscreen_hotkey", "attach_hotkey",
                       "save_hotkey", "quit_hotkey"}
        for hk in hotkey_keys & set(patch.keys()):
            spec = str(patch.get(hk) or "").strip()
            try:
                core.parse_hotkey(spec)
            except Exception:
                return {"ok": False, "error": f"快捷键格式不支持：{spec}"}
            patch[hk] = spec
        if "ask_presets" in patch:
            if not isinstance(patch["ask_presets"], list):
                return {"ok": False, "error": "预设问题格式错误"}
            patch["ask_presets"] = [str(x).strip() for x in patch["ask_presets"]
                                    if str(x).strip()][:12]
        if "accent" in patch and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(patch["accent"])):
            return {"ok": False, "error": "主题颜色格式错误"}
        if "intensity" in patch and patch["intensity"] not in (50, 100, 150):
            return {"ok": False, "error": "动效强度无效"}
        old_theme = str(self.cfg.get("theme") or "light")
        old_scale = float(self.cfg.get("font_scale", 1.0) or 1.0)
        changed = set()
        for k, v in patch.items():
            if k == "initial_prompt":
                k, v = "prompt", str(v)
            if k not in allowed:
                continue
            self.cfg[k] = v
            changed.add(k)
        if "dark_theme" in patch:
            self.cfg["theme"] = "dark" if self.cfg.get("dark_theme") else "light"
            changed.add("theme")
        if "theme" in patch:
            self.cfg["theme"] = "dark" if str(self.cfg.get("theme")) == "dark" else "light"
        try:
            core.save_config(self.cfg)
        except Exception:
            self.log("保存设置失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "保存配置失败，详见 app.log"}
        if ({"model", "api_base", "max_tokens"} & changed) and self.key != "local":
            self._rebuild_client_if_needed()
        new_theme = str(self.cfg.get("theme") or "light")
        if new_theme != old_theme:
            self._sync_tray_state()
            for ref in (self.overlay, self.askbar, self.result, self.settings,
                        self.history, self.achievements, self.annotate,
                        self.longshot, *self.pins):
                if ref is not None:
                    self.push(ref, "__setTheme", new_theme)
            self._sync_window_frame_colors()
        new_scale = float(self.cfg.get("font_scale", 1.0) or 1.0)
        if abs(new_scale - old_scale) > 1e-6:
            for ref in (self.askbar, self.result, self.settings,
                        self.history, self.achievements, self.overlay, self.annotate):
                if ref is not None:
                    self.push(ref, "__setScale", new_scale)
        if "auto_fit" in changed and self.result is not None:
            self.push(self.result, "__rsConfig", {
                "auto_fit": bool(self.cfg.get("auto_fit", True)),
            })
        if changed & {"accent", "intensity", "tint"}:
            for ref in (self.askbar, self.result, self.settings, self.history, self.achievements, self.annotate):
                self.push(ref, "__visual", self.appearance())
        if "motion" in changed:
            new_motion = bool(self.cfg.get("motion", True))
            for ref in (self.overlay, self.askbar, self.result, self.settings,
                        self.history, self.achievements, self.annotate,
                        self.longshot, *self.pins):
                if ref is not None:
                    self.push(ref, "__setMotion", new_motion)
        rebind = bool(changed & hotkey_keys)
        if rebind:
            self._start_hotkeys()
        return {"ok": True, "state": self.settings_state(),
                "hotkey_map": dict(self.hotkey_map), "rebound": rebind}

    def settings_edit_key(self, key):
        key = (key or "").strip()
        if not key:
            return {"ok": False, "error": "API Key 不能为空"}
        self.cfg["api_key"] = key
        self.key = key
        core.save_config(self.cfg)
        self._rebuild_client_if_needed()
        masked = (key[:4] + "…" + key[-4:]) if len(key) > 8 else "已保存"
        return {"ok": True, "key_hint": masked, "key_set": True}

    def _rebuild_client_if_needed(self):
        try:
            if self.key == "local":
                return
            self.client = core.DeepSeekClient(
                self.key, self.cfg["api_base"], self.cfg["model"],
                int(self.cfg.get("max_tokens", 2000)))
        except Exception:
            self.log("重建客户端失败：\n" + traceback.format_exc())

    def settings_list_models(self):
        try:
            ids = self.client.list_models()
        except Exception:
            ids = []
        if ids:
            self.cfg["models"] = ids
            try:
                core.save_config(self.cfg)
            except Exception:
                pass
        return {"models": list(ids or self.cfg.get("models") or [self.cfg.get("model")])}

    def settings_probe_ollama(self):
        base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
        ok = False
        try:
            ok = bool(core.ollama_available(base))
        except Exception:
            ok = False
        return {"ok": ok, "base": base, "model": str(self.cfg.get("ollama_model") or "")}

    def settings_use_local_model(self):
        base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
        if not core.ollama_available(base):
            return {"ok": False, "error": "本机没有检测到 ollama"}
        model = str(self.cfg.get("ollama_model") or "qwen2.5vl:7b")
        self.client = core.OllamaClient(base, model)
        self.key = "local"
        self.log(f"使用本地模型：{model} @ {base}")
        return {"ok": True, "model": model}

    def settings_import_templates(self):
        try:
            path = self._settings_file_dialog(webview.OPEN_DIALOG,
                                              file_types=("JSON 文件 (*.json)",))
            if not path:
                return {"ok": False, "cancelled": True}
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            data = raw.get("templates", raw) if isinstance(raw, dict) else {}
            if not isinstance(data, dict):
                return {"ok": False, "error": "文件内容不是模板"}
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
            for src, dst, label in (("prompt", "prompt", "默认提问"),
                                    ("initial_prompt", "prompt", "默认提问"),
                                    ("attach_prompt", "attach_prompt", "追加截图提问"),
                                    ("default_question", "attach_prompt", "追加截图提问")):
                val = data.get(src)
                if isinstance(val, str) and val.strip():
                    self.cfg[dst] = val.strip()
                    used.append(label)
            if not used:
                return {"ok": False, "error": "这个文件里没有可用模板"}
            core.save_config(self.cfg)
            return {"ok": True, "message": "已导入：" + "、".join(used),
                    "state": self.settings_state()}
        except Exception as exc:  # noqa: BLE001
            self.log("导入模板失败：\n" + traceback.format_exc())
            return {"ok": False, "error": f"导入失败：{exc}"}

    def settings_export_templates(self):
        try:
            path = self._settings_file_dialog(
                webview.SAVE_DIALOG, save_filename="snapask-templates.json",
                file_types=("JSON 文件 (*.json)",))
            if not path:
                return {"ok": False, "cancelled": True}
            data = {k: self.cfg.get(k) for k in
                    ("ask_presets", "personas", "prompt", "attach_prompt")
                    if self.cfg.get(k) is not None}
            Path(path).write_text(
                json.dumps({"version": APP_VERSION, "templates": data},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True, "message": "模板已导出"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出模板失败：\n" + traceback.format_exc())
            return {"ok": False, "error": f"导出失败：{exc}"}

    def settings_export_diagnostic(self):
        try:
            import platform as _platform
            import zipfile as _zip
            redacted = dict(self.cfg)
            key = str(redacted.get("api_key") or "")
            redacted["api_key"] = ((key[:4] + "***" + key[-4:])
                                   if len(key) > 8 else ("***" if key else ""))
            info = [
                f"版本: {APP_VERSION}",
                f"Python: {sys.version}",
                f"系统: {_platform.platform()}",
                f"屏幕: {core.USER32.GetSystemMetrics(0)}x{core.USER32.GetSystemMetrics(1)}",
                f"数据目录: {core.DATA_DIR}",
                f"冻结: {getattr(sys, 'frozen', False)}",
            ]
            out = core.desktop_dir() / f"SnapAsk诊断_{time.strftime('%Y%m%d_%H%M%S')}.zip"
            with _zip.ZipFile(out, "w", _zip.ZIP_DEFLATED) as z:
                if core.LOG_PATH.exists():
                    z.write(core.LOG_PATH, "app.log")
                z.writestr("config.json",
                           json.dumps(redacted, ensure_ascii=False, indent=2))
                if core.STATS_PATH.exists():
                    z.write(core.STATS_PATH, "stats.json")
                z.writestr("system.txt", "\n".join(info) + "\n")
            return {"ok": True, "message": f"诊断包已导出：{out.name}"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出诊断包失败：\n" + traceback.format_exc())
            return {"ok": False, "error": f"导出失败：{exc}"}

    def settings_set_startup(self, on: bool):
        try:
            ok = bool(_set_web_startup(bool(on)))
        except Exception:
            self.log("设置开机自启失败：\n" + traceback.format_exc())
            ok = False
        self._sync_tray_state()
        return {"ok": ok, "startup": bool(core.startup_enabled()),
                "message": ("已开启开机自启" if on else "已关闭开机自启") if ok
                           else "设置开机自启失败，详见 app.log"}

    def _settings_file_dialog(self, dialog_type, **kwargs):
        owner = None
        if self.settings is not None and not getattr(self.settings, "closed", False):
            owner = self.settings
        elif self.result is not None and not getattr(self.result, "closed", False):
            owner = self.result
        if owner is None:
            return None
        try:
            res = owner.win.create_file_dialog(dialog_type, **kwargs)
        except Exception:
            self.log("文件对话框失败：\n" + traceback.format_exc())
            return None
        if not res:
            return None
        if isinstance(res, (list, tuple)):
            return str(res[0]) if res else None
        return str(res)

    def settings_rpc(self, name, args=None):
        """让结果窗里的设置抽屉（iframe）复用原有设置 API。

        旧版设置入口走 SettingsApi；这里按同名操作转发到 App 的对应方法，
        使抽屉与独立设置窗口共享同一套校验、保存与广播逻辑。
        """
        if not isinstance(args, (list, tuple)):
            args = []
        args = list(args)
        try:
            if name == "appearance":
                return self.appearance()
            if name == "init":
                return self.settings_state()
            if name == "update":
                return self.settings_update(args[0] if args else {})
            if name == "set_theme":
                return self.settings_set_theme(str(args[0]) if args else "light")
            if name == "edit_key":
                return self.settings_edit_key(str(args[0]) if args else "")
            if name == "list_models":
                return self.settings_list_models()
            if name == "probe_ollama":
                return self.settings_probe_ollama()
            if name == "use_local_model":
                return self.settings_use_local_model()
            if name == "import_templates":
                return self.settings_import_templates()
            if name == "export_templates":
                return self.settings_export_templates()
            if name == "export_diagnostic":
                return self.settings_export_diagnostic()
            if name == "open_data_folder":
                return self.open_data_folder()
            if name == "set_startup":
                return self.settings_set_startup(bool(args[0]) if args else False)
            if name == "open_achievements":
                return self.open_achievements()
            if name == "open_history":
                return self.open_history()
            if name == "rebind_hotkeys":
                return self.settings_rebind_hotkeys()
            return {"ok": False, "error": "未知设置操作"}
        except Exception:
            self.log(f"设置操作失败（{name}）：\n" + traceback.format_exc())
            return {"ok": False, "error": "设置操作失败，详见 app.log"}

    def settings_rebind_hotkeys(self):
        self._start_hotkeys()
        return {"hotkey_map": dict(self.hotkey_map)}

    def open_data_folder(self):
        try:
            import os
            os.startfile(str(core.DATA_DIR))
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def history_state(self):
        records = core.history_load()
        return {"records": self._history_public(records), "ok": True,
                "total": len(records)}

    @staticmethod
    def _history_public(records):
        out = []
        for rec in records or []:
            if not isinstance(rec, dict):
                continue
            out.append({
                "ts": str(rec.get("ts") or ""),
                "question": str(rec.get("question") or ""),
                "answer": str(rec.get("answer") or ""),
                "model": str(rec.get("model") or ""),
                "persona": str(rec.get("persona") or ""),
                "images": int(rec.get("images", 0) or 0),
                "fav": bool(rec.get("fav")),
                "thumb": rec.get("thumb") or "",
                "key": App._history_key(rec),
            })
        return out

    @staticmethod
    def _history_key(record):
        data = json.dumps(record, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(data.encode()).hexdigest()

    def _history_save(self, records):
        temp = core.HISTORY_PATH.with_suffix(".jsonl.tmp")
        try:
            with temp.open("w", encoding="utf-8") as f:
                for rec in reversed(records):
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            temp.replace(core.HISTORY_PATH)
            return True
        except OSError:
            self.log("保存历史失败：\n" + traceback.format_exc())
            return False

    def history_select(self, index):
        try:
            index = int(index)
        except Exception:
            return {"ok": False, "error": "索引错误"}
        records = core.history_load()
        if not (0 <= index < len(records)):
            return {"ok": False, "error": "记录不存在"}
        rec = dict(records[index])
        rec["fav"] = bool(rec.get("fav"))
        return {"ok": True, "record": rec}

    def history_change(self, action, index=None, key=None):
        with self._history_lock:
            records = core.history_load(limit=0)
            if action == "undo":
                saved = self._deleted_record
                if not saved or time.monotonic() > saved[0]:
                    self._deleted_record = None
                    return {"ok": False, "error": "撤销时间已过"}
                _, offset, rec = saved
                records.insert(max(0, len(records) - offset), rec)
                message = "已恢复"
            else:
                if type(index) is not int or not 0 <= index < len(records):
                    return {"ok": False, "error": "记录不存在"}
                rec = records[index]
                if key and key != self._history_key(rec):
                    return {"ok": False, "error": "记录已更新，请重新选择"}
                if action == "delete":
                    records.pop(index)
                    message = "已删除"
                else:
                    rec["fav"] = not rec.get("fav")
                    message = "已收藏" if rec["fav"] else "已取消收藏"
            if not self._history_save(records):
                return {"ok": False, "error": "保存历史失败"}
            if action == "delete":
                self._deleted_record = (time.monotonic() + 10, len(records) - index, rec)
            elif action == "undo":
                self._deleted_record = None
            return {"ok": True, "records": self._history_public(records[:400]),
                    "total": len(records), "message": message, "fav": bool(rec.get("fav"))}

    def history_delete(self, index, key=None):
        return self.history_change("delete", index, key)

    def history_toggle_favorite(self, index, key=None):
        return self.history_change("favorite", index, key)

    def history_export_all(self, indices=None):
        try:
            records = core.history_load()
            if indices is not None:
                try:
                    wanted = {int(i) for i in indices}
                except Exception:
                    wanted = None
                if wanted is not None:
                    records = [r for i, r in enumerate(records) if i in wanted]
            if not records:
                return {"ok": False, "error": "没有可导出的记录"}
            out = core.desktop_dir() / f"截问历史_{time.strftime('%Y%m%d_%H%M%S')}.md"
            parts = ["# 截问 SnapAsk · 对话历史\n"]
            for rec in records:
                parts.append(f"## {rec.get('ts', '')} · {rec.get('model', '')}\n")
                parts.append(f"**问：** {rec.get('question', '')}\n")
                parts.append(f"{rec.get('answer', '')}\n")
            out.write_text("\n".join(parts), encoding="utf-8")
            return {"ok": True, "message": f"已导出 {out.name}"}
        except Exception as exc:  # noqa: BLE001
            self.log("导出历史失败：\n" + traceback.format_exc())
            return {"ok": False, "error": f"导出失败：{exc}"}

    def achievements_state(self):
        data = self.stats.data
        unlocked = set(data.get("unlocked") or [])
        out = []
        for key, title, desc, _cond, field, target in core.ACHIEVEMENTS:
            cur = int(data.get(field, 0) or 0)
            out.append({"key": key, "title": title, "desc": desc,
                        "field": field, "target": target,
                        "current": min(cur, target), "unlocked": key in unlocked})
        return {"items": out, "achv": self.achv_state()}

    def pin_payload(self, ref):
        img = getattr(ref, "pinned_image", None)
        if img is None:
            return {"ok": False, "image": ""}
        return {"ok": True, "image": wc.image_data_url(img, max_side=1600)}

    def annotate_payload(self, ref):
        st = self._annotate_state
        if st is None or st.get("ref") is not ref:
            return {"ok": False}
        try:
            img = wc.image_for_model(st["image"], 1600)
            result_source = st.get("source") == "result"
            return {"ok": True, "image": wc.image_data_url(img, fmt="PNG"),
                    "tool": "crop" if result_source else "rect",
                    "hint": ("完成后附加到当前提问" if result_source
                             else "完成后替换提问条里的截图")}
        except Exception:
            self.log("准备标注图片失败：\n" + traceback.format_exc())
            return {"ok": False}

    def annotate_apply(self, ref, data_url, mode="apply"):
        st = self._annotate_state
        if st is None or st.get("ref") is not ref:
            return {"ok": False, "error": "标注窗口已关闭"}
        try:
            new_img = wc.data_url_to_image(data_url)
        except Exception:
            self.log("读取标注结果失败：\n" + traceback.format_exc())
            return {"ok": False, "error": "标注结果无效"}
        source = st.get("source")
        sess = st.get("session")
        attached = False
        if source == "result":
            cur = self.result_session
            if cur is None or cur is not sess:
                return {"ok": False, "error": "结果窗口已关闭"}
            if cur.busy:
                return {"ok": False, "error": "正在生成回答，稍后再引用"}
            res = cur.attach(new_img)
            if isinstance(res, dict) and res.get("error"):
                return {"ok": False, "error": res["error"]}
            attached = True
        self._annotate_state = None
        self.annotate = None
        self._close_window(ref)
        if attached:
            self.toast("已引用原图局部，回车发送")
            self._finish_annotate(st)
        else:
            self._restore_askbar_after_annotate(new_img)
        return {"ok": True}

    def annotate_cancel(self, ref):
        st = self._annotate_state
        if st is not None and st.get("ref") is ref:
            self._annotate_state = None
            self.annotate = None
            self._close_window(ref)
            self._finish_annotate(st)
        return {"ok": True}

    def longshot_payload(self, ref):
        st = self._longshot_state
        if st is None:
            return {"ok": False}
        mode = getattr(ref, "mode", "")
        if mode == "hud":
            return {"ok": True, "mode": "hud", "status": st.get("status", ""),
                    "frames": st.get("frames_done", 0),
                    "height": st.get("height", 0),
                    "frames_max": st.get("frames", 8)}
        if mode == "preview":
            shot = st.get("shot")
            if shot is None:
                return {"ok": False}
            try:
                src = wc.image_data_url(wc.image_for_model(shot, 1800),
                                        fmt="JPEG", quality=88)
            except Exception:
                src = ""
            return {"ok": True, "mode": "preview", "image": src,
                    "width": shot.width, "height": shot.height,
                    "screen_h": st.get("screen_h", 1),
                    "frames": st.get("frames_done", 0),
                    "frames_max": st.get("frames", 8)}
        return {"ok": False}

    def longshot_ready(self, ref):
        st = self._longshot_state
        if st is not None and st.get("hud") is ref:
            st["hud_ready"].set()
        return True

    def longshot_stop(self):
        st = self._longshot_state
        if st is not None:
            st["cancel"].set()
        return {"ok": True}

    def longshot_finish(self):
        st = self._longshot_state
        if st is not None:
            st["cancel"].set()
        return {"ok": True}

    def longshot_retry(self, ref, frames=0):
        st = self._longshot_state
        if st is None or st.get("preview") is not ref:
            return {"ok": False, "error": "没有可重截的长截图"}
        bbox, attach = st["bbox"], bool(st["attach"])
        use_frames = int(frames or 0) or int(st.get("frames", 8))
        preview = st.get("preview")
        st["preview"] = None
        st["cancel"].set()
        with self._lock:
            self._longshot_state = None
        self._close_window(preview)
        self.longshot = None
        return self._start_longshot(bbox, attach, use_frames)

    def longshot_apply(self, ref, top=0, bottom=0):
        st = self._longshot_state
        if st is None or st.get("preview") is not ref:
            return {"ok": False, "error": "预览已关闭"}
        shot = st.get("shot")
        if shot is None:
            return {"ok": False, "error": "没有长截图内容"}
        try:
            top = max(0, int(top))
            bottom = max(0, int(bottom))
        except Exception:
            return {"ok": False, "error": "裁剪参数错误"}
        screen_h = max(1, int(st.get("screen_h", 1)))
        drop_top = top * screen_h
        drop_bottom = bottom * screen_h
        if shot.height - drop_top - drop_bottom < 40:
            return {"ok": False, "error": "裁掉太多了，请减少屏数"}
        final = shot.crop((0, drop_top, shot.width,
                           shot.height - drop_bottom))
        bbox, attach = st["bbox"], bool(st["attach"])
        preview = st.get("preview")
        st["preview"] = None
        st["cancel"].set()
        with self._lock:
            self._longshot_state = None
        self._close_window(preview)
        self.longshot = None
        self._after_capture_image(final, bbox, attach)
        return {"ok": True}

    def longshot_cancel(self, ref=None):
        st = self._longshot_state
        if st is not None:
            st["cancel"].set()
            hud, preview = st.get("hud"), st.get("preview")
            st["hud"] = None
            st["preview"] = None
            with self._lock:
                self._longshot_state = None
            self._close_window(hud)
            self._close_window(preview)
            self.longshot = None
            self._restore_result_after_cancel()
        return {"ok": True}

    # ------------------------------------------------------------------
    # Ollama / Key 兜底
    # ------------------------------------------------------------------
    def ensure_ai_client(self):
        if self.client is not None and (self.key or getattr(self.client, "key", "")):
            return self.client
        if not self.key and self.cfg.get("ollama_fallback", True):
            base = str(self.cfg.get("ollama_base") or "http://127.0.0.1:11434")
            try:
                if core.ollama_available(base):
                    model = str(self.cfg.get("ollama_model") or "qwen2.5vl:7b")
                    self.client = core.OllamaClient(base, model)
                    self.key = "local"
                    self.log(f"使用本地模型：{model} @ {base}")
                    return self.client
            except Exception:
                pass
        if self.key:
            return self.client
        return None

    # ------------------------------------------------------------------
    # 保存 / 退出
    # ------------------------------------------------------------------
    def _save_current_image(self):
        img = None
        s = self.result_session
        if s is not None and s.images:
            img = s.images[-1]
        if img is None:
            img = self._last_shot
        if img is None:
            self.toast("还没有截图可以保存")
            return
        try:
            out = core.desktop_dir() / f"截问截图_{time.strftime('%Y%m%d_%H%M%S')}.png"
            img.save(out)
            self.toast(f"已保存截图 {out.name}")
        except Exception as exc:  # noqa: BLE001
            self.log("保存截图失败：\n" + traceback.format_exc())
            self.toast(f"保存截图失败：{exc}", error=True)

    def _prewarm_controls(self):
        def finish_overlay():
            self.overlay_page_ready.wait(7.0)
            with self._control_lock:
                if not self._overlay_show_requested and self.overlay is not None:
                    try:
                        self.overlay.win.hide()
                    except Exception:
                        pass

        def finish_askbar():
            self.askbar_page_ready.wait(7.0)
            with self._control_lock:
                if not self._askbar_show_requested and self.askbar is not None:
                    try:
                        self.askbar.win.hide()
                    except Exception:
                        pass

        try:
            self._ensure_overlay()
            self._ensure_askbar()
        except Exception:
            self.log("预热窗口失败：\n" + traceback.format_exc())
        threading.Thread(target=finish_overlay, daemon=True).start()
        threading.Thread(target=finish_askbar, daemon=True).start()

    def quit(self):
        if self.closing:
            return
        self.closing = True
        try:
            if self._tray is not None:
                self._tray.destroy()
        except Exception:
            pass
        try:
            if self._hotkeys is not None:
                self._hotkeys.stop()
        except Exception:
            pass
        try:
            core.stop_speaking()
        except Exception:
            pass
        menu = self.askbar_menu
        self.askbar_menu = None
        self._askbar_menu_kind = None
        self._askbar_menu_data = None
        self._askbar_menu_geometry = None
        self._askbar_menu_ready = False
        self._askbar_menu_token += 1
        if menu is not None:
            self._close_window(menu)
        preview = self.askbar_preview
        self.askbar_preview = None
        self._askbar_preview_geometry = None
        self._askbar_preview_ready = False
        self._askbar_preview_token += 1
        if preview is not None:
            self._close_window(preview)
        for ref in list(self.pins):
            self._close_window(ref)
        for ref in (self.result, self.settings, self.history, self.achievements,
                    self.annotate, self.longshot, self.askbar, self.overlay):
            self.window_closing(ref)
            self._close_window(ref)
        try:
            self._master.destroy()
        except Exception:
            pass
        self.log("退出")


def main() -> int:
    args = set(sys.argv[1:])
    core.enable_dpi_awareness()

    if "--quit" in args:
        if core.acquire_instance():
            print("没有正在运行的实例。")
            return 1
        core.signal_event(core.QUIT_EVENT)
        return 0
    if "--capture" in args:
        if core.acquire_instance():
            print("没有正在运行的实例。")
            return 1
        core.signal_event(core.CAPTURE_EVENT)
        return 0

    if "--restart" in args:
        if not core.acquire_after_restart():
            return 1
    elif not core.acquire_instance():
        try:
            core.signal_event(core.CAPTURE_EVENT)
        except Exception:
            pass
        try:
            print(f"{APP_NAME} 已在运行，已唤起截图。")
        except Exception:
            pass
        return 0

    cfg = core.load_config()
    key = core.resolve_api_key(cfg)
    if not key:
        core.log("Web UI：未找到 API Key")

    dev_window = ""
    if "--window" in sys.argv:
        try:
            dev_window = str(sys.argv[sys.argv.index("--window") + 1])
        except Exception:
            dev_window = ""
    app = App(cfg, key, debug="--debug" in args, dev_window=dev_window)
    try:
        webview.start(func=app._on_started, private_mode=True,
                      debug=app.debug)
    except KeyboardInterrupt:
        app.quit()
    except Exception:
        core.log("Web UI 主循环异常：\n" + traceback.format_exc())
        raise
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        core.log(traceback.format_exc())
        try:
            ctypes.windll.user32.MessageBoxW(None, traceback.format_exc()[-800:],
                                             APP_NAME + " 崩溃", 0x10)
        except Exception:
            pass
        raise
