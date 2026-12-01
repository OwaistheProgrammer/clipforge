"""Own subtitles instead of Whisper (ported idea from AutoClip): an .srt or .vtt file the person gives.

Cue texts become words; each cue's words share the cue time by length (word-by-word captions then move
evenly inside a cue). Useful when the creator already has correct subtitles (names, dialect) or Whisper fails.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..models import Transcript, Word
from .transcribe import _clean_words, build_units

VERSION = "1"
_TIME = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
_CUE = re.compile(_TIME + r"\s*-->\s*" + _TIME)
_TAG = re.compile(r"<[^>]+>|\{[^}]*\}")


def _sec(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse(text: str) -> list[tuple[float, float, str]]:
    """(start, end, text) per cue from SRT or WebVTT; tags removed, empty cues dropped."""
    cues = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("﻿", ""))
    for b in blocks:
        lines = [ln.strip() for ln in b.strip().split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            m = _CUE.search(ln)
            if m:
                body = " ".join(_TAG.sub("", x) for x in lines[i + 1:]).strip()
                a, e = _sec(*m.groups()[:4]), _sec(*m.groups()[4:])
                if body and e > a:
                    cues.append((a, e, " ".join(body.split())))
                break
    cues.sort()
    out = []           # repeated rolling captions (YouTube auto subs): drop a cue that repeats the last text
    for c in cues:
        if out and c[2] == out[-1][2]:
            out[-1] = (out[-1][0], max(out[-1][1], c[1]), c[2])
        else:
            out.append(c)
    return out


def cue_words(cues: list[tuple[float, float, str]]) -> list[Word]:
    raw = []
    for a, e, body in cues:
        parts = body.split()
        total = sum(len(x) + 1 for x in parts)
        pos = a
        for x in parts:
            d = (e - a) * (len(x) + 1) / total
            raw.append((x, pos, pos + d, None))
            pos += d
    return _clean_words(raw)


def run(job, path: Path, pipeline: dict) -> dict:
    cues = parse(Path(path).read_text(encoding="utf-8", errors="replace"))
    if not cues:
        raise RuntimeError(f"no subtitles found in {path}")
    words = cue_words(cues)
    seg = pipeline["segments"]
    lang = pipeline["transcribe"].get("language", "auto")
    job.save_model("transcript.json", Transcript(language=None if lang == "auto" else lang, model=Path(path).name,
                                                 engine="subtitle file", device="CPU",
                                                 segments=build_units(words, seg["split_gap_s"], seg["max_unit_s"])))
    warn = [] if lang != "auto" else ["own subtitles: language unknown, set it with --language for better results"]
    return {"outputs": ["transcript.json"], "device": "CPU", "warnings": warn}
