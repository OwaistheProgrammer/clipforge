"""Select: the LLM picks segment ranges; code computes times, fixes lengths and overlaps.

Rule: the LLM only returns segment IDs. All times come from the transcript.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Callable

from pydantic import ValidationError

from ..config import PROMPTS_DIR
from ..models import (RUBRIC, Candidate, Candidates, LlmCandidate, LlmSelection, LlmSelectionV4, LlmSelectionV5,
                      Segment, Signals, SourceInfo, Story, Transcript)
from ..text import join_words

VERSION = "4"

LlmFn = Callable[[str], str]  # prompt -> raw JSON text


from .. import llm as llm_mod  # noqa: E402
from ..llm import LlmUnavailable  # noqa: E402,F401  (kept here: older imports use select.LlmUnavailable)


# --- prompt -----------------------------------------------------------------

def prompt_text(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def schema_for(template: str) -> type:
    """select_v4+ prompts ask for a peak and a rubric, select_v5+ also for stories: use the strict schema."""
    if "stories" in template:
        return LlmSelectionV5
    return LlmSelectionV4 if "peak_seg" in template else LlmSelection


def prompt_hash(name: str) -> str:
    return hashlib.sha256(prompt_text(name).encode("utf-8")).hexdigest()[:16]


def _mmss(t: float) -> str:
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def format_transcript(segs: list[Segment], compact: bool = False, marks: dict[int, str] | None = None) -> str:
    if compact:  # select_v2+: no clock time, whole seconds (numbers are token-expensive)
        marks = marks or {}
        return "\n".join(f"[{s.id}] ({round(s.end - s.start)}s){' ' + marks[s.id] if s.id in marks else ''} {s.text}"
                         for s in segs)
    return "\n".join(f"[{s.id}] {_mmss(s.start)} ({s.end - s.start:.1f}s) {s.text}" for s in segs)


def make_blocks(segs: list[Segment], block_s: float, max_gap_s: float = 2.0) -> tuple[list[Segment], dict[int, tuple[int, int]]]:
    """Merge sentence units into blocks of about block_s seconds for the LLM.

    Returns the blocks (ids 0..n) and block id -> (first segment id, last segment id).
    Blocks only end at unit borders, so clips still start and end at sentence borders.
    """
    blocks: list[Segment] = []
    mapping: dict[int, tuple[int, int]] = {}
    cur: list[Segment] = []

    def flush() -> None:
        bid = len(blocks)
        blocks.append(Segment(id=bid, start=cur[0].start, end=cur[-1].end, text=join_words([s.text for s in cur]),
                              words=[w for s in cur for w in s.words]))
        mapping[bid] = (cur[0].id, cur[-1].id)

    for s in segs:
        if cur and (s.start - cur[-1].end > max_gap_s or cur[-1].end - cur[0].start >= block_s):
            flush()
            cur = []
        cur.append(s)
    if cur:
        flush()
    return blocks, mapping


def to_segment_ids(sel: LlmSelection, mapping: dict[int, tuple[int, int]]) -> LlmSelection:
    """Translate block ids chosen by the LLM back to segment ids (unknown ids are dropped)."""
    out = []
    for c in sel.candidates:
        a, b = sorted((c.start_seg, c.end_seg))
        if a in mapping and b in mapping:
            # the peak block's first sentence; a peak outside the clip is dropped
            peak = mapping[c.peak_seg][0] if c.peak_seg is not None and a <= c.peak_seg <= b else None
            out.append(c.model_copy(update={"start_seg": mapping[a][0], "end_seg": mapping[b][1], "peak_seg": peak}))
    stories = []
    for s in sel.stories:
        a, b = sorted((s.start_seg, s.end_seg))
        if a in mapping and b in mapping:
            stories.append(s.model_copy(update={"start_seg": mapping[a][0], "end_seg": mapping[b][1]}))
    return LlmSelection(candidates=out, stories=stories)


def windows(segs: list[Segment], max_chars: int) -> list[list[Segment]]:
    """Split the transcript into windows that fit the LLM context (with a small overlap)."""
    out, cur, size = [], [], 0
    for s in segs:
        line = len(s.text) + 24
        if cur and size + line > max_chars:
            out.append(cur)
            cur = cur[-5:]  # overlap so a good moment at the border is not lost
            size = sum(len(x.text) + 24 for x in cur)
        cur.append(s)
        size += line
    if cur:
        out.append(cur)
    return out


def build_prompt(template: str, segs: list[Segment], n_clips: int, min_s: float, max_s: float,
                 language: str | None, reason_language: str, compact: bool = False,
                 marks: dict[int, str] | None = None, title: str = "", series: dict | None = None) -> str:
    series = series or {}
    return template.format(n_clips=n_clips, max_candidates=n_clips, min_s=int(min_s), max_s=int(max_s),
                           max_stories=series.get("max_stories", 0), story_min_s=int(series.get("story_min_s", 0)),
                           story_max_s=int(series.get("story_max_s", 0)),
                           language=language or "same as transcript", reason_language=reason_language,
                           title=title or "unknown", transcript=format_transcript(segs, compact, marks))


# --- Ollama -----------------------------------------------------------------

def ollama_preflight(url: str, model: str) -> None:
    """Kept for eval scripts; the stages use llm.make (any provider)."""
    llm_mod._ollama_preflight({"base_url": url, "model": model})


def ollama_fn(url: str, llm: dict, timeout_s: float, schema: type = LlmSelection) -> LlmFn:
    """Kept for eval scripts; the stages use llm.make (any provider)."""
    return llm_mod._ollama({**llm, "base_url": url}, timeout_s, schema)


def make_llm(settings, schema: type, timeout_s: float) -> LlmFn:
    """The run's LLM (provider from profiles.toml or config/local.toml), raises LlmUnavailable."""
    return llm_mod.make(settings.profile["llm"], timeout_s, schema, settings.ollama_url)


