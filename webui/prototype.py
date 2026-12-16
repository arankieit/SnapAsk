"""截问 SnapAsk · Web UI 原型（结果窗口）

运行：
    python webui/prototype.py            交互演示
    python webui/prototype.py --selftest 自动检查 + 截图（开发自测用）

不依赖 Tk。窗口用 pywebview（Windows 上是 WebView2）加载本目录的
index.html / style.css / app.js；数据流式推送仍由 Python 负责。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

import webview

BASE = Path(__file__).resolve().parent
ASSETS = BASE / "assets"
APP_TITLE = "截问 SnapAsk · Web 原型"
INITIAL_MD = """## 结论

截图里的报错发生在**请求建立连接**的阶段，不是模型返回的内容有问题。先检查本机网络和代理设置。

### 排查步骤

1. **确认模型接口可达**：在终端里跑一下下面的脚本
2. **检查代理是否生效**：如果系统代理开启了，但终端没有继承，请显式设置 `HTTPS_PROXY`
3. **确认 API Key 没有被清空**：打开设置 → 账户，重新填写

### 快速验证

```python
import requests

r = requests.head("https://api.deepseek.com", timeout=8)
print(r.status_code)
```

> 如果这条命令也超时，基本可以确定是本机网络或代理的问题，而不是应用本身。

| 检查项 | 预期结果 |
| --- | --- |
| 接口可达 | 返回 `200 OK` |
| 代理生效 | 终端里能看到代理地址 |
| API Key | 保存后显示结尾 4 位 |

### 下一步

如果需要，我可以继续帮你：

- 写一个一键检测网络和 Key 的脚本
- 把代理设置整理成可直接运行的命令
- 检查截图里其他可能的报错
"""

FOLLOWUP_MD = """## 简短总结

- 报错发生在**连接阶段**，和模型输出无关
- 优先检查：网络可达性、代理、API Key
- 先跑 `curl.exe -I https://api.deepseek.com` 确认接口返回 `200`
- 确认无误后重新截图提问即可

需要的话，我可以把检测步骤写成一个 PowerShell 脚本。
"""

STOPPED_MD = """## 已停止

