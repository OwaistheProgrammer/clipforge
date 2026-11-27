"""Boundaries: add small pads around each candidate without cutting into neighbour words."""

from __future__ import annotations

from ..models import Candidates, Plan, PlannedClip, ProbeInfo, Signals, Transcript
from .select import apply_signals
from .signals import combined

VERSION = "4"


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


def scored_moments(cands: Candidates, tr: Transcript, sig: Signals | None, pipeline: dict) -> tuple[Candidates, int]:
    """LLM candidates + signals (heatmap) -> all moments with final scores. Returns (moments, added)."""
    sc = dict(pipeline["signals"])
    weights = dict(sc["weights"])
    use_heat = bool(sig and weights.get("heat", 0) > 0 and sig.series.get("heat"))
    if use_heat and not sc.get("events_with_heat", True):
        weights = {"heat": weights["heat"]}
    if not use_heat:
        sc["weight"] = sc.get("weight_no_heat", sc["weight"])
    series = combined(sig.series, weights) if sig else []
    if not series or cands.fallback_used:
        return cands, 0
    cc = pipeline["clips"]
    reason = ("Zuschauer haben diese Stelle besonders oft angesehen (YouTube-Heatmap)." if use_heat
              else "Starke Reaktion im Ton (Lachen, Applaus oder Rufe).")
    mixed, added = apply_signals(cands.candidates, tr.segments, series, sc, cc["min_s"], cc["max_s"], reason)
    mixed.sort(key=lambda c: c.start)
    mixed = [c.model_copy(update={"id": f"cand_{i:02d}"}) for i, c in enumerate(mixed, 1)]
    return cands.model_copy(update={"candidates": mixed}), added


def run(job, pipeline: dict) -> dict:
    tr = job.load_model("transcript.json", Transcript)
    sig = job.load_model("signals.json", Signals) if job.path("signals.json").exists() else None
    cands, added = scored_moments(job.load_model("candidates.json", Candidates), tr, sig, pipeline)
    job.save_model("moments.json", cands)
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
    warnings = [f"{added} moment(s) added around signal peaks (heatmap or laughter) the LLM missed"] if added else []
    return {"outputs": ["moments.json", "plan.json"], "warnings": warnings}
