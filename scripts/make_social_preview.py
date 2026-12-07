"""Render frontend/public/og-image.png (1200x630) from the TaliTrade brand colors and mark.

No account data: the meter cards are abstract (no names, balances, ids or trades).
Run: python scripts/make_social_preview.py  (needs Pillow; uses Segoe UI on Windows, DejaVu elsewhere)
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
BG, BLUE, GREEN, AMBER = "#070b10", "#42baff", "#6cd6b6", "#e8b04b"
TEXT, MUTED, CARD, LINE = "#eaf2f8", "#93a4b4", "#111b25", "#24384a"
OUT = Path(__file__).resolve().parents[1] / "frontend" / "public" / "og-image.png"


def font(names, size):
    for name in names:
        for base in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", ""):
            try:
                return ImageFont.truetype(base + name, size)
            except OSError:
                continue
    return ImageFont.load_default()


BOLD = ["segoeuib.ttf", "DejaVuSans-Bold.ttf"]
SEMI = ["seguisb.ttf", "DejaVuSans-Bold.ttf"]
REG = ["segoeui.ttf", "DejaVuSans.ttf"]


def mark(d, x, y, s):
    """The favicon mark (36-unit grid) scaled by s."""
    def poly(points, fill):
        d.polygon([(x + px * s, y + py * s) for px, py in points], fill=fill)
    poly([(3, 7), (24, 7), (24, 13), (17, 13), (17, 31), (11, 31), (11, 13), (3, 13)], BLUE)
    poly([(16, 7), (33, 7), (33, 13), (28, 13), (28, 31), (22, 31), (22, 13), (16, 13)], "#1a4a66")


def card(d, x, y, w, title, status, color, fill, hatched=False):
    d.rounded_rectangle([x, y, x + w, y + 150], radius=18, fill=CARD, outline=LINE, width=2)
    d.text((x + 24, y + 22), title, font=font(SEMI, 24), fill=MUTED)
    sw = d.textlength(status, font=font(SEMI, 18)) + 28
    d.rounded_rectangle([x + 24, y + 62, x + 24 + sw, y + 94], radius=16, outline=color, width=2)
    d.text((x + 38, y + 66), status, font=font(SEMI, 18), fill=color)
    bx, by, bw = x + 24, y + 116, w - 48
    d.rounded_rectangle([bx, by, bx + bw, by + 14], radius=7, fill="#1c2a37")
    if hatched:
        for i in range(0, bw, 18):
            d.line([(bx + i, by + 14), (bx + i + 10, by)], fill="#3a4b5a", width=4)
    else:
        d.rounded_rectangle([bx, by, bx + int(bw * fill), by + 14], radius=7, fill=color)


def main():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for r, a in ((520, "#0b1a26"), (380, "#0d2131")):
        d.ellipse([W - 260 - r, -140 - r // 3, W - 260 + r, -140 + r + r // 3], fill=a)
    mark(d, 72, 66, 2.4)
    d.text((170, 76), "TaliTrade", font=font(BOLD, 52), fill=TEXT)
    d.text((72, 200), "Risk monitoring for", font=font(BOLD, 64), fill=TEXT)
    d.text((72, 276), "prop firm traders", font=font(BOLD, 64), fill=BLUE)
    d.text((72, 366), "Daily loss and drawdown room, with every figure marked", font=font(REG, 28), fill=MUTED)
    d.text((72, 404), "confirmed, estimated or unconfirmed.", font=font(REG, 28), fill=MUTED)
    y = 456
    card(d, 72, y, 330, "Daily loss room", "Within limit", GREEN, 0.32)
    card(d, 435, y, 330, "Drawdown room", "Within limit", GREEN, 0.12)
    card(d, 798, y, 330, "Daily loss room", "Estimated", AMBER, 0, hatched=True)
    d.text((W - 72 - d.textlength("talitrade.com", font=font(SEMI, 26)), 82), "talitrade.com", font=font(SEMI, 26), fill=MUTED)
    img.save(OUT, optimize=True)
    print(OUT, img.size)


if __name__ == "__main__":
    main()
