"""生成程序图标 assets/app.ico（打包 EXE 用）与 assets/app.png（界面/文档用）。

用法：python tools/make_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

# 与界面同一套视觉：深海军蓝底 + 冷白打印层 + 钴蓝热端。
NAVY = (12, 28, 46)
NAVY_DEEP = (6, 14, 24)
WHITE = (242, 246, 250)
COBALT = (92, 150, 255)


def draw(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size

    # 深蓝底板：下方一条同色系压深，不做渐变。
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.21), fill=NAVY)
    d.rounded_rectangle([0, int(s * 0.74), s - 1, s - 1],
                        radius=int(s * 0.21), corners=(False, False, True, True),
                        fill=NAVY_DEEP)

    # 热端：方形喉管 + 倒三角喷嘴
    nz_w = s * 0.24
    top = s * 0.115
    d.rounded_rectangle([(s - nz_w) / 2, top, (s + nz_w) / 2, top + s * 0.095],
                        radius=s * 0.018, fill=WHITE)
    d.polygon([((s - nz_w * 0.94) / 2, top + s * 0.095),
               ((s + nz_w * 0.94) / 2, top + s * 0.095),
               ((s - nz_w * 0.14) / 2, top + s * 0.225),
               ((s + nz_w * 0.14) / 2, top + s * 0.225)], fill=WHITE)
    # 喷嘴末端挤出的一小段料丝（钴蓝）
    fil_w = s * 0.05
    fil_top = top + s * 0.225
    d.rounded_rectangle([(s - fil_w) / 2, fil_top, (s + fil_w) / 2, fil_top + s * 0.075],
                        radius=fil_w * 0.3, fill=COBALT)

    # 四层打印层：自上而下渐宽，第二层是被调过的参数（钴蓝）
    widths = (0.34, 0.46, 0.60, 0.74)
    bar_h = s * 0.058
    gap = s * 0.040
    y0 = s * 0.462
    for i, k in enumerate(widths):
        bw = s * k
        x0 = (s - bw) / 2
        y = y0 + i * (bar_h + gap)
        colour = COBALT if i == 1 else WHITE
        d.rounded_rectangle([x0, y, x0 + bw, y + bar_h], radius=bar_h * 0.26, fill=colour)
    return img


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    big = draw(512)
    big.save(ASSETS / "app.png")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.save(ASSETS / "app.ico", sizes=sizes)
    print("已生成：", ASSETS / "app.ico", (ASSETS / "app.ico").stat().st_size, "bytes")
    print("已生成：", ASSETS / "app.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
