"""配色、屏幕缩放、字体缩放。

从 ask_screen.py 抽出，方便单独调整视觉常量而不用碰主文件。
"""
from __future__ import annotations

import ctypes
import tkinter as tk

# --------------------------------------------------------------------------
# 配色（取自 Harness 浅色主题 token --dsw-alias-*）
# --------------------------------------------------------------------------
C = {
    "window": "#ffffff",
    "bg": "#ffffff",
    "panel": "#ffffff",
    "panel2": "#f4f5f7",
    "subtle": "#f9fafb",
    "hover": "#f1f3f5",
    "border": "#e3e5e9",
    "hairline": "#f0f1f3",
    "text": "#0f1115",
    "dim": "#61666b",
    "dimmer": "#adb2b8",
    "accent": "#4d6bfe",
    "accent_hover": "#3f5ce6",
    "accent2": "#4d6bfe",
    "accent_soft": "#eef2ff",
    "ok": "#22c55e",
    "err": "#ec1313",
    "code_bg": "#f5f6f8",
}

THEME_LIGHT = dict(C)
THEME_DARK = {
    "window": "#1b1d21",
    "bg": "#1b1d21",
    "panel": "#1b1d21",
    "panel2": "#26292e",
    "subtle": "#20232a",
    "hover": "#2a2e34",
    "border": "#3a3f46",
    "hairline": "#32363c",
    "text": "#e8eaed",
    "dim": "#a9aeb5",
    "dimmer": "#6f757d",
    "accent": "#6b86ff",
    "accent_hover": "#7f97ff",
    "accent2": "#6b86ff",
    "accent_soft": "#232a3d",
    "ok": "#35c46a",
    "err": "#ff5b5b",
    "code_bg": "#22262c",
}

DARK = False

# 主题切换时由外部注册的回调（清图片/图标缓存等）
_listeners: list = []


def on_theme_change(fn) -> None:
    """注册主题切换回调（主文件用来清缓存）。"""
    if fn not in _listeners:
        _listeners.append(fn)


def set_theme(dark: bool) -> None:
    """切换配色；已创建的窗口由主文件负责重建。"""
    global DARK
    DARK = bool(dark)
    C.clear()
    C.update(THEME_DARK if DARK else THEME_LIGHT)
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


def is_dark() -> bool:
    return DARK


# --------------------------------------------------------------------------
# DPI / 字体缩放
# --------------------------------------------------------------------------
_SCALE: float | None = None
_FONT_SCALE: float = 1.0


def _system_scale() -> float:
    """返回系统 DPI 缩放（1.0 = 96dpi）。"""
    global _SCALE
    if _SCALE is not None:
        return _SCALE
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hdc = user32.GetDC(0)
        dpi = ctypes.WinDLL("gdi32").GetDeviceCaps(hdc, 88)   # LOGPIXELSX
        user32.ReleaseDC(0, hdc)
        _SCALE = max(1.0, dpi / 96.0)
    except Exception:
        _SCALE = 1.0
    return _SCALE


def S(value: float) -> int:
    """逻辑像素 → 物理像素。"""
    return int(round(value * _system_scale()))


def F(logical: float) -> int:
    """逻辑字号（参照 14px 正文）→ Tk 需要的负数字号。"""
    return -max(9, int(round(logical * _system_scale() * _FONT_SCALE)))


def set_font_scale(value: float) -> None:
    """0.8 ~ 1.5 的全局字号倍率。"""
    global _FONT_SCALE
    try:
        _FONT_SCALE = min(1.5, max(0.8, float(value)))
    except Exception:
        _FONT_SCALE = 1.0
