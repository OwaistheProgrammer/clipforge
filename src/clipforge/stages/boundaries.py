"""Boundaries: final scores (rubric + signals), short/medium/long variants, small pads around each clip."""

from __future__ import annotations

import math

from ..models import RUBRIC, Candidate, Candidates, Plan, PlannedClip, ProbeInfo, Segment, Signals, Story, Transcript
from .select import apply_signals, clean_story_title
from .signals import combined

VERSION = "7"


def padded(start: float, end: float, all_words: list, pad_before: float, pad_after: float,
           duration: float) -> tuple[float, float]:
    prev_end = max((w.end for w in all_words if w.end <= start + 1e-3), default=0.0)
    next_start = min((w.start for w in all_words if w.start >= end - 1e-3), default=duration)
    s = max(start - pad_before, prev_end, 0.0)
    e = min(end + pad_after, next_start, duration)
    return round(s, 3), round(max(e, s + 0.5), 3)


def rubric_score(c: Candidate, weights: dict) -> int | None:
    """0-100 from the LLM's rubric (hook, payoff, standalone, emotion), None if the LLM gave none."""
    vals = {k: getattr(c, k) for k in RUBRIC}
    if any(v is None for v in vals.values()):
        return None
    total = sum(weights.get(k, 0.0) for k in RUBRIC) or 1.0
    return int(round(10 * sum(weights.get(k, 0.0) * v for k, v in vals.items()) / total))


def with_rubric(cands: Candidates, scoring: dict) -> Candidates:
    """LLM score mixed with the rubric score (rubric_mix 0 = LLM score only, 1 = rubric only)."""
    m = float(scoring.get("rubric_mix", 0.0))
    out = []
    for c in cands.candidates:
        r = rubric_score(c, scoring.get("rubric_weights", {}))
        if r is not None and m > 0:
            s = int(round((1 - m) * c.score + m * r))
            c = c.model_copy(update={"score": s, "llm_score": s})
        out.append(c)
    return cands.model_copy(update={"candidates": out})


def variant_range(segs: list[Segment], c: Candidate, target_s: float | None, min_s: float, max_s: float,
                  not_before: float, shorter: bool = True) -> tuple[float, float]:
    """Clip times for one variant. The end stays (the LLM's punchline end), only the start moves:
    later for short clips (never past the peak), earlier for long ones (never into the previous moment).
    target_s None = the LLM's own range (medium)."""
    if target_s is None:
        return c.start, c.end
    idx = {s.id: i for i, s in enumerate(segs)}
    if c.start_seg not in idx or c.end_seg not in idx:
        return c.start, c.end
    a = idx[c.start_seg]
    peak = idx.get(c.peak_seg, a) if c.peak_seg is not None else a
    # short is never longer and long never shorter than the LLM's own range
    lo, hi = (a, peak) if shorter else (0, a)
    options = [i for i in range(lo, hi + 1)
               if segs[i].start >= not_before - 1e-3 and min_s <= c.end - segs[i].start <= max_s]
    if not options:
        return c.start, c.end
    best = min(options, key=lambda i: (abs(c.end - segs[i].start - target_s), abs(i - a)))
    return segs[best].start, c.end


def variants(segs: list[Segment], c: Candidate, others: list[Candidate], vcfg: dict, min_s: float,
             max_s: float) -> dict[str, tuple[float, float]]:
    not_before = max((o.end for o in others if o is not c and o.end <= c.start + 1e-3), default=0.0)
    return {"short": variant_range(segs, c, vcfg["short_s"], min_s, max_s, not_before, shorter=True),
            "medium": (c.start, c.end),
            "long": variant_range(segs, c, vcfg["long_s"], min_s, max_s, not_before, shorter=False)}


