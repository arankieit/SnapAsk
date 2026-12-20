"""snapask_web 的会话逻辑、窗口 API 与图片/剪贴板小工具。

这个模块只依赖现有的 ask_screen 后端（API 客户端、统计、历史、配置），
不创建 Tk 控件。
"""
from __future__ import annotations

import base64
import ctypes
import io
import json
import queue
import re
import threading
import time
import traceback
from ctypes import wintypes
from typing import Any

from PIL import Image

import ask_screen as core
from snapask.textutil import parse_json_loose

DEFAULTS = core.DEFAULTS
log = core.log


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def image_data_url(img: Image.Image, *, fmt: str = "PNG", max_side: int | None = None,
                   quality: int = 90) -> str:
    im = img
    if max_side and max(im.size) > max_side:
        im = im.copy()
        im.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    if fmt.upper() == "JPEG" or fmt.lower() == "jpg":
        im = im.convert("RGB")
        im.save(buf, "JPEG", quality=quality)
        mime = "image/jpeg"
    else:
        im.save(buf, "PNG", optimize=False)
        mime = "image/png"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def thumb_data_url(img: Image.Image, side: int = 96) -> str:
    im = img.copy()
    im.thumbnail((side, side), Image.LANCZOS)
    return image_data_url(im, fmt="JPEG", quality=78)


def data_url_to_image(url: str) -> Image.Image:
    url = (url or "").strip()
    if "," in url:
        url = url.split(",", 1)[1]
    return Image.open(io.BytesIO(base64.b64decode(url))).convert("RGB")


def image_for_model(img: Image.Image, limit: int) -> Image.Image:
    limit = max(200, int(limit or 1400))
    if max(img.size) <= limit:
        return img
    r = limit / max(img.size)
    return img.resize((max(1, int(img.width * r)), max(1, int(img.height * r))),
                      Image.LANCZOS)


_U = ctypes.WinDLL("user32", use_last_error=True)
_K = ctypes.WinDLL("kernel32", use_last_error=True)
_U.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_U.FindWindowW.restype = wintypes.HWND
_U.OpenClipboard.argtypes = [wintypes.HWND]
_U.OpenClipboard.restype = wintypes.BOOL
_U.EmptyClipboard.restype = wintypes.BOOL
_U.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_U.SetClipboardData.restype = wintypes.HANDLE
_U.CloseClipboard.restype = wintypes.BOOL
_K.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_K.GlobalAlloc.restype = wintypes.HGLOBAL
_K.GlobalLock.argtypes = [wintypes.HGLOBAL]
_K.GlobalLock.restype = ctypes.c_void_p
_K.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_K.GlobalUnlock.restype = wintypes.BOOL
_K.GlobalFree.argtypes = [wintypes.HGLOBAL]
_K.GlobalFree.restype = wintypes.HGLOBAL


