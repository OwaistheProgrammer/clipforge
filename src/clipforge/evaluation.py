"""Golden-set metrics: how well do chosen clips match what viewers replayed most?

Heatmap = YouTube "most replayed" points (start, end, value). Values are rescaled so the
maximum outside the ignored intro is 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Heat:
    start: float
    end: float
    value: float


def clean_heatmap(points: list[dict], ignore_first_s: float) -> list[Heat]:
    pts = [Heat(p["start"] if "start" in p else p["start_time"], p["end"] if "end" in p else p["end_time"], p["value"])
           for p in points]
    pts = [h for h in pts if h.start >= ignore_first_s]
    top = max((h.value for h in pts), default=0.0)
    return [Heat(h.start, h.end, h.value / top) for h in pts] if top > 0 else []


def window_heat(heat: list[Heat], start: float, end: float) -> float:
    """Time-weighted mean heat over [start, end]."""
    total = covered = 0.0
    for h in heat:
        ov = min(end, h.end) - max(start, h.start)
        if ov > 0:
            total += ov * h.value
            covered += ov
    return total / covered if covered > 0 else 0.0


def oracle(heat: list[Heat], window_s: float) -> float:
    """Best mean heat any window of window_s seconds could get."""
    if not heat:
        return 0.0
    return max(window_heat(heat, h.start, h.start + window_s) for h in heat)


def top_segments(heat: list[Heat], share: float) -> list[Heat]:
    n = max(1, int(round(len(heat) * share)))
    return sorted(heat, key=lambda h: h.value, reverse=True)[:n]


@dataclass
class ClipScore:
    start: float
    end: float
    heat: float      # mean heat in the clip (0-1)
    norm: float      # heat / best possible window (0-1)
    lift: float      # heat / mean heat of the video
    hit: bool        # overlaps a top segment


def score_clips(clips: list[tuple[float, float]], heat: list[Heat], top_share: float,
                oracle_window_s: float) -> list[ClipScore]:
    if not heat:
        return []
    best = oracle(heat, oracle_window_s) or 1.0
    mean = sum(h.value * (h.end - h.start) for h in heat) / sum(h.end - h.start for h in heat)
    tops = top_segments(heat, top_share)
    out = []
    for s, e in clips:
        v = window_heat(heat, s, e)
        out.append(ClipScore(s, e, round(v, 3), round(min(v / best, 1.0), 3), round(v / mean if mean else 0, 3),
                             any(min(e, t.end) > max(s, t.start) for t in tops)))
    return out


def random_expectation(heat: list[Heat], durations: list[float], top_share: float, oracle_window_s: float,
                       n: int = 400, seed: int = 0) -> tuple[float, float] | None:
    """Mean norm and hit rate of random clips with the same lengths (the bar to beat)."""
    import random

    if not heat or not durations:
        return None
    rng = random.Random(seed)
    lo, hi = heat[0].start, heat[-1].end
    clips = []
    for i in range(n):
        d = durations[i % len(durations)]
        s = rng.uniform(lo, max(lo, hi - d))
        clips.append((s, s + d))
    sc = score_clips(clips, heat, top_share, oracle_window_s)
    return sum(c.norm for c in sc) / len(sc), sum(c.hit for c in sc) / len(sc)


def recall_good(clips: list[tuple[float, float]], good: list[tuple[float, float]]) -> float | None:
    """Share of user-rated good moments that at least one clip overlaps (None if no ratings)."""
    if not good:
        return None
    found = sum(1 for gs, ge in good if any(min(ce, ge) > max(cs, gs) for cs, ce in clips))
    return found / len(good)