# --- validation and repair --------------------------------------------------

def parse_selection(raw: str, schema: type = LlmSelection) -> LlmSelection:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    parsed = schema.model_validate_json(text)
    return LlmSelection(candidates=[LlmCandidate(**c.model_dump()) for c in parsed.candidates],
                        stories=list(getattr(parsed, "stories", [])))


def fit_length(c: LlmCandidate, segs: list[Segment], min_s: float, max_s: float) -> tuple[int, int] | None:
    """Extend or shrink a segment range to min_s..max_s. Returns (start_idx, end_idx) into segs."""
    by_id = {s.id: i for i, s in enumerate(segs)}
    if c.start_seg not in by_id or c.end_seg not in by_id:
        return None
    a, b = sorted((by_id[c.start_seg], by_id[c.end_seg]))

    def dur(x: int, y: int) -> float:
        return segs[y].end - segs[x].start

    # too long: drop segments from the end (keep the hook at the start)
    while b > a and dur(a, b) > max_s:
        b -= 1
    # too short: add segments, prefer after, then before
    while dur(a, b) < min_s:
        grow_after = b + 1 < len(segs) and dur(a, b + 1) <= max_s
        grow_before = a > 0 and dur(a - 1, b) <= max_s
        if grow_after:
            b += 1
        elif grow_before:
            a -= 1
        else:
            break
    if dur(a, b) < min_s:
        return None
    return a, b


def resolve(sel: LlmSelection, segs: list[Segment], min_s: float, max_s: float) -> list[Candidate]:
    """Turn LLM picks into candidates with times; drop invalid ones and overlaps (best score wins)."""
    fitted: list[Candidate] = []
    for c in sel.candidates:
        r = fit_length(c, segs, min_s, max_s)
        if r is None:
            continue
        a, b = r
        end = min(segs[b].end, segs[a].start + max_s)  # one very long segment: hard cut, fixed later by pads
        peak = c.peak_seg if c.peak_seg is not None and segs[a].id <= c.peak_seg <= segs[b].id else None
        fitted.append(Candidate(id="", start_seg=segs[a].id, end_seg=segs[b].id, title=c.title.strip(),
                                reason=c.reason.strip(), score=c.score, start=segs[a].start, end=end,
                                peak_seg=peak, **{k: getattr(c, k) for k in RUBRIC}))
    fitted.sort(key=lambda x: x.score, reverse=True)
    kept: list[Candidate] = []
    for c in fitted:
        if all(c.end <= k.start or c.start >= k.end for k in kept):
            kept.append(c)
    return kept


