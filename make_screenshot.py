#!/usr/bin/env python3
"""Render a terminal-style demo screenshot from a real autopsy report."""
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

report = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
out = sys.argv[2]

# Header stats + first findings lines, as a terminal session would show.
lines = [
    "$ python3 repo_autopsy.py https://github.com/pallets/flask --compare",
    "repo: 225 files, 34,829 lines, 1,387,840 chars (~346,960 tokens) in ONE prompt",
    "one Savant call (subq-savant-1.4) with the whole repo ...",
    "",
]
body = []
for ln in report:
    if ln.startswith("# ") or ln.startswith("- ") or ln.startswith("## "):
        body.append(ln.replace("**", ""))
    if len(body) >= 26:
        break
for ln in body:
    lines += textwrap.wrap(ln, 96) or [""]

W, LH, PAD = 1500, 30, 36
H = PAD * 2 + LH * len(lines) + 10
img = Image.new("RGB", (W, H), (13, 17, 23))
d = ImageDraw.Draw(img)
font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 21)
bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 21)
y = PAD
for ln in lines:
    if ln.startswith("$"):
        color, f = (88, 214, 141), bold
    elif ln.startswith("#"):
        color, f = (121, 192, 255), bold
    elif "verified" in ln or "ONE" in ln:
        color, f = (255, 209, 102), font
    else:
        color, f = (201, 209, 217), font
    d.text((PAD, y), ln, font=f, fill=color)
    y += LH
img.save(out)
print(f"wrote {out} {img.size}")
