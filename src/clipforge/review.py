"""Review decisions (M10): accept/reject, own times and titles, added moments, word corrections.

review.json lies on top of plan.json (like qc/fixes.json): boundaries never overwrite what a person decided,
and a decision only counts while the clip id still belongs to the same moment (candidate id).
Clips a person changed are never moved by the quality rounds.
Every change is also written to <data>/corrections.jsonl (training data for M17 self-learning).
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from pydantic import ValidationError

import copy

from .stages.reframe import LAYOUTS as reframe_layouts
from .models import ClipEdit, ClipReview, Plan, PlannedClip, Review, Transcript, Word

REVIEW = "review.json"
CORRECTIONS = "corrections.jsonl"


def load(job) -> Review:
    if not job.path(REVIEW).exists():
        return Review()
    try:
        return job.load_model(REVIEW, Review)
    except ValidationError:
        return Review()


def save(job, rev: Review) -> None:
    job.save_model(REVIEW, rev)


def wkey(t: float) -> str:
    return f"{t:.3f}"


def matches(r: ClipReview | None, c: PlannedClip) -> bool:
    """The decision was made for this clip: same moment and (when known) the same plan times."""
    if r is None or r.added or r.candidate_id != c.candidate_id:
        return False
    if r.ai_start is not None and r.ai_end is not None:
        return abs(r.ai_start - c.start) < 1e-3 and abs(r.ai_end - c.end) < 1e-3
    return True


def apply(clips: list[PlannedClip], rev: Review) -> list[PlannedClip]:
    """Plan clips with the person's decisions (rejected clips stay in the list with status "rejected"),
    plus the moments the person added. Status "edited" = the person chose the times (locked);
    a new title alone keeps the status."""
    out = []
    for c in clips:
        r = rev.clips.get(c.clip_id)
        if not matches(r, c):
            out.append(c)
            continue
        upd: dict = {}
        if r.start is not None and r.end is not None and (abs(r.start - c.start) > 1e-3 or abs(r.end - c.end) > 1e-3):
            upd.update(start=r.start, end=r.end, status="edited")
        if r.title and r.title.strip() and r.title.strip() != c.title:
            upd["title"] = r.title.strip()
        if r.edit != ClipEdit():
            upd["edit"] = r.edit
        if r.review == "rejected":
            upd["status"] = "rejected"
        elif r.review == "accepted" and "status" not in upd:
            upd["status"] = "accepted"
        out.append(c.model_copy(update=upd))
    have = {c.candidate_id for c in clips if not c.series_id}
    for cid, r in rev.clips.items():
        if not r.added or r.candidate_id in have or r.start is None or r.end is None:
            continue
        out.append(PlannedClip(clip_id=cid, candidate_id=r.candidate_id, start=r.start, end=r.end,
                               title=(r.title or "").strip() or "Clip", reason=r.reason, score=r.score, peak=r.peak,
                               status="rejected" if r.review == "rejected" else "edited", origin="user",
                               edit=r.edit if r.edit != ClipEdit() else None))
    return out


def planned(job, plan: Plan | None = None) -> list[PlannedClip]:
    plan = plan or job.load_model("plan.json", Plan)
    return apply(plan.clips, load(job))


def locked(clip: PlannedClip) -> bool:
    """A person set these times: the quality rounds must not move them."""
    return clip.status == "edited" or clip.origin == "user"   # "edited" = own times (a new title is not)


# --- editor settings (M13) -----------------------------------------------------

# style values the editor may change (anything else in styles/<name>.json stays as the file says)
# caption settings a person may set per clip; number limits in config/pipeline.toml [editor]
STYLE_KEYS = {"font_size": int, "position_y": float, "outline": int, "words_per_line": int, "primary": str,
              "highlight": str, "outline_color": str, "uppercase": bool, "keywords_color": str}
LAYOUTS = reframe_layouts


def limits() -> dict[str, list]:
    from .config import load_settings

    return load_settings(None).pipeline.get("editor", {})


def styles() -> list[str]:
    from .config import STYLES_DIR

    return sorted(x.stem for x in STYLES_DIR.glob("*.json"))


def clean_overrides(over: dict) -> dict:
    """Only known style keys with valid values (colours as #RRGGBB); raises ValueError otherwise."""
    import re

    import math

    if not isinstance(over or {}, dict):
        raise ValueError("style_overrides: object expected")
    lim = limits()
    out = {}
    for k, v in (over or {}).items():
        if k not in STYLE_KEYS:
            raise ValueError(f"unknown style setting '{k}'")
        kind = STYLE_KEYS[k]
        if kind is str:
            if not isinstance(v, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
                raise ValueError(f"{k}: colour as #RRGGBB")
            out[k] = v.upper()
        elif kind is bool:
            if not isinstance(v, bool):
                raise ValueError(f"{k}: true or false")
            out[k] = v
        else:
            if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
                raise ValueError(f"{k}: number expected")
            x = kind(v)
            lo, hi = lim.get(k, [x, x])
            if not lo <= x <= hi:
                raise ValueError(f"{k}: between {lo} and {hi}")
            out[k] = x
    return out


def clip_settings(pipeline: dict, edit: ClipEdit | None) -> dict:
    """The pipeline settings for one clip: the run options plus the editor's settings for this clip.
    Without editor settings it is the same dict (so cache keys stay as they were)."""
    if edit is None or edit == ClipEdit():
        return pipeline
    p = copy.deepcopy(pipeline)
    if edit.style and edit.style not in styles():      # deleted since: the run style (the runner warns)
        edit = edit.model_copy(update={"style": None})
    o = p["output"]
    if edit.style:
        o["style"] = edit.style
    if edit.style_overrides:
        o["style_overrides"] = dict(edit.style_overrides)
    if edit.layout:
        o["layout"] = edit.layout
    if edit.hook is not None:
        o["hook"] = edit.hook
    if edit.captions is not None:
        o["captions"] = edit.captions
    if edit.cliff_text is not None:
        o["cliff_text"] = edit.cliff_text
    for k in ("hook_text", "label_text", "cliff_next"):      # own texts in the video (editor)
        if getattr(edit, k) is not None:
            o[k] = getattr(edit, k)
    if edit.progress_bar is not None:
        p.setdefault("captions", {})["progress_bar"] = edit.progress_bar
    if edit.crop_x is not None:
        p["layout"]["manual_cx"] = edit.crop_x
    return p


def clean_edit(body: dict, styles: list[str]) -> ClipEdit:
    """A ClipEdit from the editor page; raises ValueError for unknown values.
    A crop position only counts with the layouts that can crop (crop, auto)."""
    import math

    if not isinstance(body, dict):
        raise ValueError("edit: object expected")
    out: dict = {}
    if body.get("style") not in (None, ""):
        if body["style"] not in styles:
            raise ValueError(f"unknown style '{body['style']}'")
        out["style"] = body["style"]
    out["style_overrides"] = clean_overrides(body.get("style_overrides") or {})
    if body.get("layout") not in (None, ""):
        if body["layout"] not in LAYOUTS:
            raise ValueError(f"unknown layout '{body['layout']}'")
        out["layout"] = body["layout"]
    if body.get("crop_x") is not None:
        x = body["crop_x"]
        if isinstance(x, bool) or not isinstance(x, int | float) or not math.isfinite(x) or not 0.0 <= x <= 1.0:
            raise ValueError("crop_x: between 0 and 1")
        if out.get("layout") in (None, "auto", "crop"):
            out["crop_x"] = round(float(x), 4)
    for k, most in (("cliff_text", 60), ("hook_text", 80), ("label_text", 40), ("cliff_next", 40)):
        if body.get(k) is not None:
            t = body[k]
            if not isinstance(t, str) or len(t) > most:
                raise ValueError(f"{k}: text with at most {most} characters")
            out[k] = " ".join(t.split())
    for k in ("hook", "captions", "progress_bar"):
        if body.get(k) is not None:
            if not isinstance(body[k], bool):
                raise ValueError(f"{k}: true or false")
            out[k] = body[k]
    return ClipEdit(**out)


def visual_key(clip, pipeline: dict) -> str:
    """What the clean editor video depends on beyond the run settings: times and picture settings."""
    fmt = pipeline["output"]["formats"][0]
    d = {"start": round(clip.start, 3), "end": round(clip.end, 3), "layout": pipeline["output"].get("layout"),
         "cfg": pipeline["layout"], "subs": pipeline["burned_subs"], "faces": pipeline.get("faces"),
         "peak": clip.peak, "fmt": fmt, "size": pipeline["format_sizes"].get(fmt)}
    return hashlib.sha1(json.dumps(d, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def edit_key(edit: ClipEdit | None) -> str:
    if edit is None or edit == ClipEdit():
        return ""
    return hashlib.sha1(json.dumps(edit.model_dump(), sort_keys=True).encode("utf-8")).hexdigest()[:12]


# --- word corrections ---------------------------------------------------------

def edits_in(rev: Review, start: float, end: float, words: list | None = None) -> dict[str, str]:
    """Corrections of words the captions of [start, end] show. With the transcript words the rule is the same
    as captions.clip_words (a word that overlaps the clip); without them, by word start only."""
    if not rev.words:
        return {}
    if words is not None:
        keys = {wkey(w.start) for w in words if w.end > start and w.start < end}
        return {k: v for k, v in sorted(rev.words.items()) if k in keys}
    return {k: v for k, v in sorted(rev.words.items()) if start - 0.05 <= float(k) <= end + 0.05}


def words_key(rev: Review, start: float, end: float, words: list | None = None) -> str:
    e = edits_in(rev, start, end, words)
    return hashlib.sha1(json.dumps(e, ensure_ascii=False).encode("utf-8")).hexdigest()[:12] if e else ""


def corrected(tr: Transcript, rev: Review) -> Transcript:
    """Transcript with the person's word corrections (an empty text removes the word)."""
    if not rev.words:
        return tr
    segs = []
    for s in tr.segments:
        words: list[Word] = []
        for w in s.words:
            new = rev.words.get(wkey(w.start))
            if new is None:
                words.append(w)
            elif new.strip():
                words.append(w.model_copy(update={"w": new.strip()}))
        segs.append(s.model_copy(update={"words": words}))
    return tr.model_copy(update={"segments": segs})


def transcript(job, rev: Review | None = None) -> Transcript:
    return corrected(job.load_model("transcript.json", Transcript), rev if rev is not None else load(job))


def all_words(tr: Transcript) -> list[Word]:
    return [w for s in tr.segments for w in s.words]


# --- corrections log (M17) ------------------------------------------------------

def log_correction(data_dir: Path, job, entry: dict) -> None:
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "job_id": job.manifest.job_id,
           "source": job.manifest.source.value, **entry}
    path = Path(data_dir) / CORRECTIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


__all__ = ["ClipReview", "Review", "load", "save", "apply", "planned", "locked", "corrected", "transcript",
           "edits_in", "words_key", "log_correction", "wkey"]
