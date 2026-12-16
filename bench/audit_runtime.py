"""运行时自检：把关键路径都跑一遍，报告问题。"""
import json
import os
import queue
import sys
import time
import traceback

sys.path.insert(0, r"D:\ProjectsHere_MMe\SnapAsk")

from PIL import Image  # noqa: E402
import tkinter as tk  # noqa: E402

import ask_screen as A  # noqa: E402

# AUDIT_GUARD：审计只读写临时副本，绝不碰用户的 config.json / history.jsonl
import shutil as _shutil
import tempfile as _tempfile
from pathlib import Path as _Path

_tmpdir = _Path(_tempfile.mkdtemp(prefix="snapask_audit_"))
try:
    if A.CONFIG_PATH.exists():
        _shutil.copy2(A.CONFIG_PATH, _tmpdir / "config.json")
    if A.HISTORY_PATH.exists():
        _shutil.copy2(A.HISTORY_PATH, _tmpdir / "history.jsonl")
except Exception:
    pass
A.CONFIG_PATH = _tmpdir / "config.json"
A.HISTORY_PATH = _tmpdir / "history.jsonl"

A.enable_dpi_awareness()
root = tk.Tk()
root.withdraw()
A.setup_named_fonts()

problems = []
notes = []


def check(name, fn):
    try:
        fn()
        print(f"[OK ] {name}")
    except Exception as exc:
        problems.append((name, f"{type(exc).__name__}: {exc}"))
        print(f"[ERR] {name}: {type(exc).__name__}: {exc}")
        notes.append(traceback.format_exc())


class FakeClient:
    model = "deepseek-flash"

    def __init__(self, fail_first=False):
        self.calls = 0
        self.fail_first = fail_first

    def chat_stream(self, messages, on_delta=None, cancel=None):
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise A.ApiError("请求超时 —— 测试用")
        on_delta("回答内容")
        return "回答内容", {"total_tokens": 10}


class FakeApp:
    apply_theme_live = A.App.apply_theme_live
    _stats_event = lambda self, k: None

    def __init__(self, root):
        self.cfg = A.load_config()
        self.root = root
        self.key = "sk-test"
        self.q = queue.Queue()
        self.stats = A.Stats()
        self.initial_prompt = "测试"
        self.win = None
        self.client = FakeClient()

    def toast(self, m, **k):
        pass

    def rebind_hotkeys(self):
        pass


app = FakeApp(root)

# 1. 包注入是否生效
def t_inject():
    from snapask import windows as W
    for name in ("PillButton", "remember_position", "make_draggable",
                 "ACHIEVEMENTS", "history_load"):
        assert hasattr(W, name), f"{name} 未注入"
check("snapask.windows 依赖注入", t_inject)


# 2. 所有窗口能创建 / 显示 / 销毁
def t_windows():
    classes = ["SettingsWindow", "AchievementsWindow", "PresetWindow",
               "HotkeyWindow", "HistoryWindow", "LongShotPreview"]
    for name in classes:
        cls = getattr(A, name)
        if name == "LongShotPreview":
            w = cls(root, app, Image.new("RGB", (400, 1800), "#fff"),
                    (100, 100, 500, 500), lambda i: None, lambda b: None)
        else:
            w = cls(root, app)
        t0 = time.time()
        while time.time() - t0 < 0.3:
            root.update()
            time.sleep(0.01)
        assert w.winfo_ismapped(), f"{name} 没显示"
        assert w.winfo_width() > 100, f"{name} 宽度异常 {w.winfo_width()}"
        w.destroy()
        root.update()
check("六个窗口创建/显示/销毁", t_windows)


# 3. 设置面板分页切换
def t_tabs():
    w = A.SettingsWindow(root, app)
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    heights = {}
    for _ in range(2):
        for key in ("acct", "look", "behave", "other"):
            w._show_page(key)
            root.update()
            heights[key] = w.winfo_height()
    assert all(h > 200 for h in heights.values()), heights
    assert w.winfo_ismapped()
    w.destroy()
    root.update()
check("设置分页切换（两轮）", t_tabs)


