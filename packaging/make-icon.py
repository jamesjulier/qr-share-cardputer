#!/usr/bin/env python3
"""Draw packaging/icon.png: a QR code whose fourth corner is a Wi-Fi symbol. Needs Pillow."""
import os
from PIL import Image, ImageDraw

K = 4  # draw large, then shrink for smooth edges
BLUE, WHITE = (11, 99, 206, 255), (255, 255, 255, 255)
im = Image.new("RGBA", (256 * K, 256 * K), (11, 99, 206, 0))
d = ImageDraw.Draw(im)


def box(x, y, w, fill, r=0):
    d.rounded_rectangle((x * K, y * K, (x + w) * K - 1, (y + w) * K - 1), r * K, fill=fill)


box(8, 8, 240, BLUE, 44)
for x, y in ((36, 36), (148, 36), (36, 148)):
    box(x, y, 72, WHITE, 8)
    box(x + 13, y + 13, 46, BLUE, 3)
    box(x + 25, y + 25, 22, WHITE, 2)
for x, y in ((120, 36), (120, 64), (120, 92), (36, 120), (64, 120), (92, 120)):
    box(x, y, 16, WHITE, 2)

cx, cy = 179, 212
for r in (78, 50):
    d.arc([v * K for v in (cx - r, cy - r, cx + r, cy + r)], 225, 315, fill=WHITE, width=16 * K)
d.ellipse([v * K for v in (cx - 13, cy - 21, cx + 13, cy + 5)], fill=WHITE)
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
im.resize((256, 256), Image.LANCZOS).save(out, optimize=True)
