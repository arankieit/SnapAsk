"""纯函数工具：JSON 宽松解析、HTTP 错误翻译、图片编码、截图相似度。

从 ask_screen.py 抽出，不依赖 Tk，方便单测。
"""
from __future__ import annotations

import base64
import io
import json

from PIL import Image


def parse_json_loose(text: str) -> dict:
    """容忍 ```json 包裹 / 前后废话的 JSON 解析。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    try:
        return json.loads(text)
    except Exception:
        return {}


def friendly_http_error(resp) -> str:
    """把 HTTP 错误翻译成中文并给出下一步动作。"""
    try:
        body = resp.json()
        msg = body.get("error", {}).get("message") or json.dumps(
            body, ensure_ascii=False)[:300]
    except Exception:
        msg = resp.text[:300]
    hints = {
        400: "请求格式错误",
        401: "API Key 无效或已失效 —— 打开设置第一行重新填写",
        402: "账户余额不足 —— 去 platform.deepseek.com 充值后重试",
        403: "无权限访问该模型 —— 换个模型或检查账号权限",
        404: "接口地址不对 —— 检查设置里的 api_base",
        422: "参数不合法 —— 可能是图片过大，试试调小 image_max_px",
        429: "请求太频繁 —— 等 5~10 秒再试，或换用 deepseek-flash",
        500: "服务端错误 —— 稍等重试",
        502: "网关错误 —— 稍等重试",
        503: "服务繁忙 —— 稍等重试",
    }
    hint = hints.get(resp.status_code, f"HTTP {resp.status_code}")
    return f"{hint}：{msg}"


def image_to_data_url(img: Image.Image) -> str:
    """PIL 图片 → data URL（只在内存里编码，绝不落盘）。"""
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def is_blank(img: Image.Image) -> bool:
    small = img.convert("L").resize((32, 32))
    data = list(small.getdata())
    return max(data) - min(data) < 6


def mostly_same(a: Image.Image, b: Image.Image, thr: float = 0.02) -> bool:
    """两张图是否几乎一样（用于"滚到底了"判断）。"""
    try:
        pa = list(a.convert("L").resize((64, 64)).getdata())
        pb = list(b.convert("L").resize((64, 64)).getdata())
        diff = sum(abs(x - y) for x, y in zip(pa, pb)) / (len(pa) * 255.0)
        return diff < thr
    except Exception:
        return False
