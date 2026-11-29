"""截问 SnapAsk 的包结构。

目前拆出的模块：
- snapask.theme  配色、DPI 缩放、字号缩放

主程序仍然是仓库根的 ask_screen.py（作为入口，方便单文件分发与打包）。
"""
from .theme import (  # noqa: F401
    C,
    DARK,
    THEME_DARK,
    THEME_LIGHT,
    F,
    S,
    is_dark,
    on_theme_change,
    set_font_scale,
    set_theme,
)

__all__ = [
    "C",
    "DARK",
    "THEME_DARK",
    "THEME_LIGHT",
    "F",
    "S",
    "is_dark",
    "on_theme_change",
    "set_font_scale",
    "set_theme",
]
