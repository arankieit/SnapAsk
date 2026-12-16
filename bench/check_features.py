import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
from pathlib import Path

src = Path("ask_screen.py").read_text(encoding="utf-8")
win = Path("snapask/windows.py").read_text(encoding="utf-8")
all_src = src + win
for extra in ("theme", "paths", "textutil"):
    all_src += Path(f"snapask/{extra}.py").read_text(encoding="utf-8")

checks = [
    ("1 Ctrl+F 搜索", ["_toggle_search", "<Control-f>"]),
    ("2 表格导出 CSV", ["def export_csv", "截问表格_"]),
    ("3 API 错误中文化", ["去 platform.deepseek.com 充值", "连接被重置"]),
    ("4 多显示器定位", ["def monitor_work_area", "MonitorFromPoint"]),
    ("5 区域聚焦(标注裁切)", ["def _crop_apply", "(\"crop\", \"裁切"]),
    ("6 预设问题编辑", ["class PresetWindow"]),
    ("7 快捷键录入", ["class HotkeyWindow", "def rebind_hotkeys"]),
    ("8 长截图预览裁剪", ["class LongShotPreview"]),
    ("9 设置面板滚动", ["def _enable_scroll", "MouseWheel"]),
    ("10 开关键盘可达", ["def _focus_next"]),
    ("11 剪贴板图片文件", ["_IMAGE_EXTS", "isinstance(data, (list, tuple))"]),
    ("12 深色模式即时切换", ["def apply_theme_live"]),
    ("13 语音朗读", ["def speak_text", "System.Speech"]),
    ("14 本地 ollama 兜底", ["class OllamaClient", "def _use_ollama"]),
    ("15 模板导入导出", ["def _export_templates", "def _import_templates"]),
    ("16 版本号常量", ['APP_VERSION = "1.1.1"']),
    ("17 诊断包导出", ["def _export_diagnostic"]),
    ("18 长截图核心(稳定+自适应)", ["def _wait_stable", "expected_delta", "target_ratio"]),
    ("19 提问条闲置消失", ["def _idle_tick", "askbar_idle_sec"]),
    ("20 成就系统", ["ACHIEVEMENTS", "class AchievementsWindow"]),
]

print(f"{'功能':30} 状态  证据")
ok_all = True
for name, keys in checks:
    hit = all(k in all_src for k in keys)
    ok_all &= hit
    print(f"{name:30} {'OK ' if hit else 'MISS'}  {keys[0]}")

files = [
    ("21 CI 自动打包", Path(".github/workflows/build.yml").exists()),
    ("22 CHANGELOG", Path("CHANGELOG.md").exists()),
    ("23 性能基线脚本", Path("bench/bench_scroll.py").exists()),
    ("24 snapask 包(4 模块)", all(Path(f"snapask/{m}.py").exists()
                             for m in ("__init__", "theme", "paths", "textutil", "windows"))),
    ("25 README 文档", Path("README.md").exists()),
    ("26 需求/许可文件", Path("requirements.txt").exists() and Path("LICENSE").exists()),
]
for name, hit in files:
    ok_all &= hit
    print(f"{name:30} {'OK ' if hit else 'MISS'}")

# --- 结构检查：注入块必须位于 __main__ 守卫之前，否则脚本启动时窗口类未绑定 ---
_src_lines = Path("ask_screen.py").read_text(encoding="utf-8").split("\n")
try:
    _i_block = next(i for i, l in enumerate(_src_lines)
                    if "from snapask import windows as _win_mod" in l)
    _i_guard = next(i for i, l in enumerate(_src_lines)
                    if l.startswith('if __name__ == "__main__"'))
    _order_ok = _i_block < _i_guard
except StopIteration:
    _order_ok = False
print()
print(f"注入块位于 __main__ 之前: {'OK ' if _order_ok else 'MISS'}")
if not _order_ok:
    ok_all = False

print()
print("==> 全部 26 项检查通过" if ok_all else "==> 有缺项")
raise SystemExit(0 if ok_all else 1)