_PART_TAG = re.compile(r"^\s*(?:teil|part|parte|partie)\s*\d+\s*(?:/\s*\d+)?\s*[:.\-–—]\s*"
                       r"|\s*[(\[]\s*(?:teil|part|parte|partie)\s*\d*(?:\s*/\s*\d+)?\s*[)\]]\s*$", re.I)


def active_prompt(pipeline: dict) -> str:
    """The select prompt in use: the series prompt when [series] enabled, else [select] prompt."""
    s = pipeline.get("series", {})
    return s["prompt"] if s.get("enabled") and s.get("prompt") else pipeline["select"]["prompt"]


def clean_story_title(title: str) -> str:
    """Drop part numbers the LLM puts into a story title ("Teil 1: ...", "... (Part 1)"): the label adds them."""
    out = _PART_TAG.sub("", title.strip()).strip()
    return out or title.strip()


def resolve_stories(sel: LlmSelection, segs: list[Segment], min_s: float, max_s: float) -> list[Story]:
    """Stories with times, fitted to min_s..max_s; overlapping stories: the better one wins."""
    fitted = []
    for s in sel.stories:
        r = fit_length(s, segs, min_s, max_s)
        if r is None:
            continue
        a, b = r
        fitted.append(Story(id="", start_seg=segs[a].id, end_seg=segs[b].id, title=clean_story_title(s.title),
                            reason=s.reason.strip(), score=s.score, start=segs[a].start, end=segs[b].end))
    kept: list[Story] = []
    for s in sorted(fitted, key=lambda x: x.score, reverse=True):
        if all(s.end <= k.start or s.start >= k.end for k in kept):
            kept.append(s)
    return kept


def heuristic(segs: list[Segment], n: int, min_s: float, max_s: float, taken: list[Candidate]) -> list[Candidate]:
    """Fallback without LLM: the densest speech windows of about (min+max)/2 seconds."""
    target = (min_s + max_s) / 2
    options = []
    for i in range(len(segs)):
        j = i
        while j + 1 < len(segs) and segs[j + 1].end - segs[i].start <= target:
            j += 1
        d = segs[j].end - segs[i].start
        if d < min_s:
            continue
        words = sum(len(s.words) for s in segs[i:j + 1])
        options.append((words / d, i, j))
    options.sort(reverse=True)
    out: list[Candidate] = []
    for _, i, j in options:
        if len(out) >= n:
            break
        s, e = segs[i].start, segs[j].end
        if all(e <= k.start or s >= k.end for k in taken + out):
            out.append(Candidate(id="", start_seg=segs[i].id, end_seg=segs[j].id, title=segs[i].text[:80],
                                 reason="Automatische Auswahl ohne KI (dichteste Sprechstelle).", score=0,
                                 start=s, end=e))
    return out


def no_overlap(cands: list[Candidate]) -> list[Candidate]:
    """Keep the best-scored candidates that do not overlap each other."""
    kept: list[Candidate] = []
    for c in sorted(cands, key=lambda x: x.score, reverse=True):
        if all(c.end <= k.start or c.start >= k.end for k in kept):
            kept.append(c)
    return kept


def around(segs: list[Segment], start: float, end: float, min_s: float, max_s: float) -> tuple[int, int] | None:
    """Sentence-aligned range (segment indexes) covering [start, end], fitted to min_s..max_s."""
    inside = [i for i, s in enumerate(segs) if s.end > start and s.start < end]
    if not inside:
        return None
    c = LlmCandidate.model_construct(start_seg=segs[inside[0]].id, end_seg=segs[inside[-1]].id)
    return fit_length(c, segs, min_s, max_s)


