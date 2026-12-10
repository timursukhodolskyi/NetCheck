#!/usr/bin/env python3
"""Сгенерировать запасную иконку app/AppIcon.icns (если нет исходной из old/).

Нужен Pillow (только для разработчика; в приложении не используется):
    python3 tools/make_icon.py
Формат .icns собирается вручную (PNG-записи ic07–ic14, icp4–icp6), так что iconutil не нужен.
"""
import io
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "app", "AppIcon.icns")


def draw(size=1024):
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    # тень
    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    m = int(s * 0.10)
    sd.rounded_rectangle((m, m + s * 0.02, s - m, s - m + s * 0.02), radius=int(s * 0.18), fill=(0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(s * 0.02))
    img.alpha_composite(shadow)
    # фон: вертикальный градиент
    bg = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    grad = Image.new("RGBA", (1, s))
    top, bottom = (64, 170, 255), (10, 84, 214)
    for y in range(s):
        t = y / (s - 1)
        grad.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    grad = grad.resize((s, s))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((m, m, s - m, s - m), radius=int(s * 0.18), fill=255)
    bg.paste(grad, (0, 0), mask)
    img.alpha_composite(bg)
    d = ImageDraw.Draw(img)
    # дуги Wi-Fi/спидометра
    cx, cy = s / 2, s * 0.66
    w = int(s * 0.055)
    for r in (s * 0.30, s * 0.20):
        d.arc((cx - r, cy - r, cx + r, cy + r), start=200, end=340, fill=(255, 255, 255, 255), width=w)
    # стрелка
    import math
    ang = math.radians(-62)
    L = s * 0.27
    x2, y2 = cx + L * math.cos(ang), cy + L * math.sin(ang)
    d.line((cx, cy, x2, y2), fill=(255, 255, 255, 255), width=int(w * 0.9))
    r0 = s * 0.055
    d.ellipse((cx - r0, cy - r0, cx + r0, cy + r0), fill=(255, 255, 255, 255))
    return img


def png_bytes(img, px):
    buf = io.BytesIO()
    img.resize((px, px), Image.LANCZOS).save(buf, "PNG")
    return buf.getvalue()


def main():
    base = draw(1024)
    entries = [("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128), ("ic08", 256), ("ic09", 512),
               ("ic10", 1024), ("ic11", 32), ("ic12", 64), ("ic13", 256), ("ic14", 512)]
    body = b""
    for code, px in entries:
        data = png_bytes(base, px)
        body += code.encode("ascii") + struct.pack(">I", len(data) + 8) + data
    icns = b"icns" + struct.pack(">I", len(body) + 8) + body
    with open(OUT, "wb") as f:
        f.write(icns)
    base.resize((256, 256), Image.LANCZOS).save(os.path.join(os.path.dirname(OUT), "AppIcon-preview.png"))
    print("записано:", OUT, len(icns), "байт")


if __name__ == "__main__":
    sys.exit(main())
