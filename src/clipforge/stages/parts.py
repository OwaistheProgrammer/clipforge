"""Parts mode (M19): the whole video, or a chosen range, cut into parts in order (Part 1/N, Part 2/N ...).

Replaces the LLM selection: no moments are picked, the range is cut into parts of about [parts] length_s
seconds at sentence ends (a question or a pause is preferred, as for story parts). Without speech
(gameplay) the cut falls on the quietest second near the target. Parts get equal lengths. The parts become one story, so labels,
cliffhanger cards and export work as for M5 series.

Output: parts.json (like candidates.json) with no candidates and one story (score 100). Settings: [parts] in config/pipeline.toml.
"""

from __future__ import annotations

from ..models import Candidates, ProbeInfo, SourceInfo, Story

VERSION = "1"
STORY_ID = "parts"
FILE = "parts.json"           # not candidates.json: switching back to moments keeps the LLM picks


def cfg(pipeline: dict) -> dict:
    return pipeline.get("parts", {})


def enabled(pipeline: dict) -> bool:
    return float(cfg(pipeline).get("length_s") or 0) > 0


def span(pipeline: dict, duration: float) -> tuple[float, float]:
    """The range to cut (source time): [parts] start_s / end_s, 0 / empty = from the start / to the end."""
    c = cfg(pipeline)
    a = max(0.0, float(c.get("start_s") or 0.0))
    b = float(c.get("end_s") or 0.0)
    b = duration if b <= 0 else min(b, duration)
    if b - a < 1.0:
        raise ValueError(f"parts range too short: {a:.0f}-{b:.0f} s")
    return round(a, 3), round(b, 3)


def split(segs, start: float, end: float, length_s: float, c: dict, quiet: list[float] | None = None
          ) -> list[tuple[float, float]]:
    """Cut [start, end] into parts of about length_s: n = round(total / length_s) parts of equal length (so the
    last part is not a short rest). Each cut lies at a sentence end min_share..max_share of the part length after
    the part start; the next part starts with the next sentence. No sentence end there (no speech): the quietest
    second near the target (quiet = loudness per second), else exactly the target. After each cut the rest is
    shared out again, so small shifts do not add up."""
    n = max(1, round((end - start) / length_s))
    window = c.get("window_s", 6.0)
    inside = [s for s in segs if s.start >= start - 1e-3 and s.end <= end + 1e-3]
    out: list[tuple[float, float]] = []
    a = start
    for k in range(n - 1):
        each = (end - a) / (n - k)                    # the rest, shared by the parts still to come
        lo, hi = c.get("min_share", 0.75) * each, c.get("max_share", 1.3) * each
        target = a + each
        best, best_cost, nxt = None, None, None
        for i, s in enumerate(inside):
            if not (lo <= s.end - a <= hi) or s.end >= end - lo:
                continue
            following = inside[i + 1].start if i + 1 < len(inside) else s.end
            gap = following - s.end
            bonus = (3.0 if s.text.rstrip().endswith("?") else 0.0) + min(gap, 1.0) * 2.0
            cost = abs(s.end - target) - (bonus if abs(s.end - target) <= window else 0.0)
            if best_cost is None or cost < best_cost:
                best, best_cost, nxt = s.end, cost, following
        if best is None:                     # no sentence ends here: cut in a quiet second (or at the target)
            cut = target
            if quiet:
                seconds = [t for t in range(int(a + lo) + 1, int(min(a + hi, end - lo)) + 1) if 0 <= t < len(quiet)]
                if seconds:
                    cut = float(min(seconds, key=lambda t: (round(quiet[t], 3), abs(t - target))))
            best, nxt = cut, cut
        out.append((round(a, 3), round(best, 3)))
        a = max(nxt, best)
    out.append((round(a, 3), round(end, 3)))
    return out


def run(job, pipeline: dict) -> dict:
    probe = job.load_model("probe.json", ProbeInfo)
    source = job.load_model("source.json", SourceInfo)
    a, b = span(pipeline, probe.duration_s)
    title = (cfg(pipeline).get("title") or source.title or "Video").strip()[:120]
    story = Story(id=STORY_ID, start_seg=0, end_seg=0, title=title, score=100, start=a, end=b,
                  reason=f"Ganzes Video in Teilen ({a:.0f}–{b:.0f} s)")
    job.save_model(FILE, Candidates(prompt_version="parts", model="", candidates=[], stories=[story]))
    return {"outputs": [FILE], "device": "CPU"}


def parts_of(job, pipeline: dict, segs) -> list[tuple[float, float]]:
    """The parts of the story (boundaries calls this in parts mode)."""
    from .audio import loudness_per_second

    c = cfg(pipeline)
    cands = job.load_model(FILE, Candidates)
    st = cands.stories[0]
    try:
        quiet = loudness_per_second(job.path("audio.wav"))
    except Exception:       # noqa: BLE001  no audio level: cut at the target
        quiet = None
    return split(segs, st.start, st.end, float(c["length_s"]), c, quiet)