生成被手动停止了。可以继续追问，或者重新截一张图。
"""

# --------------------------------------------------------------------------
# Win32 剪贴板 / 窗口（仅原型自测用）
# --------------------------------------------------------------------------
USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

KERNEL32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
KERNEL32.GlobalAlloc.restype = wintypes.HGLOBAL
KERNEL32.GlobalLock.argtypes = [wintypes.HGLOBAL]
KERNEL32.GlobalLock.restype = ctypes.c_void_p
KERNEL32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
KERNEL32.GlobalUnlock.restype = wintypes.BOOL
USER32.OpenClipboard.argtypes = [wintypes.HWND]
USER32.OpenClipboard.restype = wintypes.BOOL
USER32.EmptyClipboard.restype = wintypes.BOOL
USER32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
USER32.SetClipboardData.restype = wintypes.HANDLE
USER32.GetClipboardData.argtypes = [wintypes.UINT]
USER32.GetClipboardData.restype = wintypes.HANDLE
USER32.CloseClipboard.restype = wintypes.BOOL
USER32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
USER32.FindWindowW.restype = wintypes.HWND


def set_clipboard_text(text: str) -> None:
    """把文本放到 Windows 剪贴板（CF_UNICODETEXT）。"""
    data = (text + "\0").encode("utf-16-le")
    hmem = KERNEL32.GlobalAlloc(0x0002, len(data))    # GMEM_MOVEABLE
    if not hmem:
        return
    ptr = KERNEL32.GlobalLock(hmem)
    if ptr:
        ctypes.memmove(ptr, data, len(data))
        KERNEL32.GlobalUnlock(hmem)
    if not USER32.OpenClipboard(None):
        return
    try:
        USER32.EmptyClipboard()
        USER32.SetClipboardData(13, hmem)             # CF_UNICODETEXT
    finally:
        USER32.CloseClipboard()


def get_clipboard_text() -> str:
    if not USER32.OpenClipboard(None):
        return ""
    try:
        handle = USER32.GetClipboardData(13)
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


def grab_window(title: str, out_path: str) -> bool:
    """按标题找窗口并截图（用于开发自测）。"""
    from PIL import ImageGrab

    hwnd = USER32.FindWindowW(None, title)
    if not hwnd:
        return False
    # 置顶，避免被其它窗口挡住
    USER32.SetWindowPos(hwnd, -1, 0, 0, 0, 0,
                        0x0001 | 0x0002 | 0x0010)     # NOSIZE|NOMOVE|NOACTIVATE
    rect = wintypes.RECT()
    USER32.GetWindowRect(hwnd, ctypes.byref(rect))
    try:
        img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                             all_screens=True)
        img.save(out_path)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# 后端 API：窗口控制 / 剪贴板 / 假流式推送
# --------------------------------------------------------------------------
class Api:
    def __init__(self) -> None:
        self._window = None      # 不要用公开属性，否则 pywebview 会递归遍历 Window 对象
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._streaming = False
        self._started = False
        self._maximized = False

    # ---- JS -> Python ----
    def ready(self) -> bool:
        if not self._started:
            self._started = True
            self._start_stream(INITIAL_MD, prompt_tokens=235)
        return True

    def send(self, question: str) -> bool:
        with self._lock:
            if self._streaming:
                return False
        self._start_stream(FOLLOWUP_MD, prompt_tokens=310, question=question or "",
                           followup=True)
        return True

    def stop(self) -> bool:
        self._stop.set()
        return True

    def copy_text(self, text: str) -> bool:
        set_clipboard_text(text or "")
        return True

    def minimize(self) -> bool:
        try:
            self._window.minimize()
        except Exception:
            pass
        return True

    def toggle_maximize(self) -> bool:
        # 无边框窗口下 pywebview 的 state 不一定反映最大化，这里自己记一个标记
        try:
            if getattr(self, "_maximized", False):
                self._window.restore()
                self._maximized = False
            else:
                self._window.maximize()
                self._maximized = True
        except Exception:
            pass
        return True

    def close(self) -> bool:
        try:
            self._window.destroy()
        except Exception:
            pass
        return True

    # ---- 内部：假流式 ----
    def _start_stream(self, md: str, prompt_tokens: int, question: str = "",
                      followup: bool = False, stopped_md: str = STOPPED_MD) -> None:
        with self._lock:
            self._streaming = True
        self._stop.clear()
        threading.Thread(
            target=self._run_stream,
            args=(md, prompt_tokens, question, followup, stopped_md),
            daemon=True,
        ).start()

    def _eval(self, js: str) -> None:
        try:
            if self._window is not None:
                self._window.evaluate_js(js)
        except Exception:
            pass

    def _run_stream(self, md: str, prompt_tokens: int, question: str,
                    followup: bool, stopped_md: str = STOPPED_MD) -> None:
        started = time.time()
        self._eval("window.__streamStart(" + json.dumps(
            {"followup": bool(followup), "question": question},
            ensure_ascii=False) + ")")
        total = 2.4 if not followup else 1.4
        chunk = 6
        pieces = max(1, (len(md) + chunk - 1) // chunk)
        delay = total / pieces
        i = 0
        try:
            while i < len(md):
                if self._stop.is_set():
                    break
                piece = md[i:i + chunk]
                i += chunk
                self._eval("window.__streamDelta(" + json.dumps(piece, ensure_ascii=False) + ")")
                time.sleep(delay if delay > 0 else 0.001)
            stopped = self._stop.is_set()
            if stopped:
                # 停止后补一小段提示，模拟真实中断
                self._eval("window.__streamDelta(" + json.dumps(stopped_md, ensure_ascii=False) + ")")
                time.sleep(0.02)
            elapsed = round(time.time() - started, 1)
            usage = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": max(1, int(len(md[:i]) / 3)),
            }
            self._eval("window.__streamEnd(" + json.dumps(
                {"stopped": stopped, "usage": usage, "elapsed": elapsed},
                ensure_ascii=False) + ")")
        finally:
            with self._lock:
                self._streaming = False


# --------------------------------------------------------------------------
# 自测：在真实 WebView2 窗口里跑一遍关键交互
# --------------------------------------------------------------------------
def wait_js(window: webview.Window, expr: str, timeout: float = 20.0,
            interval: float = 0.08):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            val = window.evaluate_js(expr)
            if val:
                return val
        except Exception:
            pass
        time.sleep(interval)
    return None


def js_json(window: webview.Window, expr: str):
    try:
        raw = window.evaluate_js("JSON.stringify(" + expr + ")")
    except Exception:
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def run_selftest(window: webview.Window, shots_dir: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    results = {"ok": False, "checks": {}, "shots": {}}
    shots = Path(shots_dir)
    shots.mkdir(parents=True, exist_ok=True)
    print("[selftest] starting")

    if not wait_js(window, "!!window.__ready", 20):
        print("[selftest] page did not become ready")
    if not wait_js(window, "!!(window.__state && window.__state().done && window.__state().turn >= 1)", 25):
        print("[selftest] initial stream did not finish")
    time.sleep(0.5)

    initial = js_json(window, """({
        title: document.querySelector('.brand span').textContent,
        theme: document.documentElement.dataset.theme,
        h2: document.querySelectorAll('#answer h2').length,
        h3: document.querySelectorAll('#answer h3').length,
        tables: document.querySelectorAll('#answer table').length,
        codeBlocks: document.querySelectorAll('#answer pre').length,
        copyButtons: document.querySelectorAll('#answer pre .copy-btn').length,
        status: document.getElementById('statusText').textContent,
        model: document.getElementById('modelLabel').textContent,
        state: window.__state()
    })""")
    results["checks"]["initial"] = initial

    window.evaluate_js("""(() => {
        const c = document.getElementById('content');
        const old = c.style.scrollBehavior;
        c.style.scrollBehavior = 'auto';
        c.scrollTop = 0;
        c.style.scrollBehavior = old;
        return true;
    })()""")
    time.sleep(0.25)
    if grab_window(APP_TITLE, str(shots / "01-dark.png")):
        results["shots"]["dark"] = str(shots / "01-dark.png")

    # ---- 主题切换 ----
    theme_before = initial["theme"] if initial else None
    window.evaluate_js("document.getElementById('btnTheme').click(); true")
    time.sleep(0.55)
    theme_after = window.evaluate_js("document.documentElement.dataset.theme")
    results["checks"]["theme"] = {"before": theme_before, "after": theme_after}
    if grab_window(APP_TITLE, str(shots / "02-light.png")):
        results["shots"]["light"] = str(shots / "02-light.png")

    # ---- 设置抽屉 ----
    window.evaluate_js("document.getElementById('btnSettings').click(); true")
    time.sleep(0.5)
    drawer_open = bool(window.evaluate_js("document.getElementById('drawer').classList.contains('open')"))
    if grab_window(APP_TITLE, str(shots / "03-drawer.png")):
        results["shots"]["drawer"] = str(shots / "03-drawer.png")
    window.evaluate_js("document.getElementById('btnDrawerClose').click(); true")
    time.sleep(0.35)
    results["checks"]["drawerOpen"] = drawer_open

    # ---- 复制代码 ----
    set_clipboard_text("SNAPASK-WEBUI-SENTINEL")
    window.evaluate_js(
        "document.querySelector('#answer pre .copy-btn')?.click(); true")
    copied = ""
    deadline = time.time() + 2.5
    while time.time() < deadline:
        copied = get_clipboard_text()
        if copied and copied != "SNAPASK-WEBUI-SENTINEL":
            break
        time.sleep(0.08)
    results["checks"]["copyCode"] = {
        "changed": bool(copied) and copied != "SNAPASK-WEBUI-SENTINEL",
        "containsRequests": "requests" in copied,
        "length": len(copied),
    }

    # ---- 选中文字 -> 引用 ----
    window.evaluate_js("""(() => {
        const p = document.querySelector('#answer p');
        if (!p) return false;
        const r = document.createRange();
        r.selectNodeContents(p);
        const s = window.getSelection();
        s.removeAllRanges();
        s.addRange(r);
        document.getElementById('answer').dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
        return true;
    })()""")
    time.sleep(0.25)
    sel_visible = bool(window.evaluate_js("document.getElementById('selbar').classList.contains('show')"))
    quote_ok = False
    if sel_visible:
        window.evaluate_js("document.getElementById('selbar').click(); true")
        time.sleep(0.15)
        quote_ok = bool(window.evaluate_js("!document.getElementById('quoteBar').hidden"))
        window.evaluate_js("document.getElementById('quoteClose').click(); true")
    results["checks"]["selectionQuote"] = {"selbar": sel_visible, "quoteBar": quote_ok}

    # ---- 追问（完整跑完） ----
    window.evaluate_js("""(() => {
        const i = document.getElementById('input');
        i.value = '再给我一个简短总结';
        document.getElementById('btnSend').click();
        return true;
    })()""")
    wait_js(window, "!!(window.__state && window.__state().turn >= 2 && window.__state().done && !window.__state().streaming)", 20)
    time.sleep(0.4)
    follow = js_json(window, """({
        turn: window.__state().turn,
        turnHeaderVisible: !document.getElementById('turnHeader').hidden,
        turnQuestion: document.getElementById('turnQuestion').textContent,
        status: document.getElementById('statusText').textContent,
        streaming: window.__state().streaming
    })""")
    results["checks"]["followup"] = follow

    # ---- 发送后中途停止 ----
    window.evaluate_js("""(() => {
        const i = document.getElementById('input');
        i.value = '这次我要中途停止';
        document.getElementById('btnSend').click();
        return true;
    })()""")
    wait_js(window, "!!(window.__state && window.__state().turn >= 3 && window.__state().streaming)", 10)
    time.sleep(0.3)
    window.evaluate_js("document.getElementById('btnSend').click(); true")
    wait_js(window, "!!(window.__state && window.__state().done && !window.__state().streaming)", 10)
    time.sleep(0.35)
    stopped = js_json(window, """({
        status: document.getElementById('statusText').textContent,
        streaming: window.__state().streaming,
        stopped: window.__state().stopped,
        sendButtonStreaming: document.getElementById('btnSend').classList.contains('streaming')
    })""")
    results["checks"]["stop"] = stopped

    # ---- 成功条件 ----
    ok = True
    def need(cond, msg):
        nonlocal ok
        if not cond:
            ok = False
            results["checks"].setdefault("failed", []).append(msg)

    need(initial and initial["h2"] >= 1, "no h2 heading rendered")
    need(initial and initial["tables"] >= 1, "no table rendered")
    need(initial and initial["codeBlocks"] >= 1, "no code block rendered")
    need(initial and initial["copyButtons"] == initial["codeBlocks"], "copy buttons mismatch")
    need(initial and initial["status"].startswith("完成"), "initial status not finished")
    need(theme_after == ("light" if theme_before == "dark" else "dark"), "theme toggle failed")
    need(drawer_open, "settings drawer did not open")
    need(results["checks"]["copyCode"]["changed"] and results["checks"]["copyCode"]["containsRequests"],
         "copy code did not reach clipboard")
    need(sel_visible and quote_ok, "selection quote failed")
    need(follow and follow["turn"] >= 2 and follow["turnHeaderVisible"]
         and follow["status"].startswith("完成"), "follow-up failed")
    need(stopped and stopped["status"] == "已停止" and stopped["stopped"]
         and not stopped["sendButtonStreaming"], "stop failed")
    results["ok"] = ok

    print(json.dumps(results, ensure_ascii=False, indent=2))
    sys.stdout.flush()
    try:
        window.destroy()
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="SnapAsk Web UI prototype")
    parser.add_argument("--selftest", action="store_true", help="自动检查并退出")
    parser.add_argument("--shots", default=str(Path(tempfile.gettempdir()) / "snapask_webui_shots"),
                        help="selftest 截图目录")
    parser.add_argument("--debug", action="store_true", help="打开 WebView 调试/开发者工具")
    args = parser.parse_args()

    try:  # 让截图坐标 = 物理像素
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    api = Api()
    window = webview.create_window(
        APP_TITLE,
        url=str(BASE / "index.html"),
        width=980,
        height=690,
        min_size=(780, 520),
        frameless=True,
        easy_drag=False,
        text_select=True,
        background_color="#1b1d21",
        js_api=api,
    )
    api._window = window

    if args.selftest:
        watchdog = threading.Timer(70.0, lambda: (print("[selftest] TIMEOUT"), window.destroy()))
        watchdog.daemon = True
        watchdog.start()
        start_args = (run_selftest, (window, args.shots))
    else:
        start_args = (None, None)

    icon = ASSETS / "icon.ico"
    webview.start(
        func=start_args[0], args=start_args[1],
        debug=args.debug,
        private_mode=True,
        icon=str(icon) if icon.exists() else None,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
