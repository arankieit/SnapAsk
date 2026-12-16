"""成就定义与进度计算（纯数据，不依赖 Tk / Win32）。"""

# (key, 标题, 说明, 条件, 统计字段, 目标值) —— 字段/目标同时给界面显示进度用
# 调成长期目标：按每天 1~3 次截图，第一枚也要 1~3 个月
ACHIEVEMENTS = (
    ("first_capture", "初次相遇", "完成第一次截图提问",
     lambda s: s.get("captures", 0) >= 1, "captures", 1),
    ("capture_10", "百图斩", "累计截图 100 次",
     lambda s: s.get("captures", 0) >= 100, "captures", 100),
    ("capture_100", "千图斩", "累计截图 1000 次",
     lambda s: s.get("captures", 0) >= 1000, "captures", 1000),
    ("translate_50", "翻译官", "累计翻译 100 次",
     lambda s: s.get("translates", 0) >= 100, "translates", 100),
    ("export_10", "出口成章", "累计导出 50 次",
     lambda s: s.get("exports", 0) >= 50, "exports", 50),
    ("pin_first", "钉图高手", "累计贴图 20 次",
     lambda s: s.get("pins", 0) >= 20, "pins", 20),
    ("streak_7", "满月不断", "连续使用 30 天",
     lambda s: s.get("streak", 0) >= 30, "streak", 30),
)


def achievement_progress(data: dict):
    """返回 (已解锁数, 总数, (下一枚标题, 当前, 目标) 或 None)。"""
    unlocked = set((data or {}).get("unlocked") or [])
    total = len(ACHIEVEMENTS)
    best = None
    for key, title, _desc, _cond, field, target in ACHIEVEMENTS:
        if key in unlocked:
            continue
        cur = int((data or {}).get(field, 0) or 0)
        ratio = min(cur, target) / max(1, target)
        if best is None or ratio > best[3]:
            best = (title, cur, target, ratio)
    return len(unlocked), total, (best[:3] if best else None)