# 4. 结果窗口 + 失败重试
def t_retry():
    client = FakeClient(fail_first=True)
    w = A.ResultWindow(root, app, Image.new("RGB", (200, 150)), app.cfg,
                       client, bbox=(0, 0, 200, 150))
    app.win = w
    t0 = time.time()
    while time.time() - t0 < 0.5:
        root.update()
        time.sleep(0.01)
    # 手工触发一次发送（用假客户端）
    w.messages = [{"role": "user", "content": [{"type": "text", "text": "问题"}]}]
    w._last_turn = ("问题", [], False)
    w.busy = False
    w.fail("请求超时 —— 测试用")
    root.update()
    assert w._retry_btn.winfo_ismapped(), "重试按钮没出现"
    w._retry()
    t0 = time.time()
    while time.time() - t0 < 1.2:
        root.update()
        time.sleep(0.02)
    # 用户消息不应重复堆积
    users = [m for m in w.messages if m.get("role") == "user"]
    same_q = 0
    for m in users:
        c = m.get("content")
        if isinstance(c, list) and any(p.get("text") == "问题" for p in c):
            same_q += 1
    assert same_q == 1, f"同一问句在 messages 里出现 {same_q} 次"
    w.close()
    root.update()
check("失败重试路径", t_retry)


# 5. 贴图窗口
def t_pin():
    w = A.PinWindow(root, Image.new("RGB", (120, 90), "#eef"))
    root.update()
    assert w in A._PINNED, "贴图未登记"
    w.close()
    root.update()
    assert w not in A._PINNED, "贴图未注销"
check("贴图窗口", t_pin)


# 6. 提示条
def t_tooltip():
    lbl = tk.Label(root, text="测试")
    tip = A.ToolTip(lbl, "提示文字")
    root.update()
    tip._hide()          # ToolTip 是普通对象，没有 destroy
check("提示条创建", t_tooltip)


# 7. 剪贴板：序列号未变时不该抓图
def t_clip():
    calls = {"n": 0}
    orig_grab = A.ImageGrab.grabclipboard

    def fake_grab():
        calls["n"] += 1
        return Image.new("RGB", (100, 80), "#fff")

    A.ImageGrab.grabclipboard = fake_grab
    A.USER32.GetClipboardSequenceNumber = lambda: 777
    stub = A.App.__new__(A.App)
    stub.cfg = dict(A.DEFAULTS)
    stub.cfg["clipboard_watch"] = True
    stub.askbar = None
    stub.overlay = None
    stub._capturing = False
    stub._closing = False
    stub._clip_seq = 777
    stub._clip_seen = "x"
    stub.root = root
    stub.q = queue.Queue()
    stub.toast = lambda *a, **k: None
    stub._open_askbar_from_clip = lambda img: calls.__setitem__("opened", True)
    stub._clip_signature = lambda img: "sig"
    A.App._clip_tick(stub)
    root.update()
    assert calls["n"] == 0, f"剪贴板没变还是抓了 {calls['n']} 次"
    # 序列号变化 -> 应抓一次
    A.USER32.GetClipboardSequenceNumber = lambda: 778
    A.App._clip_tick(stub)
    root.update()
    assert calls["n"] == 1, f"序列号变化后抓图次数 = {calls['n']}"
    A.ImageGrab.grabclipboard = orig_grab
check("剪贴板序列号短路", t_clip)


# 8. 历史裁剪
def t_hist():
    p = A.HISTORY_PATH
    orig = p.read_text(encoding="utf-8") if p.exists() else ""
    old_max = A.HISTORY_MAX
    A.HISTORY_MAX = 3
    for i in range(6):
        A.history_append({"q": f"t{i}"})
    A._trim_history(force=True)      # 批量检查：默认每 25 次才扫一次
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3, f"历史条数 {len(lines)}"
    p.write_text(orig, encoding="utf-8")
    A.HISTORY_MAX = old_max
check("历史上限裁剪", t_hist)


