"""Tight Cut (ported idea from AutoClip): cut long pauses between words out of a clip.

Pauses come from the word times of the transcript, so speech is never cut. Cuts are clip-relative
(seconds from the clip start). The render drops these parts after the captions are burned in (the
captions keep their original times and are cut together with the picture); the .srt file and the clip
length are mapped with remap() / kept().
"""

from __future__ import annotations

import json
from pathlib import Path

FILE = "cuts.json"


def cfg(pipeline: dict) -> dict:
    return pipeline.get("tightcut", {})


def cuts(words, start: float, end: float, c: dict) -> list[tuple[float, float]]:
    """Clip-relative ranges to drop: inner pauses longer than min_gap_s, minus keep_s room on each side."""
    if not c.get("enabled", False):
        return []
    gap, keep, min_cut = c.get("min_gap_s", 0.7), c.get("keep_s", 0.15), c.get("min_cut_s", 0.3)
    inside = sorted((w for w in words if w.end > start and w.start < end), key=lambda w: w.start)
    out = []
    for a, b in zip(inside, inside[1:]):
        if b.start - a.end >= gap:
            s, e = a.end + keep - start, b.start - keep - start
            if e - s >= min_cut and s > 0 and e < end - start:
                out.append((round(s, 3), round(e, 3)))
    return out


def removed(cut_list: list[tuple[float, float]]) -> float:
    return sum(b - a for a, b in cut_list)


def remap(t: float, cut_list: list[tuple[float, float]]) -> float:
    """Clip-relative time before cutting -> time in the cut clip."""
    shift = 0.0
    for a, b in cut_list:
        if t >= b:
            shift += b - a
        elif t > a:
            return a - shift
    return t - shift


def select_expr(cut_list: list[tuple[float, float]]) -> str:
    return "not(" + "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in cut_list) + ")"


def video_filter(cut_list) -> str:
    return f",select='{select_expr(cut_list)}',setpts=N/FRAME_RATE/TB" if cut_list else ""


def audio_filter(cut_list) -> str:
    return f"aselect='{select_expr(cut_list)}',asetpts=N/SR/TB" if cut_list else ""


def save(folder: Path, cut_list) -> None:
    (folder / FILE).write_text(json.dumps([list(c) for c in cut_list]), encoding="utf-8")


def load(folder: Path) -> list[tuple[float, float]]:
    try:
        return [tuple(c) for c in json.loads((folder / FILE).read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return []


def remap_srt(text: str, cut_list) -> str:
    """Shift the times of an .srt file to the cut clip."""
    if not cut_list:
        return text
    import re

    def fix(m):
        h, mi, s, ms = (int(x) for x in m.groups())
        t = remap(h * 3600 + mi * 60 + s + ms / 1000, cut_list)
        ms_all = int(round(t * 1000))
        h, ms_all = divmod(ms_all, 3600000)
        mi, ms_all = divmod(ms_all, 60000)
        s, ms = divmod(ms_all, 1000)
        return f"{h:02d}:{mi:02d}:{s:02d},{ms:03d}"
    return re.sub(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})", fix, text)
