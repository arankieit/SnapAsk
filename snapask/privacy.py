"""敏感信息检测与自动打码（纯函数，不依赖 Tk / Win32）。"""
import re

SENSITIVE_RULES = (
    ("API 密钥", r"\bsk-[A-Za-z0-9_\-]{16,}"),
    ("邮箱", r"[\w.+-]+@[\w-]+\.[\w.]{2,}"),
    ("手机号", r"\b1[3-9]\d{9}\b"),
    ("身份证", r"\b\d{17}[\dXx]\b"),
    ("银行卡", r"\b\d{16,19}\b"),
)


def sensitive_hits(text: str) -> list:
    hits = []
    for name, pattern in SENSITIVE_RULES:
        m = re.search(pattern, text or "")
        if m:
            hits.append(name)
    return hits


def redact_sensitive(text: str) -> tuple:
    """把敏感片段替换成 [xx已打码]，返回 (新文本, 命中类型列表)。"""
    out = text or ""
    hits = []
    for name, pattern in SENSITIVE_RULES:
        def _sub(_m, _name=name):
            hits.append(_name)
            return f"[{_name}已打码]"
        out = re.sub(pattern, _sub, out)
    return out, hits


