"""运行时自检（第二部分）：交互链路 + 边界条件。"""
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


def check(name, fn):
    try:
        fn()
        print(f"[OK ] {name}")
    except Exception as exc:
        problems.append((name, f"{type(exc).__name__}: {exc}"))
        print(f"[ERR] {name}: {type(exc).__name__}: {exc}")
        print(traceback.format_exc(limit=3))


class FakeClient:
    model = "deepseek-flash"

    def chat_stream(self, messages, on_delta=None, cancel=None):
        return "好的", {"total_tokens": 1}

    def list_models(self):
        return ["deepseek-flash"]


class FakeApp:
    def __init__(self, root):
        self.cfg = A.load_config()
        self.root = root
        self.key = "sk-test"
        self.q = queue.Queue()
        self.stats = A.Stats()
        self.initial_prompt = "问题"
        self.win = None
        self.client = FakeClient()
        self.askbar = None
        self.overlay = None
        self.msgs = []

    def toast(self, m, **k):
        self.msgs.append(m)

    def _stats_event(self, k):
        pass


app = FakeApp(root)


# 1. 提问条闲置到点自动关
def t_idle():
    cfg = dict(A.DEFAULTS)
    cfg["askbar_idle_sec"] = 1
    closed = {}
    bar = A.AskBar(root, Image.new("RGB", (200, 200), "#dde"), (300, 300, 800, 500),
                   on_submit=lambda q: None,
                   on_cancel=lambda: closed.setdefault("c", True),
                   presets=[], client=FakeClient(), cfg=cfg)
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    bar._pointer_inside = lambda: False
    bar._last_touch = time.time() - 10
    bar._idle_tick()
    root.update()
    assert closed.get("c") is True, "闲置未触发关闭"
check("提问条闲置自动关闭", t_idle)


# 2. 框选完成 -> 提问条（ask_before_analyze 关 -> 直接分析）
def t_region():
    cfg = A.load_config()
    cfg["ask_before_analyze"] = False
    cfg["copy_image"] = False
    app.cfg = cfg
    stub = A.App.__new__(A.App)
    stub.cfg = cfg
    stub.root = root
    stub.q = queue.Queue()
    stub.client = FakeClient()
    stub.askbar = None
    stub.overlay = None
    stub.win = None
    stub.key = "sk-test"
    stub.initial_prompt = "这是什么意思？"
    stub._thumb_cache = None
    stub.stats = A.Stats()
    stub.askbar = None
    stub.toast = lambda *a, **k: None
    stub._stats_event = lambda k: None
    # 注意：把函数直接赋给实例属性不会绑定 self，这里显式包一层
    stub._open_result = lambda crop, bbox, question: A.App._open_result(
        stub, crop, bbox, question)
    stub._on_region_grabbed = lambda *a, **k: A.App._on_region_grabbed(
        stub, *a, **k)
    img = Image.new("RGB", (320, 200), "#eef")
    A.App._on_region_grabbed(stub, (100, 100, 420, 300), False, img)
    t0 = time.time()
    while time.time() - t0 < 0.6:
        root.update()
        time.sleep(0.01)
    assert stub.win is not None, "没有打开结果窗口"
    assert stub.win.image.size == (320, 200), "截图尺寸不对"
    stub.win.close()
    root.update()
check("框选 -> 结果窗口", t_region)


# 3. 标注窗口：画矩形 + 裁切 + 完成
def t_annotate():
    got = {}
    aw = A.AnnotateWindow(root, Image.new("RGB", (600, 400), "#fff"),
                          lambda im: got.setdefault("img", im))
    t0 = time.time()
    while time.time() - t0 < 0.5:
        root.update()
        time.sleep(0.01)
    class E:
        def __init__(self, x, y):
            self.x, self.y = x, y
    aw._set_tool("rect")
    aw._press(E(50, 50))
    aw._drag(E(200, 160))
    aw._release(E(200, 160))
    root.update()
    assert aw.shapes, "矩形没画上"
    aw._do_undo()
    root.update()
    assert not aw.shapes, "撤销没生效"
    aw._set_tool("crop")
    aw._press(E(40, 40))
    aw._release(E(340, 240))
    root.update()
    assert aw.base.size == (300, 200), f"裁切结果 {aw.base.size}"
    aw._done()
    root.update()
    assert got.get("img") is not None and got["img"].size == (300, 200)
check("标注：画矩形/撤销/裁切/完成", t_annotate)


# 4. Ollama 客户端在 cancel=None 时不该崩
def t_ollama():
    client = A.OllamaClient("http://127.0.0.1:11434", "x")
    conv = client._to_ollama([{"role": "user", "content": "hi"}])
    assert conv == [{"role": "user", "content": "hi"}]
    # 连不上应当抛 ApiError 而不是别的异常
    try:
        client.chat_stream([{"role": "user", "content": "hi"}], lambda s: None, None)
    except A.ApiError:
        pass
    except Exception as exc:
        raise AssertionError(f"抛了非 ApiError: {type(exc).__name__}: {exc}")
check("Ollama 兜底客户端", t_ollama)


# 5. 没有表格时导出 CSV 只提示
def t_csv():
    w = A.ResultWindow(root, app, Image.new("RGB", (100, 80)), app.cfg,
                       FakeClient(), bbox=(0, 0, 100, 80))
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    w.doc = "只有文字，没有表格"
    msgs = []
    w.app = type("X", (), {"toast": lambda self, m, **k: msgs.append(m),
                           "_stats_event": lambda self, k: None})()
    w.export_csv()
    assert msgs and "没有表格" in msgs[0], f"提示不对: {msgs}"
    w.close()
    root.update()
check("无表格时导出 CSV 的兜底", t_csv)


# 6. 搜索：找不到时不应崩
def t_search():
    w = A.ResultWindow(root, app, Image.new("RGB", (100, 80)), app.cfg,
                       FakeClient(), bbox=(0, 0, 100, 80))
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    w.doc = "这里有一段文字"
    w.view.render(w.doc)
    w._toggle_search(True)
    w.search_field.entry.insert(0, "不存在的词")
    w._on_search_type()
    root.update()
    assert "无" in w.search_count.cget("text"), w.search_count.cget("text")
    w._search_step(1)          # 没有命中时按下一个不应崩
    w._toggle_search(False)
    w.close()
    root.update()
check("搜索：无结果 / 空操作", t_search)


# 7. 窗口位置记忆的越界保护
def t_pos_guard():
    cfg = dict(A.DEFAULTS)
    cfg["win_pos"] = {"settings": [-9999, -9999]}
    fake = type("X", (), {"cfg": cfg})()
    w = A.SettingsWindow(root, fake)
    t0 = time.time()
    while time.time() - t0 < 0.4:
        root.update()
        time.sleep(0.01)
    assert w.winfo_x() > -500, f"窗口跑到屏幕外: {w.winfo_x()}"
    w.destroy()
    root.update()
check("窗口位置越界保护", t_pos_guard)

print()
print("全部通过，未发现异常" if not problems else f"发现 {len(problems)} 个问题：")
for name, msg in problems:
    print(f"  - {name}: {msg}")
root.destroy()
sys.exit(1 if problems else 0)
