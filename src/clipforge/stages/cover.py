"""Cover image per clip and format (posting kit, ported idea from AutoClip).

Picks the sharpest, not too dark frame of the finished clip, then writes the clip title into a dark fade at the
top with Pillow (style font, longest word in the style's highlight color). Output: clips/<id>/cover_<fmt>.jpg
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import fonts
from ..text import script_of
from .captions import FONTS_DIR, load_style

VERSION = "1"
MIN_BRIGHTNESS = 40       # mean gray value below this counts as a dark frame


def frame_score(img: np.ndarray) -> float:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    return sharp * (0.2 if gray.mean() < MIN_BRIGHTNESS else 1.0)


def best_frame(video: Path, n: int, window: tuple[float, float]) -> np.ndarray | None:
    cap = cv2.VideoCapture(str(video))
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if count <= 0:
            return None
        a, b = window
        best, best_score = None, -1.0
        for k in range(n):
            pos = int(count * (a + (b - a) * (k + 0.5) / n))
            cap.set(cv2.CAP_PROP_POS_FRAMES, min(pos, count - 1))
            ok, img = cap.read()
            if not ok:
                continue
            s = frame_score(img)
            if s > best_score:
                best, best_score = img, s
        return best
    finally:
        cap.release()


def font_file(title: str, style: dict, language: str | None) -> Path | None:
    script = script_of(title, language, style.get("chinese", "sc"))
    if script:
        have = fonts.available()
        return have[script][0] if script in have else None
    f = FONTS_DIR / style["font_file"]
    return f if f.exists() else None


def wrap(draw: ImageDraw.ImageDraw, words: list[str], font, max_w: int, max_lines: int) -> list[list[str]]:
    lines: list[list[str]] = [[]]
    for w in words:
        trial = " ".join([*lines[-1], w])
        if lines[-1] and draw.textlength(trial, font=font) > max_w:
            if len(lines) == max_lines:
                lines[-1].append("…")
                break
            lines.append([w])
        else:
            lines[-1].append(w)
    return [ln for ln in lines if ln]


def draw_title(img: Image.Image, title: str, style: dict, cfg: dict, language: str | None) -> Image.Image:
    w, h = img.size
    band = int(h * cfg.get("cover_title_band", 0.24))
    shade = Image.new("L", (1, band))
    for y in range(band):     # dark at the top, fading out
        shade.putpixel((0, y), int(200 * (1 - y / band) ** 1.4))
    black = Image.new("RGB", (w, band), (0, 0, 0))
    img.paste(black, (0, 0), shade.resize((w, band)))
    if not title.strip():
        return img
    path = font_file(title, style, language)
    size = max(12, int(w * cfg.get("cover_font_share", 0.075)))
    font = ImageFont.truetype(str(path), size) if path else ImageFont.load_default(size)
    text = title.upper() if style.get("uppercase") and not script_of(title, language) else title
    draw = ImageDraw.Draw(img)
    margin = int(w * 0.07)
    lines = wrap(draw, text.split(), font, w - 2 * margin, cfg.get("cover_title_lines", 2))
    accent = max(text.split(), key=len) if text.split() else ""
    hi = style.get("highlight", "#FFE135")
    fg = style.get("primary", "#FFFFFF")
    outline = max(2, size // 14)
    y = int(band * 0.22)
    for ln in lines:
        line_w = draw.textlength(" ".join(ln), font=font)
        x = (w - line_w) / 2
        for word in ln:
            draw.text((x, y), word, font=font, fill=hi if word == accent else fg,
                      stroke_width=outline, stroke_fill="#000000")
            x += draw.textlength(word + " ", font=font)
        y += int(size * 1.15)
    return img


def run(clip_dir: Path, fmt: str, title: str, style_name: str, cfg: dict, language: str | None) -> dict:
    video = clip_dir / f"clip_{fmt}.mp4"
    out = clip_dir / f"cover_{fmt}.jpg"
    frame = best_frame(video, cfg.get("cover_frames", 12), tuple(cfg.get("cover_window", [0.05, 0.6])))
    if frame is None:
        return {"outputs": [], "warnings": [f"no cover for {clip_dir.name} ({fmt}): video not readable"],
                "retry": True}
    img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    img = draw_title(img, title, load_style(style_name), cfg, language)
    img.save(out, "JPEG", quality=cfg.get("cover_quality", 90))
    return {"outputs": [str(out)], "device": "CPU"}
