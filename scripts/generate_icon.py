"""Generates a crisp 1024x1024 macOS Squircle AppIcon.icns directly via Pillow."""

import math
import sys
from PIL import Image, ImageDraw

out_icns = sys.argv[1]
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# macOS squircle inset (padding ~100px on 1024 canvas)
pad = 92
draw.rounded_rectangle(
    [pad, pad, S - pad, S - pad],
    radius=190,
    fill=(10, 18, 34, 255),
    outline=(56, 189, 248, 95),
    width=8,
)

# Inner subtle radial glow card
draw.rounded_rectangle(
    [pad + 26, pad + 26, S - pad - 26, S - pad - 26],
    radius=168,
    fill=(15, 26, 48, 255),
)

# Stylized Hogan Swing-Plane Wedge
ball = (690, 748)
draw.polygon([ball, (230, 265), (365, 220)], fill=(16, 185, 129, 42))
draw.line([ball, (230, 265)], fill=(251, 191, 36, 220), width=12)
draw.line([ball, (365, 220)], fill=(56, 189, 248, 210), width=12)

# Glowing Cyan Backswing Arc & Orange Downswing Slot Arc
bs_pts = []
ds_pts = []
for i in range(60):
    t = i / 59.0
    ang = math.radians(38 + t * 195)
    rx, ry = 305, 290
    cx, cy = 515, 505
    bs_pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))

    ang2 = math.radians(233 - t * 190)
    ds_pts.append((cx + (rx - 48) * math.cos(ang2), cy + (ry - 34) * math.sin(ang2)))

draw.line(bs_pts, fill=(56, 189, 248, 85), width=42, joint="curve")
draw.line(bs_pts, fill=(56, 189, 248, 255), width=20, joint="curve")

draw.line(ds_pts, fill=(249, 115, 22, 85), width=44, joint="curve")
draw.line(ds_pts, fill=(249, 115, 22, 255), width=22, joint="curve")

# Golf Ball at Impact Point
r_ball = 38
draw.ellipse(
    [ball[0] - r_ball, ball[1] - r_ball, ball[0] + r_ball, ball[1] + r_ball],
    fill=(248, 250, 252, 255),
    outline=(16, 185, 129, 255),
    width=9,
)

img.save(out_icns, format="ICNS")
