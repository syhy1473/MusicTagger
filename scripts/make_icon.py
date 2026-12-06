"""生成应用图标（鲸鱼 + 音符）。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BODY = (74, 194, 236, 255)
BELLY = (168, 232, 252, 255)
DARK = (13, 22, 36, 255)
NOTE = (255, 209, 102, 255)
SPOUT = (122, 220, 250, 220)


def make_icon(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    s = size / 512.0

    def p(v: float) -> int:
        return int(v * s)

    # 圆角底板
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=p(112), fill=(16, 24, 38, 255))
    draw.rounded_rectangle(
        [p(10), p(10), size - p(10), size - p(10)],
        radius=p(104), outline=(41, 182, 246, 90), width=max(1, p(4)),
    )

    # ---- 鲸鱼尾巴（先画，位于身体后方）
    draw.polygon(
        [(p(300), p(258)), (p(372), p(232)), (p(372), p(324)), (p(300), p(310))],
        fill=BODY,
    )
    # 上尾叶
    draw.polygon(
        [(p(360), p(268)), (p(438), p(196)), (p(462), p(232)), (p(384), p(288))],
        fill=BODY,
    )
    # 下尾叶
    draw.polygon(
        [(p(360), p(286)), (p(438), p(366)), (p(462), p(330)), (p(384), p(272))],
        fill=BODY,
    )

    # ---- 身体
    draw.ellipse([p(56), p(198), p(340), p(366)], fill=BODY)
    # 头部圆一点
    draw.ellipse([p(56), p(206), p(190), p(356)], fill=BODY)

    # 肚皮
    draw.ellipse([p(96), p(288), p(322), p(364)], fill=BELLY)

    # 眼睛
    draw.ellipse([p(132), p(240), p(172), p(280)], fill=DARK)
    draw.ellipse([p(146), p(250), p(160), p(264)], fill=(255, 255, 255, 255))

    # 喷水（两股小水柱）
    draw.arc([p(196), p(126), p(258), p(206)], start=205, end=335,
             fill=SPOUT, width=max(2, p(10)))
    draw.arc([p(214), p(96), p(250), p(158)], start=205, end=335,
             fill=(122, 220, 250, 150), width=max(2, p(8)))

    # 音符（左上角，避开尾巴）
    draw.ellipse([p(60), p(96), p(106), p(140)], fill=NOTE)
    draw.rectangle([p(96), p(24), p(110), p(120)], fill=NOTE)
    draw.polygon(
        [(p(96), p(24)), (p(160), p(52)), (p(160), p(82)), (p(96), p(56))],
        fill=NOTE,
    )
    return img


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    assets = root / "assets"
    assets.mkdir(exist_ok=True)

    icon = make_icon(512)
    icon.save(assets / "icon.png", "PNG")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    icon.save(assets / "icon.ico", sizes=sizes)
    print("已生成:", assets / "icon.png", assets / "icon.ico")


if __name__ == "__main__":
    main()