def _cuts(inside: list[Segment], story: Story, n: int, part_min_s: float, part_max_s: float,
          window_s: float) -> list[float] | None:
    """n - 1 cut times at sentence ends, or None. Every cut leaves a rest that still fits the remaining parts."""
    total = story.end - story.start
    cuts, start = [], story.start
    for k in range(1, n):
        ideal = story.start + total * k / n
        left = n - k                       # parts still to come after this cut
        best, best_cost = None, None
        for i, s in enumerate(inside[:-1]):
            rest = story.end - inside[i + 1].start     # the next part starts with the next sentence
            if not (part_min_s <= s.end - start <= part_max_s):
                continue
            if not (part_min_s * left <= rest <= part_max_s * left):
                continue
            gap = inside[i + 1].start - s.end
            bonus = (3.0 if s.text.rstrip().endswith("?") else 0.0) + min(gap, 1.0) * 2.0
            cost = abs(s.end - ideal) - (bonus if abs(s.end - ideal) <= window_s else 0.0)
            if best_cost is None or cost < best_cost:
                best, best_cost, nxt = s, cost, inside[i + 1].start
        if best is None:
            return None
        cuts.append(best.end)
        start = nxt
    return cuts


def split_parts(segs: list[Segment], story: Story, part_min_s: float, part_max_s: float,
                 window_s: float = 6.0) -> list[tuple[float, float]]:
    """Cut a story into parts at sentence borders: as many parts as needed so each is at most part_max_s,
    cuts near equal lengths, preferring a question or a pause (makes viewers want the next part)."""
    inside = [s for s in segs if s.start >= story.start - 1e-3 and s.end <= story.end + 1e-3]
    if not inside:
        return [(story.start, story.end)]
    total = story.end - story.start
    n0 = max(1, math.ceil(total / part_max_s))
    for n in range(n0, n0 + 3):            # one more part when the sentences do not allow n
        cuts = _cuts(inside, story, n, part_min_s, part_max_s, window_s)
        if cuts is not None:
            break
    else:
        cuts = []
    edges = [story.start] + cuts + [story.end]
    out = []
    for a, b in zip(edges, edges[1:]):
        # a part after a cut starts at the next sentence, not in the pause
        if a != story.start:
            following = [s for s in inside if s.start >= a - 1e-3]
            a = following[0].start if following else a
        out.append((round(a, 3), round(b, 3)))
    return out


def to_render(cands: Candidates, min_score: int, max_count: int) -> list:
    """Moments that become finished clips: score >= min_score (best first), at most max_count,
    always at least the best one. Fallback picks (no LLM) have no real score and are all kept."""
    ranked = sorted(cands.candidates, key=lambda c: c.score, reverse=True)
    if cands.fallback_used and all(c.score == 0 for c in ranked):
        chosen = ranked[:max_count]
    else:
        chosen = [c for c in ranked if c.score >= min_score][:max_count] or ranked[:1]
    return sorted(chosen, key=lambda c: c.start)


CROWD = ("heat", "chat", "clips")


def scored_moments(cands: Candidates, tr: Transcript, sig: Signals | None, pipeline: dict) -> tuple[Candidates, int]:
    """LLM candidates + signals (heatmap) -> all moments with final scores. Returns (moments, added)."""
    sc = dict(pipeline["signals"])
    weights = dict(sc["weights"])
    # crowd signals: what viewers did (YouTube heatmap, Twitch chat and clips) - much stronger than sound alone
    crowd = [k for k in CROWD if sig and weights.get(k, 0) > 0 and sig.series.get(k)]
    use_heat = bool(crowd)
    if use_heat and not sc.get("events_with_heat", True):
        weights = {k: weights[k] for k in crowd}
    if not use_heat:
        sc["weight"] = sc.get("weight_no_heat", sc["weight"])
    series = combined(sig.series, weights) if sig else []
    if not series or cands.fallback_used:
        return with_rubric(cands, pipeline.get("scoring", {})), 0
    cc = pipeline["clips"]
    cands = with_rubric(cands, pipeline.get("scoring", {}))
    reason = ("Zuschauer haben diese Stelle besonders oft angesehen (YouTube-Heatmap)." if "heat" in crowd
              else "Der Chat ist hier explodiert oder Zuschauer haben die Stelle geclippt (Twitch)." if crowd
              else "Viel Action: laute Reaktion und Bewegung im Bild." if sc.get("motion")
              else "Starke Reaktion im Ton (Lachen, Applaus oder Rufe).")
    mixed, added = apply_signals(cands.candidates, tr.segments, series, sc, cc["min_s"], cc["max_s"], reason)
    mixed.sort(key=lambda c: c.start)
    mixed = [c.model_copy(update={"id": f"cand_{i:02d}"}) for i, c in enumerate(mixed, 1)]
    return cands.model_copy(update={"candidates": mixed}), added


