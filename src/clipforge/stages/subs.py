"""Burned-in subtitles: find text in the picture that is the spoken words.

OCR (RapidOCR, CPU) reads a few frames per clip. A text box counts as a subtitle when
its letters match the transcript around that moment (so signs, shelves and logos are
ignored), or when text keeps changing at the same height (subtitles in another language).
"""

from __future__ import annotations

import difflib
import statistics
from functools import lru_cache
from pathlib import Path

from .. import tools
from ..models import BurnedSubs, OcrHit, PlannedClip, ProbeInfo, SourceInfo, Transcript
from ..text import join_words

VERSION = "4"


def norm(text: str) -> str:
    """Lowercase letters and digits only (OCR often drops spaces)."""
    return "".join(ch for ch in text.lower() if ch.isalnum())


def is_wordy(text: str, min_letters: int = 4) -> bool:
    """Text made of words (not a timer, score or counter like '46:23')."""
    t = norm(text)
    letters = sum(ch.isalpha() for ch in t)
    return letters >= min_letters and letters >= 0.7 * len(t)


def match_ratio(ocr_text: str, spoken: str, min_block: int = 3) -> float:
    """Share of OCR characters found in the spoken text in runs of at least min_block chars."""
    a, b = norm(ocr_text), norm(spoken)
    if len(a) < 3 or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    hit = sum(m.size for m in sm.get_matching_blocks() if m.size >= min_block)
    return hit / len(a)


def distinct_texts(texts: list[str], same: float = 0.6) -> int:
    """How many different texts, counting OCR variants of one text ("Bloomberg", "Bleamherg") once."""
    groups: list[str] = []
    for x in (norm(s) for s in texts):
        if x and not any(difflib.SequenceMatcher(None, x, g).ratio() >= same for g in groups):
            groups.append(x)
    return len(groups)


def spoken_near(transcript: Transcript, t: float, window_s: float) -> str:
    return join_words([w.w for s in transcript.segments if s.end >= t - window_s and s.start <= t + window_s
                       for w in s.words if t - window_s <= w.start <= t + window_s])


@lru_cache(maxsize=1)
def _ocr():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def read_text(frame) -> list[tuple[str, float, float, float, float]]:
    """OCR one BGR frame -> [(text, y0, y1, x0, x1)] in normalized coordinates."""
    h, w = frame.shape[:2]
    result, _ = _ocr()(frame)
    out = []
    for box, text, _score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append((text, min(ys) / h, max(ys) / h, min(xs) / w, max(xs) / w))
    return out


def main_band(hits: list[OcrHit], gap: float = 0.08) -> list[OcrHit]:
    """Group hits by height (lines closer than `gap` belong together) and keep the group
    seen in the most frames. Removes single matches elsewhere in the picture."""
    if not hits:
        return []
    ordered = sorted(hits, key=lambda h: (h.y0 + h.y1) / 2)
    groups, cur = [], [ordered[0]]
    for h in ordered[1:]:
        if (h.y0 + h.y1) / 2 - (cur[-1].y0 + cur[-1].y1) / 2 <= gap:
            cur.append(h)
        else:
            groups.append(cur)
            cur = [h]
    groups.append(cur)
    return max(groups, key=lambda g: len({h.t for h in g}))


def decide(samples: list[tuple[float, list[tuple[str, float, float, float, float]]]], transcript: Transcript,
           cfg: dict) -> BurnedSubs:
    """Pure decision logic (testable without OCR)."""
    n = len(samples)
    matched: list[OcrHit] = []
    unmatched: list[OcrHit] = []
    for t, boxes in samples:
        spoken = spoken_near(transcript, t, cfg["window_s"])
        for text, y0, y1, x0, x1 in boxes:
            m = match_ratio(text, spoken)
            hit = OcrHit(t=round(t, 2), text=text, y0=round(y0, 4), y1=round(y1, 4), x0=round(x0, 4),
                         x1=round(x1, 4), match=round(m, 2))
            (matched if m >= cfg["min_match_ratio"] else unmatched).append(hit)

    need = max(2, int(round(cfg["min_frames_ratio"] * n)))
    max_h = cfg.get("max_line_height", 0.15)
    matched_lines = [h for h in matched if h.y1 - h.y0 <= max_h]  # big logos/signs are not subtitle lines
    hits = main_band(matched_lines)
    if len({h.t for h in hits}) < need:
        hits = []
    if not hits:
        # subtitles in another language: changing text at a stable height
        groups: dict[int, list[OcrHit]] = {}
        min_letters = cfg.get("foreign_min_letters", 8)
        mid_lo, mid_hi = cfg.get("foreign_not_between", [0.2, 0.7])  # game HUD, signs: not subtitle rows
        need_foreign = max(need, int(round(cfg.get("foreign_min_frames_ratio", 0.5) * n)))
        for h in unmatched:
            mid = (h.y0 + h.y1) / 2
            if is_wordy(h.text, min_letters) and h.y1 - h.y0 <= max_h and not mid_lo < mid < mid_hi:
                groups.setdefault(int((h.y0 + h.y1) / 2 * 20), []).append(h)
        for g in groups.values():
            frames_g = len({h.t for h in g})
            texts = distinct_texts([h.text for h in g])
            # real subtitles change from frame to frame; a logo or name tag repeats (OCR typos included)
            if frames_g >= need_foreign and texts >= 3 and texts >= 0.5 * frames_g:
                hits = g
                break
    frames_with = len({h.t for h in hits})
    if not hits:
        return BurnedSubs(detected=False, frames=n, frames_with_subs=0, hits=matched + unmatched)
    pad = cfg["pad"]
    return BurnedSubs(
        detected=True, frames=n, frames_with_subs=frames_with,
        y0=round(max(0.0, min(h.y0 for h in hits) - pad), 4), y1=round(min(1.0, max(h.y1 for h in hits) + pad), 4),
        x0=round(max(0.0, min(h.x0 for h in hits) - pad), 4), x1=round(min(1.0, max(h.x1 for h in hits) + pad), 4),
        hits=hits)


def run(job, clip: PlannedClip, pipeline: dict) -> dict:
    cfg = pipeline["burned_subs"]
    name = f"clips/{clip.clip_id}/burned_subs.json"
    if not cfg["detect"]:
        job.save_model(name, BurnedSubs(detected=False, frames=0, frames_with_subs=0))
        return {"outputs": [name]}
    src = job.load_model("source.json", SourceInfo)
    probe = job.load_model("probe.json", ProbeInfo)
    tr = job.load_model("transcript.json", Transcript)
    w = min(cfg["analysis_width"], probe.width) // 2 * 2
    h = int(round(probe.height * w / probe.width / 2)) * 2
    dur = clip.end - clip.start
    fps = cfg["samples_per_clip"] / dur
    samples = [(t, read_text(frame))
               for t, frame in tools.read_frames(Path(src.path), clip.start, dur, fps, w, h)]
    result = decide(samples, tr, cfg)
    job.save_model(name, result)
    msg = (f"{clip.clip_id}: burned-in subtitles found at {result.y0:.0%}-{result.y1:.0%} of the height "
           f"({result.frames_with_subs}/{result.frames} frames)") if result.detected else None
    return {"outputs": [name], "device": "CPU", "warnings": [msg] if msg else []}


def median_center(bs: BurnedSubs) -> float | None:
    if not bs.detected or not bs.hits:
        return None
    return statistics.median((h.y0 + h.y1) / 2 for h in bs.hits)