def set_clipboard_text(text: str, owner=None) -> bool:
    data = (text or "").encode("utf-16-le") + b"\x00\x00"
    hmem = _K.GlobalAlloc(0x0002, len(data))
    if not hmem:
        return False
    try:
        ptr = _K.GlobalLock(hmem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            _K.GlobalUnlock(hmem)
        if not _U.OpenClipboard(owner):
            return False
        try:
            if not _U.EmptyClipboard() or not _U.SetClipboardData(13, hmem):
                return False
            hmem = None  # Windows owns the allocation after SetClipboardData succeeds.
            return True
        finally:
            _U.CloseClipboard()
    finally:
        if hmem:
            _K.GlobalFree(hmem)


def plain_answer(doc: str) -> str:
    """把 markdown 回答转成适合粘贴的纯文本：去掉记号，保留代码正文。"""
    lines, in_code = [], False
    for line in (doc or "").splitlines():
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
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_json_completion(data: Any) -> dict:
    if isinstance(data, dict):
        return data
    if isinstance(data, str):
        try:
            obj = parse_json_loose(data)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


# ---------------------------------------------------------------------------
# 窗口 API 基类
# ---------------------------------------------------------------------------

class WinRef:
    def __init__(self, kind: str, title: str, win, api):
        self.kind = kind
        self.title = title
        self.win = win
        self.api = api
        self.closed = False


class BaseApi:
    def __init__(self, app):
        self._app = app
        self._ref: WinRef | None = None
        self._maxed = False

    # 外观 / 主题 / 剪贴板 —— 所有窗口共用
    def appearance(self):
        return self._app.appearance()

    def toggle_theme(self):
        return self._app.toggle_theme()

    def copy_text(self, text):
        owner = _U.FindWindowW(None, self._ref.title) if self._ref else None
        return set_clipboard_text(str(text or ""), owner)

    def minimize(self):
        try:
            self._ref.win.minimize()
        except Exception:
            pass
        return True

    def toggle_maximize(self):
        try:
            if self._maxed:
                self._ref.win.restore()
                self._maxed = False
            else:
                self._ref.win.maximize()
                self._maxed = True
        except Exception:
            pass
        return True

    def close(self):
        try:
            hook = getattr(self._app, "window_closing", None)
            if callable(hook):
                hook(self._ref)
        except Exception:
            pass
        try:
            self._ref.win.destroy()
        except Exception:
            pass
        return True


# ---------------------------------------------------------------------------
# 结果会话
# ---------------------------------------------------------------------------

class ResultSession:
    def __init__(self, app, ref: WinRef, image: Image.Image | None = None,
                 text: str | None = None, bbox=None, question: str | None = None):
        self.app = app
        self.ref = ref
        self.cfg = app.cfg
        self.images: list[Image.Image] = [image] if image is not None else []
        self.pending: list[Image.Image] = []
        self.initial_text = (text or "").strip()
        self.bbox = bbox
        self.question = (question or "").strip() or str(
            self.cfg.get("prompt") or DEFAULTS["prompt"])
        self.messages: list[dict] = []
        self.doc = ""
        self.busy = False
        self.started = False
        self._closed = False
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._last_turn: dict | None = None
        self._turn_started = 0.0
        self._stopped = False
        self._usage: dict = {}

    # ---- 状态 ----
    def client(self):
        return self.app.ensure_ai_client()

    def model_name(self) -> str:
        client = self.app.client
        return str(getattr(client, "model", "") or self.cfg.get("model", ""))

    def thumbs_payload(self):
        total = len(self.images)
        pending_start = total - len(self.pending) if self.pending else total
        out = []
        for idx, im in enumerate(self.images):
            try:
                src = thumb_data_url(im)
            except Exception:
                src = ""
            out.append({"index": idx, "src": src, "pending": idx >= pending_start})
        return out

    def init_payload(self):
        return {
            "model": self.model_name(),
            "achv": self.app.achv_state(),
            "thumbs": self.thumbs_payload(),
            "doc": self.doc,
            "busy": self.busy,
            "question": self.question,
            "auto_fit": bool(self.cfg.get("auto_fit", True)),
        }

    # ---- 生命周期 ----
    def close(self):
        self._closed = True
        self._cancel.set()

    def start(self):
        if self.started:
            return {"ok": True}
        self.started = True
        return self._begin(self.question, first=True)

    def send(self, question: str):
        if self.busy:
            return {"error": "正在生成回答，请稍候"}
        answer_images = list(self.pending)
        if not question and not answer_images:
            return {"error": "先输入问题"}
        return self._begin(question, first=False)

    def retry(self):
        if self.busy:
            return {"error": "正在生成回答，请稍候"}
        last = self._last_turn
        if not last:
            return {"error": "没有可重试的请求"}
        return self._begin(last["question"], first=last["first"],
                           retry_payload=last)

    def stop(self):
        if not self.busy:
            return False
        self._cancel.set()
        return True

    def attach(self, image: Image.Image):
        if self.busy:
            return {"error": "正在回答，稍后再引用"}
        self.images.append(image)
        self.pending.append(image)
        self.app.push_result_thumbs(self)
        return {"ok": True}

    def remove_image(self, index: int):
        if self.busy:
            return {"error": "正在分析，完成后再删"}
        try:
            index = int(index)
        except Exception:
            return {"error": "索引错误"}
        if not (0 <= index < len(self.images)):
            return {"error": "图片不存在"}
        im = self.images[index]
        if any(im is p for p in self.pending):
            self.pending = [p for p in self.pending if p is not im]
        del self.images[index]
        self.app.push_result_thumbs(self)
        if not self.images:
            return {"ok": True, "message": "图片已全部删除，可以直接文字追问…"}
        return {"ok": True}

    # ---- 发起一轮 ----
    def _begin(self, question: str, first: bool = False,
               retry_payload: dict | None = None):
        if self._closed:
            return {"error": "窗口已关闭"}
        if self._lock.acquire(blocking=False) is False:
            return {"error": "正在准备…"}
        try:
            if self.busy:
                return {"error": "正在生成回答，请稍候"}
            client = self.client()
            if client is None:
                self.app.push(self.ref, "__rsError", {
                    "message": "还没有配置 DeepSeek API Key，请在设置里填写后再试。",
                    "retryable": False, "need_key": True, "doc": self.doc,
                })
                self.app.push(self.ref, "__rsToast", "请先在设置里配置 API Key")
                return {"error": "未配置 API Key"}
            if retry_payload:
                images = list(retry_payload.get("images") or [])
                marker = retry_payload.get("marker") or ""
                first_flag = bool(retry_payload.get("first"))
                use_initial_text = bool(retry_payload.get("use_initial_text"))
            else:
                if first:
                    images = list(self.images)
                    marker = ""
                    first_flag = True
                    use_initial_text = bool(self.initial_text)
                else:
                    images = list(self.pending)
                    self.pending.clear()
                    label = "追加图片" if images else "追问"
                    marker = f"\n\n**▸ {label}：** {question}\n\n"
                    first_flag = False
                    use_initial_text = False

            # 敏感信息打码（图片不参与，和原逻辑一致）
            initial_text = self.initial_text if use_initial_text else ""
            if self.cfg.get("privacy_mask", True):
                try:
                    if question:
                        question, redacted = core.redact_sensitive(question)
                    else:
                        redacted = []
                    if initial_text:
                        initial_text, redacted_text = core.redact_sensitive(initial_text)
                        redacted = list(redacted or []) + list(redacted_text or [])
                    if redacted:
                        self.app.push(self.ref, "__rsToast",
                                      "已自动打码：" + "、".join(sorted(set(redacted))))
                except Exception:
                    log("敏感信息打码失败：\n" + traceback.format_exc())

            parts: list[dict] = []
            if initial_text:
                parts.append({"type": "text",
                              "text": "以下是从剪贴板复制的内容：\n\n" + initial_text})
            if question:
                parts.append({"type": "text", "text": question})
            for im in images:
                try:
                    parts.append({"type": "image_url", "image_url": {
                        "url": core.image_to_data_url(
                            image_for_model(im, int(self.cfg.get("image_max_px", 1400) or 1400))),
                        "detail": "original"}})
                except Exception:
                    log("图片编码失败：\n" + traceback.format_exc())
            if not parts and not images:
                return {"error": "先输入问题"}

            persona_name = str(self.cfg.get("persona") or "正经")
            persona_prompt = (self.cfg.get("personas") or {}).get(persona_name, "")
            if persona_prompt and not any(m.get("role") == "system" for m in self.messages):
                self.messages.insert(0, {"role": "system", "content": persona_prompt})

            backup_doc = self.doc
            backup_len = len(self.messages)
            retrying_answer = bool(retry_payload and retry_payload.get("complete"))
            if retrying_answer:
                previous = self.messages[retry_payload["offset"]:]
                del self.messages[retry_payload["offset"]:]
                self.doc = retry_payload["prefix"]
            self.messages.append({"role": "user", "content": parts})
            try:
                self._trim_old_images()
            except Exception:
                pass

            self._last_turn = {
                "prefix": self.doc, "offset": len(self.messages) - 1,
                "question": question, "images": images, "marker": marker,
                "first": first_flag, "use_initial_text": use_initial_text,
            }
            if marker:
                self.doc += marker
            self.busy = True
            self._stopped = False
            self._usage = {}
            self._turn_started = time.time()
            self._cancel = threading.Event()
            self._usage = {}
            self.app.push(self.ref, "__rsStart", {"marker": marker, "doc": self.doc})
            if not retry_payload:
                self.app.push_result_thumbs(self)
            delta_q: queue.Queue = queue.Queue()
            flush_end = threading.Event()
            discard = {"v": False}

            def flush_loop():
                while True:
                    try:
                        piece = delta_q.get(timeout=0.035)
                    except queue.Empty:
                        if flush_end.is_set():
                            break
                        continue
                    items = [piece]
                    while True:
                        try:
                            items.append(delta_q.get_nowait())
                        except queue.Empty:
                            break
                    if discard["v"] or self._closed:
                        continue
                    text = "".join(items)
                    self.app.push(self.ref, "__rsDelta", text)
                    if self.cfg.get("typing_sound") and text.strip():
                        now = time.perf_counter()
                        if now - getattr(self, "_sound_t", 0.0) > 0.06:
                            self._sound_t = now
                            try:
                                core.play_click()
                            except Exception:
                                pass

            flush_thread = threading.Thread(target=flush_loop, daemon=True)
            flush_thread.start()

            def on_delta(piece: str):
                if not piece or self._closed:
                    return
                with self._lock:
                    self.doc += piece
                delta_q.put(piece)

            def fail_backend(message: str, need_key: bool = False,
                             retryable: bool | None = None):
                discard["v"] = True
                flush_end.set()
                try:
                    flush_thread.join(timeout=3)
                except Exception:
                    pass
                if retrying_answer:
                    self.messages[retry_payload["offset"]:] = previous
                    self._last_turn = retry_payload
                else:
                    self.messages[backup_len:] = []
                self.doc = backup_doc
                self.busy = False
                self._stopped = False
                if retryable is None:
                    retryable = any(k in message for k in (
                        "超时", "连接", "网络", "服务端", "繁忙", "网关", "太频繁", "HTTP 5"))
                if not self._closed:
                    self.app.push(self.ref, "__rsError", {
                        "message": message, "retryable": bool(retryable),
                        "need_key": bool(need_key), "doc": self.doc,
                    })

            def worker():
                try:
                    text, usage = client.chat_stream(
                        self.messages, on_delta=on_delta, cancel=self._cancel)
                except core.ApiError as exc:
                    msg = str(exc)
                    fail_backend(msg, need_key=("API Key" in msg or "401" in msg))
                    return
                except Exception as exc:  # noqa: BLE001
                    log("结果生成异常：\n" + traceback.format_exc())
                    fail_backend(f"意外错误：{exc}")
                    return
                if self._closed:
                    flush_end.set()
                    self.busy = False
                    return
                flush_end.set()
                try:
                    flush_thread.join(timeout=3)
                except Exception:
                    pass
                text = text or ""
                self.messages.append({"role": "assistant", "content": text})
                self._last_turn["complete"] = True
                self._usage = usage or {}
                stopped = bool(self._cancel.is_set())
                self._stopped = stopped
                dt = time.time() - self._turn_started
                bits = [("已停止 · %.1fs" if stopped else "完成 · %.1fs") % dt]
                if usage:
                    bits.append(f"输入 {usage.get('prompt_tokens', '?')} · 输出 "
                                f"{usage.get('completion_tokens', '?')} tokens")
                self.app.save_result_history(self, text)
                self.busy = False
                if not self._closed:
                    self.app.push(self.ref, "__rsEnd", {
                        "status": "   ".join(bits), "stopped": stopped,
                    })

            threading.Thread(target=worker, daemon=True).start()
            return {"ok": True}
        finally:
            self._lock.release()

    def _trim_old_images(self, keep_user_msgs: int = 2) -> None:
        user_seen = 0
        for msg in reversed(self.messages):
            if msg.get("role") != "user":
                continue
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            if not any(p.get("type") == "image_url" for p in content):
                continue
            user_seen += 1
            if user_seen <= keep_user_msgs:
                continue
            kept = [p for p in content if p.get("type") != "image_url"]
            kept.append({"type": "text",
                         "text": "（早前附带的截图已省略，需要重看请重新截图）"})
            msg["content"] = kept


# ---------------------------------------------------------------------------
# 页面 API
# ---------------------------------------------------------------------------

class ResultApi(BaseApi):
    def init(self):
        s = self._app.result_session
        if s is None:
            return None
        return s.init_payload()

    def start(self):
        s = self._app.result_session
        if s is None:
            return False
        return s.start()

    def settings_rpc(self, name, args=None):
        return self._app.settings_rpc(str(name or ""), args)

    def send(self, question, quote="", force=False):
        return self._app.result_send(str(question or ""), str(quote or ""), bool(force))

    def stop(self):
        return self._app.result_stop()

    def retry(self):
        return self._app.result_retry()

    def attach(self):
        return self._app.result_attach()

    def preview_image(self, index):
        return self._app.result_open_preview(index)

    def remove_image(self, index):
        return self._app.result_remove_image(index)

    def fit_window(self, inner, want, grow_only=False):
        return self._app.result_fit_window(float(inner), float(want), bool(grow_only))

    def quote_region(self):
        return self._app.result_quote_region()

    def close(self):
        return self._app.result_close()

    def export_markdown(self):
        return self._app.result_export_markdown()

    def export_card(self):
        return self._app.result_export_card()

    def export_csv(self):
        return self._app.result_export_csv()

    def speak(self, message=None):
        return self._app.result_speak(message)

    def export_reply(self, text):
        return self._app._export_markdown_text(text)

    def export_table(self, rows):
        import csv
        if not rows or not all(isinstance(row, list) for row in rows):
            return {"ok": False, "message": "表格为空"}
        try:
            dest = core.desktop_dir() / f"表格_{time.time_ns()}.csv"
            with dest.open("x", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                for row in rows:
                    writer.writerow(["'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
            return {"ok": True, "message": f"已导出 {dest.name}"}
        except OSError as exc:
            return {"ok": False, "message": str(exc)}

    def pin(self):
        return self._app.result_pin()

    def open_history(self):
        return self._app.open_history()

    def open_settings(self):
        return self._app.open_settings("account")

    def open_achievements(self):
        return self._app.open_achievements()

    def achievements_state(self):
        return self._app.achievements_state()


class OverlayApi(BaseApi):
    def init(self):
        return {
            "magnifier": bool(self._app.cfg.get("magnifier", True)),
            "hint": "拖动框选区域　·　双击整屏　·　Ctrl+Shift+L 滚动长截图　·　右键 / Esc 取消",
        }

    def ready(self):
        self._app.overlay_page_ready.set()
        return True

    def image_loaded(self):
        self._app.overlay_image_loaded.set()
        return True

    def hover(self, fx, fy):
        return self._app.overlay_hover(float(fx), float(fy))

    def select(self, rect):
        return self._app.overlay_select(rect)

    def longshot(self, rect):
        return self._app.overlay_longshot(rect)

    def cancel(self):
        return self._app.overlay_cancel()


class AskBarApi(BaseApi):
    def init(self):
        return self._app.askbar_payload()

    def ready(self):
        self._app.askbar_page_ready.set()
        return True

    def image_loaded(self):
        self._app.askbar_image_loaded.set()
        return True

    def resize(self, height):
        return self._app.askbar_resize(float(height))

    def ask(self, question):
        return self._app.askbar_ask(str(question or ""))

    def translate(self, target=""):
        return self._app.askbar_translate(str(target or ""))

    def ocr(self):
        return self._app.askbar_ocr()

    def explain(self, question):
        return self._app.askbar_explain(str(question or ""))

    def annotate(self):
        return self._app.askbar_annotate()

    def pin(self):
        return self._app.askbar_pin()

    def preview(self):
        return self._app.askbar_open_preview()

    def open_menu(self, kind, anchor=None):
        return self._app.askbar_open_menu(str(kind or ""), anchor)

    def close_menu(self, reason=""):
        return self._app.askbar_menu_dismiss(str(reason or ""), focus_askbar=False)

    def recapture(self):
        return self._app.askbar_recapture()

    def longshot(self, frames=0):
        return self._app.askbar_longshot(int(frames or 0))

    def set_persona(self, name):
        return self._app.askbar_set_persona(str(name or ""))

    def set_target(self, target):
        return self._app.askbar_set_target(str(target or ""))

    def close(self):
        return self._app.askbar_close()


class AskBarPreviewApi(BaseApi):
    def slide(self, index):
        return self._app.askbar_preview_payload(index)

    def drag(self, x, y):
        return self._app.askbar_drag_preview(self._ref, x, y)

    def init(self):
        return self._app.askbar_preview_payload()

    def ready(self, token=None):
        return self._app.askbar_preview_ready(token)


class AskBarMenuApi(BaseApi):
    def init(self):
        return self._app.askbar_menu_payload()

    def ready(self, token=None):
        return self._app.askbar_menu_ready(token)

    def choose(self, kind, value):
        return self._app.askbar_menu_choose(str(kind or ""), str(value or ""))

    def dismiss(self, reason=""):
        reason = str(reason or "")
        return self._app.askbar_menu_dismiss(reason, focus_askbar=reason in ("escape", "tab"))


class SettingsApi(BaseApi):
    def init(self):
        return self._app.settings_state()

    def update(self, patch):
        return self._app.settings_update(patch or {})

    def set_theme(self, theme):
        return self._app.settings_set_theme(str(theme or "light"))

    def edit_key(self, key):
        return self._app.settings_edit_key(str(key or ""))

    def list_models(self):
        return self._app.settings_list_models()

    def probe_ollama(self):
        return self._app.settings_probe_ollama()

    def use_local_model(self):
        return self._app.settings_use_local_model()

    def import_templates(self):
        return self._app.settings_import_templates()

    def export_templates(self):
        return self._app.settings_export_templates()

    def export_diagnostic(self):
        return self._app.settings_export_diagnostic()

    def open_history(self):
        return self._app.open_history()

    def open_achievements(self):
        return self._app.open_achievements()

    def open_data_folder(self):
        return self._app.open_data_folder()

    def rebind_hotkeys(self):
        return self._app.settings_rebind_hotkeys()

    def set_startup(self, on):
        return self._app.settings_set_startup(bool(on))


class HistoryApi(BaseApi):
    def init(self):
        return self._app.history_state()

    def select(self, index):
        return self._app.history_select(index)

    def remove(self, index, key=None):
        return self._app.history_delete(index, key)

    def undo_delete(self):
        return self._app.history_change("undo")

    def toggle_favorite(self, index, key=None):
        return self._app.history_toggle_favorite(index, key)

    def export_all(self, indices=None):
        return self._app.history_export_all(indices)

    def open_settings(self):
        return self._app.open_settings("account")


class AchievementsApi(BaseApi):
    def init(self):
        return self._app.achievements_state()

    def open_history(self):
        return self._app.open_history()


class PinApi(BaseApi):
    def init(self):
        return self._app.pin_payload(self._ref)


class AnnotateApi(BaseApi):
    def init(self):
        return self._app.annotate_payload(self._ref)

    def tools(self):
        return {"ok": True}

    def apply(self, data_url, mode="apply"):
        return self._app.annotate_apply(self._ref, data_url, mode)

    def cancel(self):
        return self._app.annotate_cancel(self._ref)

    def image_loaded(self):
        self._app.annotate_image_loaded.set()
        return True



class LongShotApi(BaseApi):
    def init(self):
        return self._app.longshot_payload(self._ref)

    def ready(self):
        return self._app.longshot_ready(self._ref)

    def stop(self):
        return self._app.longshot_stop()

    def finish(self):
        return self._app.longshot_finish()

    def retry(self, frames=0):
        return self._app.longshot_retry(self._ref, int(frames or 0))

    def done(self, top=0, bottom=0):
        return self._app.longshot_apply(self._ref, int(top or 0), int(bottom or 0))

    def cancel(self):
        return self._app.longshot_cancel(self._ref)


class ToastApi(BaseApi):
    pass