def apply_signals(picked: list[Candidate], segs: list[Segment], series: list[float], cfg: dict,
                  min_s: float, max_s: float,
                  reason: str = "Zuschauer haben diese Stelle besonders oft angesehen (YouTube-Heatmap).",
                  ) -> tuple[list[Candidate], int]:
    """Mix the signal into the scores and add clips around strong peaks the LLM missed.

    Returns the candidates and how many were added."""
    from .signals import peaks, signal_score

    def mix(llm: float, sig: int) -> int:
        return int(round(min(100.0, max(0.0, llm + cfg["weight"] * (sig - cfg["neutral"])))))

    out = []
    for c in picked:
        sig = signal_score(series, c.start, c.end)
        llm = c.score if c.llm_score is None else c.llm_score
        out.append(c.model_copy(update={"llm_score": llm, "signal_score": sig, "score": mix(llm, sig)}))
    added = 0
    for ps, pe in peaks(series, int((min_s + max_s) / 2), cfg["fill_peaks"]):
        if any(c.start < pe and c.end > ps for c in out):
            continue  # the LLM already has a clip there
        r = around(segs, ps, pe, min_s, max_s)
        if r is None and cfg.get("time_moments"):
            # M21 gameplay: no sentence there (game sound only), the peak window itself is the moment
            sig = signal_score(series, ps, pe)
            out.append(Candidate(id="", start_seg=0, end_seg=0, title=f"Highlight {added + 1}", reason=reason,
                                 score=mix(cfg["fill_llm_score"], sig), start=ps, end=pe, llm_score=None,
                                 signal_score=sig, signal_reason=reason))
            added += 1
            continue
        if r is None:
            continue
        a, b = r
        start, end = segs[a].start, min(segs[b].end, segs[a].start + max_s)
        sig = signal_score(series, start, end)
        text = join_words([s.text for s in segs[a:b + 1]])
        out.append(Candidate(id="", start_seg=segs[a].id, end_seg=segs[b].id, title=text[:77] + ("..." if len(text) > 77 else ""),
                             reason=reason, score=mix(cfg["fill_llm_score"], sig), start=start, end=end,
                             llm_score=None, signal_score=sig, signal_reason=reason))
        added += 1
    return no_overlap(out), added


def select(transcript: Transcript, llm_fn: LlmFn | None, n_clips: int, min_s: float, max_s: float,
           template: str, reason_language: str, max_chars: int, retries: int, log=print,
           block_s: float = 0.0, min_fill: int = 1, signals: Signals | None = None,
           sig_cfg: dict | None = None, title: str = "", series: dict | None = None,
           stories_out: list[Story] | None = None) -> tuple[list[Candidate], list[str], bool]:
    """n_clips = most moments the LLM may return. The fallback rule only fills up to min_fill.
    series + stories_out: with a select_v5+ prompt, the stories found are appended to stories_out."""
    segs = transcript.segments
    warnings: list[str] = []
    picked: list[Candidate] = []
    heat = (signals.series.get("heat") if signals else None) or []
    if signals and not heat:       # Twitch (M15): chat spikes and viewer clips are marked HOT the same way
        from .signals import combined
        crowd = {k: v for k, v in signals.series.items() if k in ("chat", "clips") and v}
        heat = combined(crowd, {k: 1.0 for k in crowd}) if crowd else []
    schema = schema_for(template)
    stories: list[Story] = []
    if llm_fn is not None:
        # block_s > 0: the LLM sees blocks of a few seconds instead of every short sentence
        units, mapping = make_blocks(segs, block_s) if block_s > 0 else (segs, None)
        marks = {}
        if heat and sig_cfg and mapping is not None:
            from .signals import block_marks
            marks = block_marks(units, heat, sig_cfg["hot_share"], sig_cfg["warm_share"])
        wins = windows(units, max_chars)
        total = max(units[-1].end - units[0].start, 1.0)
        stop = False
        for wi, win in enumerate(wins):
            if stop:
                break
            share = (win[-1].end - win[0].start) / total
            per_window = n_clips if len(wins) == 1 else max(2, math.ceil(n_clips * share))
            prompt = build_prompt(template, win, per_window, min_s, max_s, transcript.language, reason_language,
                                  compact=mapping is not None, marks=marks, title=title, series=series)
            for attempt in range(retries + 1):
                try:
                    log(f"          LLM window {wi + 1}/{len(wins)}, try {attempt + 1}")
                    sel = parse_selection(llm_fn(prompt), schema)
                    if mapping is not None:
                        sel = to_segment_ids(sel, mapping)
                    picked += resolve(sel, segs, min_s, max_s)
                    if series:
                        stories += resolve_stories(sel, segs, series["story_min_s"], series["story_max_s"])
                    break
                except llm_mod.LlmCallError as e:
                    warnings.append(f"LLM call failed (window {wi + 1}, try {attempt + 1}): {str(e)[:200]}")
                    if e.permanent:            # key wrong or model unknown: no other window can work either
                        stop = True
                        break
                except (ValidationError, ValueError, json.JSONDecodeError) as e:
                    warnings.append(f"invalid LLM answer (window {wi + 1}, try {attempt + 1}): {str(e)[:160]}")
        # overlaps between windows
        picked = resolve(LlmSelection(candidates=[LlmCandidate(**c.model_dump(include=set(LlmCandidate.model_fields)))
                                                  for c in picked]), segs, min_s, max_s)[:n_clips]
        for c in picked:
            c.llm_score = c.score
        if stories and stories_out is not None:   # overlaps between windows, then the best ones
            again = LlmSelection(candidates=[], stories=stories)
            best = resolve_stories(again, segs, series["story_min_s"], series["story_max_s"])
            best = sorted(best[:series["max_stories"]], key=lambda s: s.start)
            stories_out += [s.model_copy(update={"id": f"story_{i:02d}"}) for i, s in enumerate(best, 1)]
    # signals are mixed into the scores later (boundaries stage), so weights can change without a new LLM run
    fallback = False
    if len(picked) < min_fill:
        extra = heuristic(segs, min_fill - len(picked), min_s, max_s, picked)
        if extra:
            fallback = True
            warnings.append(f"{len(extra)} clip(s) chosen by fallback rule instead of LLM")
        picked += extra
    picked.sort(key=lambda c: c.start)
    for i, c in enumerate(picked, 1):
        c.id = f"cand_{i:02d}"
    return picked, warnings, fallback