# 9. 主题切换（带设置面板）
def t_theme():
    w = A.SettingsWindow(root, app)
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    app.apply_theme_live(True)
    t0 = time.time()
    while time.time() - t0 < 1.0:
        root.update()
        time.sleep(0.02)
    panels = [c for c in root.winfo_children() if isinstance(c, A.SettingsWindow)]
    assert len(panels) == 1, f"设置面板数量 {len(panels)}"
    assert panels[0].cget("bg") == A.THEME_DARK["window"]
    panels[0].destroy()
    A.set_theme(False)
    root.update()
check("主题切换 + 设置面板重建", t_theme)


# 10. 增量渲染
def t_render():
    w = A.ResultWindow(root, app, Image.new("RGB", (100, 80)), app.cfg,
                       FakeClient(), bbox=(0, 0, 100, 80))
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    v = w.view
    v._streaming = True
    doc = ""
    for i in range(30):
        doc += "普通文字。"
        v.render(doc)
    body = v.text.get("1.0", "end-1c")
    assert body.strip().endswith("普通文字。"), "增量渲染内容缺失"
    v._streaming = False
    v.render(doc)
    v._streaming = True
    v.render(doc + "\n- 列表项\n")
    rendered = v.text.get("1.0", "end-1c")
    assert "列表项" in rendered, "结构行未渲染"
    assert "\u2022" in rendered or "- " in rendered, "项目符号没渲染出来"
    v._streaming = False
    w.close()
    root.update()
check("增量渲染 + 结构回退", t_render)

# 11. 长对话只保留最近两张图
def t_trim():
    w = A.ResultWindow(root, app, Image.new("RGB", (100, 80)), app.cfg,
                       FakeClient(), bbox=(0, 0, 100, 80))
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    img_part = lambda: {"type": "image_url",
                        "image_url": {"url": "data:image/png;base64,AAAA"}}
    w.messages = [
        {"role": "user", "content": [{"type": "text", "text": "q1"}, img_part()]},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": [{"type": "text", "text": "q2"}, img_part()]},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": [{"type": "text", "text": "q3"}, img_part()]},
    ]
    w._trim_old_images()
    with_img = [m for m in w.messages
                if isinstance(m.get("content"), list)
                and any(p.get("type") == "image_url" for p in m["content"])]
    assert len(with_img) == 2, f"保留图片的消息数 = {len(with_img)}"
    w.close()
    root.update()
check("长对话图片裁剪（保留最近 2 张）", t_trim)


# 12. 提问条 + 遮罩
def t_askbar_overlay():
    cfg = dict(A.DEFAULTS)
    cfg["askbar_idle_sec"] = 25
    bar = A.AskBar(root, Image.new("RGB", (300, 200), "#dde"), (300, 300, 900, 560),
                   on_submit=lambda q: None, on_cancel=lambda: None,
                   presets=list(cfg.get("ask_presets") or []),
                   client=FakeClient(), cfg=cfg)
    t0 = time.time()
    while time.time() - t0 < 0.5:
        root.update()
        time.sleep(0.01)
    assert bar._idle_sec == 25, f"闲置秒数 {bar._idle_sec}"
    assert bar.winfo_width() > 200
    bar._cancel()
    root.update()

    ov = A.CaptureOverlay(root)
    ov.show_dim(on_done=lambda b: None, on_cancel=lambda: None)
    root.update()
    assert ov._active, "遮罩未激活"
    assert not ov.guides_on, "十字线应默认关闭"
    assert ov.canvas.cget("cursor") == "crosshair", "光标不是 crosshair"
    ov._hide_self()
    root.update()
    ov.destroy()
check("提问条 + 遮罩快速显示", t_askbar_overlay)


# 13. 配置读写不丢字段
def t_cfg():
    cfg = A.load_config()
    key = cfg.get("api_key") or ""
    before = dict(cfg)
    A.save_config(cfg)
    again = A.load_config()
    assert again.get("api_key", "") == key, "API Key 读写丢失"
    assert set(before).issubset(set(again)), "配置字段丢失"
check("配置读写往返", t_cfg)

print()
if problems:
    print(f"发现 {len(problems)} 个问题：")
    for name, msg in problems:
        print(f"  - {name}: {msg}")
else:
    print("全部通过，未发现异常")

root.destroy()
sys.exit(1 if problems else 0)
