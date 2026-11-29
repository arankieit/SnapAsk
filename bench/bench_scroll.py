"""长截图拼接的离线基线测试。

用法：
    python bench/bench_scroll.py

不需要屏幕，用合成的"长网页"喂给 scroll_capture，报告
拼接高度是否接近真值、像素差异、耗时。改动长截图逻辑后跑一遍防回退。
"""

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

import ask_screen as A  # noqa: E402


def make_page(seed: int, width: int = 700, height: int = 4000) -> Image.Image:
    random.seed(seed)
    img = Image.new("RGB", (width, height), "#ffffff")
    d = ImageDraw.Draw(img)
    y = 6
    while y < height - 20:
        h = random.randint(12, 46)
        x = random.choice([12, 12, 12, 90, 180])
        if random.random() < 0.25:
            d.rectangle((x, y, x + random.randint(120, 480), y + h),
                        fill=random.choice(["#eef2ff", "#f4f5f7", "#ffe9e9"]))
        else:
            d.text((x, y), "x" * random.randint(6, 40), fill="#111")
        y += h + random.randint(4, 26)
    return img


def run(seed: int, frame_h: int = 500, notches_px: int = 100) -> dict:
    page = make_page(seed)
    state = {"offset": 0}

    def grab(bbox):
        off = min(state["offset"], page.height - frame_h)
        return page.crop((0, off, page.width, off + frame_h))

    def scroll(_x, _y, n):
        state["offset"] = max(0, min(page.height - frame_h,
                                     state["offset"] + n * notches_px))

    A._grab_bbox = grab
    A._scroll_at = scroll
    A.time.sleep = lambda _s: None

    t0 = time.perf_counter()
    shot = A.scroll_capture((0, 0, page.width, frame_h), max_frames=14)
    elapsed = time.perf_counter() - t0
    if shot is None:
        return {"ok": False, "seed": seed}

    ref = page.crop((0, 0, page.width, shot.height))
    a = list(shot.convert("L").resize((70, 200)).getdata())
    b = list(ref.convert("L").resize((70, 200)).getdata())
    diff = sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255)
    return {"ok": True, "seed": seed, "height": shot.height,
            "truth": state["offset"] + frame_h, "diff": diff,
            "ms": elapsed * 1000}


def main() -> int:
    failed = 0
    for seed in (11, 5, 23):
        r = run(seed)
        if not r["ok"]:
            print(f"[FAIL] seed={seed} 拼接返回 None")
            failed += 1
            continue
        ratio = r["height"] / r["truth"]
        mark = "OK " if r["diff"] < 0.02 and ratio > 0.85 else "WARN"
        if mark != "OK ":
            failed += 1
        print(f"[{mark}] seed={r['seed']:<3} 高度 {r['height']:>5}/{r['truth']:<5} "
              f"({ratio * 100:5.1f}%)  像素差异 {r['diff']:.4f}  耗时 {r['ms']:6.0f}ms")
    print("全部通过" if not failed else f"{failed} 项需要注意")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
