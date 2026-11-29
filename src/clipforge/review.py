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

from .models import ClipReview, Plan, PlannedClip, Review, Transcript, Word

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
                               status="rejected" if r.review == "rejected" else "edited", origin="user"))
    return out


def planned(job, plan: Plan | None = None) -> list[PlannedClip]:
    plan = plan or job.load_model("plan.json", Plan)
    return apply(plan.clips, load(job))


def locked(clip: PlannedClip) -> bool:
    """A person set these times: the quality rounds must not move them."""
    return clip.status == "edited" or clip.origin == "user"   # "edited" = own times (a new title is not)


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