def run(job, pipeline: dict) -> dict:
    tr = job.load_model("transcript.json", Transcript)
    sig = job.load_model("signals.json", Signals) if job.path("signals.json").exists() else None
    from . import parts as parts_mode
    whole = parts_mode.enabled(pipeline)       # M19: the range in parts, no moments
    if whole:
        cands, added = job.load_model(parts_mode.FILE, Candidates), 0
    else:
        cands, added = scored_moments(job.load_model("candidates.json", Candidates), tr, sig, pipeline)
    cc = pipeline["clips"]
    vcfg = pipeline["variants"]
    cands = cands.model_copy(update={"candidates": [
        c.model_copy(update={"variants": variants(tr.segments, c, cands.candidates, vcfg, cc["min_s"], cc["max_s"])})
        for c in cands.candidates]})
    sc = pipeline["series"]
    if whole:
        stories = [s.model_copy(update={"parts": parts_mode.parts_of(job, pipeline, tr.segments)}) for s in cands.stories]
    else:
        stories = [s.model_copy(update={"parts": split_parts(tr.segments, s, sc["part_min_s"], sc["part_max_s"]),
                                        "title": clean_story_title(s.title)})
                   for s in cands.stories]
    cands = cands.model_copy(update={"stories": stories})
    job.save_model("moments.json", cands)
    probe = job.load_model("probe.json", ProbeInfo)
    words = [w for s in tr.segments for w in s.words]
    seg_by_id = {s.id: s for s in tr.segments}
    b = pipeline["boundaries"]
    which = vcfg["render"]
    clips = []
    for i, c in enumerate(to_render(cands, cc["render_min_score"], cc["render_max"]) if cands.candidates else [], 1):
        start, end = c.variants.get(which, (c.start, c.end))
        # a hard-cut candidate (one very long segment) ends mid-segment: snap to the last word inside
        inside = [w for w in words if start - 1e-3 <= w.start and w.end <= end + 1e-3]
        if inside:
            end = inside[-1].end
        s, e = padded(start, end, words, b["pad_before_s"], b["pad_after_s"], probe.duration_s)
        peak = seg_by_id[c.peak_seg].start if c.peak_seg in seg_by_id else None
        clips.append(PlannedClip(clip_id=f"c{i:02d}", candidate_id=c.id, start=s, end=e, title=c.title,
                                 reason=c.reason, score=c.score, variant=which, peak=peak))
    chosen = stories if whole else [s for s in sorted(stories, key=lambda s: s.score, reverse=True)
                                    if s.score >= sc["render_min_score"] and len(s.parts) > 1][:sc["render_max"]]
    for si, s in enumerate(sorted(chosen, key=lambda s: s.start), 1):
        for k, (ps, pe) in enumerate(s.parts, 1):
            a, e = padded(ps, pe, words, b["pad_before_s"], b["pad_after_s"], probe.duration_s)
            if whole:      # parts touch each other: no pad into the next part, never outside the range
                a, e = max(a, ps if k > 1 else s.start), min(e, pe if k < len(s.parts) else s.end)
            clips.append(PlannedClip(clip_id=f"s{si:02d}p{k}", candidate_id=s.id, start=a, end=e, title=s.title,
                                     reason=s.reason, score=s.score, series_id=s.id, part=k, parts=len(s.parts)))
    job.save_model("plan.json", Plan(clips=clips))
    warnings = [f"{added} moment(s) added around signal peaks (heatmap or laughter) the LLM missed"] if added else []
    return {"outputs": ["moments.json", "plan.json"], "warnings": warnings}