def max_moments(transcript: Transcript, clip_cfg: dict) -> int:
    """How many moments the LLM may return: grows with video length, within min/max from config."""
    minutes = (transcript.segments[-1].end - transcript.segments[0].start) / 60 if transcript.segments else 0
    n = math.ceil(minutes / 10 * clip_cfg["moments_per_10min"])
    return max(clip_cfg["min_moments"], min(clip_cfg["max_moments"], n))


def run(job, settings, llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    llm = settings.profile["llm"]
    sel_cfg, clip_cfg = p["select"], p["clips"]
    transcript = job.load_model("transcript.json", Transcript)
    warnings: list[str] = []
    if sel_cfg.get("skip_llm"):        # M21 silent gameplay: no words to read, the signals pick (boundaries)
        job.save_model("candidates.json", Candidates(prompt_version=active_prompt(p), model="", candidates=[]))
        log("          keine KI-Auswahl: kaum Sprache, die Momente kommen aus Ton und Bewegung")
        return {"outputs": ["candidates.json"], "device": "CPU", "warnings": []}
    if llm_fn is None:
        try:
            llm_fn = make_llm(settings, schema_for(prompt_text(active_prompt(p))), sel_cfg["timeout_s"])
            log(f"          LLM: {llm_mod.describe(llm)}")
        except LlmUnavailable as e:
            warnings.append(str(e))
            log(f"  [warn]  {e}")
    signals = job.load_model("signals.json", Signals) if job.path("signals.json").exists() else None
    source = job.load_model("source.json", SourceInfo)
    series = p["series"] if "stories" in prompt_text(active_prompt(p)) else None
    stories: list[Story] = []
    picked, w2, fallback = select(
        transcript, llm_fn, max_moments(transcript, clip_cfg), clip_cfg["min_s"], clip_cfg["max_s"],
        prompt_text(active_prompt(p)), sel_cfg["reason_language"],
        int(sel_cfg["max_transcript_tokens"] * sel_cfg["chars_per_token"]), sel_cfg["retries"], log,
        sel_cfg.get("block_s", 0.0), clip_cfg["fallback_clips"], signals, p["signals"], source.title, series, stories)
    warnings += w2
    job.save_model("candidates.json", Candidates(prompt_version=active_prompt(p), model=llm.get("model", ""),
                                                 fallback_used=fallback, candidates=picked, stories=stories))
    # no clip from the LLM (down, key wrong, credit used up): usable, but not cached, so a fixed key counts next run
    no_llm = llm_fn is None or not any(c.llm_score is not None for c in picked)
    return {"outputs": ["candidates.json"], "device": "CPU", "warnings": warnings, "retry": no_llm}
