"""Boundaries: add small pads around each candidate without cutting into neighbour words."""

from __future__ import annotations

from ..models import Candidates, Plan, PlannedClip, ProbeInfo, Transcript

VERSION = "2"


def padded(start: float, end: float, all_words: list, pad_before: float, pad_after: float,
           duration: float) -> tuple[float, float]:
    prev_end = max((w.end for w in all_words if w.end <= start + 1e-3), default=0.0)
    next_start = min((w.start for w in all_words if w.start >= end - 1e-3), default=duration)
    s = max(start - pad_before, prev_end, 0.0)
    e = min(end + pad_after, next_start, duration)
    return round(s, 3), round(max(e, s + 0.5), 3)


def to_render(cands: Candidates, min_score: int, max_count: int) -> list:
    """Moments that become finished clips: score >= min_score (best first), at most max_count,
    always at least the best one. Fallback picks (no LLM) have no real score and are all kept."""
    ranked = sorted(cands.candidates, key=lambda c: c.score, reverse=True)
    if cands.fallback_used and all(c.score == 0 for c in ranked):
        chosen = ranked[:max_count]
    else:
        chosen = [c for c in ranked if c.score >= min_score][:max_count] or ranked[:1]
    return sorted(chosen, key=lambda c: c.start)


def run(job, pipeline: dict) -> dict:
    cands = job.load_model("candidates.json", Candidates)
    tr = job.load_model("transcript.json", Transcript)
    probe = job.load_model("probe.json", ProbeInfo)
    words = [w for s in tr.segments for w in s.words]
    b = pipeline["boundaries"]
    cc = pipeline["clips"]
    clips = []
    for i, c in enumerate(to_render(cands, cc["render_min_score"], cc["render_max"]), 1):
        # a hard-cut candidate (one very long segment) ends mid-segment: snap to the last word inside
        end = c.end
        inside = [w for w in words if c.start - 1e-3 <= w.start and w.end <= end + 1e-3]
        if inside:
            end = inside[-1].end
        s, e = padded(c.start, end, words, b["pad_before_s"], b["pad_after_s"], probe.duration_s)
        clips.append(PlannedClip(clip_id=f"c{i:02d}", candidate_id=c.id, start=s, end=e,
                                 title=c.title, reason=c.reason, score=c.score))
    job.save_model("plan.json", Plan(clips=clips))
    return {"outputs": ["plan.json"]}
