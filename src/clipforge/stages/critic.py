"""Critic: a strict LLM editor checks all finished clips in one call (M8).

The LLM sees the clip's numbered sentences plus a few around it and answers ok / fix / reject with
sub-scores 0-10. For "fix" it names sentence ids; code turns them into times and validates them.
"""

from __future__ import annotations

import json

import httpx
from pydantic import ValidationError

from ..models import Critique, LlmCritique, LlmCritiques, LlmCritiquesV2, PlannedClip, QcCheck, Segment, SourceInfo, Transcript
from .select import LlmFn, LlmUnavailable, ollama_fn, ollama_preflight, prompt_text

VERSION = "2"
MAX_CHARS_PER_SENTENCE = 300   # token cost: very long sentence units are cut
MAX_CHARS_PER_CLIP = 4000
SAME_TIME_S = 0.3              # a "fix" this close to the current times counts as ok
PARTS = ("hook", "emotion", "standalone", "payoff", "trend")

CHECK_WORDS = {  # failed technical checks in plain words for the LLM
    "length": "length outside the allowed range",
    "start_mid_word": "starts in the middle of a word",
    "end_mid_word": "ends in the middle of a word",
    "silence": "long silence inside",
    "loudness": "loudness off target",
    "black_frames": "black picture",
    "face_in_frame": "face often outside the picture",
    "captions_safe_zone": "captions outside the safe zone",
}

Item = tuple[PlannedClip, list[QcCheck], float, float]   # clip, failed checks, current start, end


def prompt_name(pipeline: dict) -> str:
    return pipeline.get("critic", {}).get("prompt", "critic_v1")


def clip_window(segs: list[Segment], start: float, end: float, n_ctx: int) -> tuple[list[Segment], set[int]]:
    """Sentences of the clip plus n_ctx before and after. Returns (window, ids inside the clip)."""
    idx = [k for k, s in enumerate(segs) if s.start < end and s.end > start]
    if not idx:
        return [], set()
    lo, hi = max(0, idx[0] - n_ctx), min(len(segs), idx[-1] + 1 + n_ctx)
    return segs[lo:hi], {segs[k].id for k in idx}


def _check_text(c: QcCheck) -> str:
    words = CHECK_WORDS.get(c.name, c.name.replace("_", " "))
    return f"{words} ({c.detail})" if c.detail else words


def build_prompt(template: str, items: list[Item], tr: Transcript, source_title: str, pipeline: dict) -> str:
    n_ctx = int(pipeline.get("critic", {}).get("context_segments", 6))
    blocks = []
    for k, (clip, failed, start, end) in enumerate(items, 1):
        window, inside = clip_window(tr.segments, start, end, n_ctx)
        head = f"Clip {k}: \"{clip.title}\", {end - start:.0f}s"
        if clip.part and clip.parts:
            head += f", part {clip.part} of {clip.parts}"
        lines = [head]
        bad = [_check_text(c) for c in failed if not c.passed]
        if bad:
            lines.append("Technical problems: " + "; ".join(bad))
        size = 0
        for s in window:
            text = s.text if len(s.text) <= MAX_CHARS_PER_SENTENCE else s.text[:MAX_CHARS_PER_SENTENCE] + " ..."
            line = f"{'>' if s.id in inside else ' '} [{s.id}] ({round(s.end - s.start)}s) {text}"
            size += len(line)
            if size > MAX_CHARS_PER_CLIP:
                lines.append("  ...")
                break
            lines.append(line)
        blocks.append("\n".join(lines))
    clips_cfg = pipeline.get("clips", {})
    return template.format(title=source_title or "unknown", language=tr.language or "same as transcript",
                           reason_language=pipeline.get("select", {}).get("reason_language", "English"),
                           min_s=clips_cfg.get("min_s", 20), max_s=clips_cfg.get("max_s", 60),
                           clips="\n\n".join(blocks))


def schema_for(template: str) -> type:
    """critic_v2+ prompts ask for the direction of each edge first: strict schema with that order."""
    return LlmCritiquesV2 if "start_change" in template else LlmCritiques


def parse_critiques(raw: str, n: int) -> dict[int, LlmCritique]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return {c.id: c for c in LlmCritiques.model_validate_json(text).clips if 1 <= c.id <= n}   # raises
    if any("start_change" in c for c in data.get("clips", []) if isinstance(c, dict)):
        got = [LlmCritique(**c.model_dump()) for c in LlmCritiquesV2.model_validate(data).clips]
    else:
        got = LlmCritiques.model_validate(data).clips
    return {c.id: c for c in got if 1 <= c.id <= n}


def to_critique(c: LlmCritique, clip_start: float, clip_end: float, segs: list[Segment],
                min_s: float, max_s: float) -> Critique:
    """Turn the LLM answer into a Critique. segs = the window shown to the LLM.

    A fix becomes new raw sentence times (no padding). An invalid fix (unknown id, start >= end, length
    outside min_s..max_s, no ids) is dropped: verdict "ok" with a note, the critic's issues stay.
    A fix that keeps the current sentences or times (+-0.3 s) is also "ok".
    """
    parts = {k: int(getattr(c, k)) for k in PARTS}
    issues = [i.strip() for i in c.issues if i and i.strip()]
    if c.verdict != "fix":
        return Critique(verdict=c.verdict, issues=issues, parts=parts)

    def ok(note: str | None = None) -> Critique:
        return Critique(verdict="ok", issues=issues + ([note] if note else []), parts=parts)

    by_id = {s.id: s for s in segs}
    notes = []
    if c.start_change is not None or c.end_change is not None:   # critic_v2: the direction decides
        seg_s, seg_e = c.start_seg, c.end_seg
        if c.start_change in (None, "keep"):
            seg_s = None
        elif seg_s in by_id and (by_id[seg_s].start < clip_start - SAME_TIME_S) != (c.start_change == "earlier"):
            notes.append(f"start {c.start_change} ignored: sentence {seg_s} is not {c.start_change}")
            seg_s = None
        if c.end_change in (None, "keep"):
            seg_e = None
        elif seg_e in by_id and (by_id[seg_e].end < clip_end - SAME_TIME_S) != (c.end_change == "earlier"):
            notes.append(f"end {c.end_change} ignored: sentence {seg_e} is not {c.end_change}")
            seg_e = None
        c = c.model_copy(update={"start_seg": seg_s, "end_seg": seg_e})
        issues = issues + notes
    if c.start_seg is None and c.end_seg is None:
        return ok(None if notes else "invalid fix ignored: no new start or end")
    for sid in (c.start_seg, c.end_seg):
        if sid is not None and sid not in by_id:
            return ok(f"invalid fix ignored: sentence {sid} not shown")
    inside = [s.id for s in segs if s.start < clip_end and s.end > clip_start]
    if inside and c.start_seg in (None, inside[0]) and c.end_seg in (None, inside[-1]):
        return ok()
    start = by_id[c.start_seg].start if c.start_seg is not None else clip_start
    end = by_id[c.end_seg].end if c.end_seg is not None else clip_end
    if end <= start:
        return ok("invalid fix ignored: end before start")
    if not min_s <= end - start <= max_s:
        return ok(f"invalid fix ignored: {end - start:.0f}s outside {min_s:g}-{max_s:g}s")
    if abs(start - clip_start) <= SAME_TIME_S and abs(end - clip_end) <= SAME_TIME_S:
        return ok()
    return Critique(verdict="fix", issues=issues, start=round(start, 3), end=round(end, 3), parts=parts)


def run_round(job, settings, items: list[Item], llm_fn: LlmFn | None = None,
              log=print) -> tuple[dict[str, Critique], list[str]]:
    """One LLM call for all clips of this round. Returns clip_id -> Critique and warnings.

    Never raises: critic off, LLM down or a bad answer -> verdict "skipped" plus a warning.
    """
    p = settings.pipeline
    cfg = p.get("critic", {})
    skipped = {clip.clip_id: Critique(verdict="skipped") for clip, *_ in items}
    if not items:
        return {}, []
    if not cfg.get("enabled", True):
        return skipped, []
    if llm_fn is None:
        try:
            llm = settings.profile["llm"]
            ollama_preflight(settings.ollama_url, llm["model"])
            llm_fn = ollama_fn(settings.ollama_url, llm, p["select"]["timeout_s"],
                               schema=schema_for(prompt_text(prompt_name(p))))
        except LlmUnavailable as e:
            return skipped, [f"critic skipped: {e}"]
    try:
        tr = job.load_model("transcript.json", Transcript)
        try:
            title = job.load_model("source.json", SourceInfo).title or ""
        except (OSError, KeyError, ValidationError):
            title = ""
        prompt = build_prompt(prompt_text(prompt_name(p)), items, tr, title, p)
        log(f"          LLM critic for {len(items)} clip(s)")
        got = parse_critiques(llm_fn(prompt), len(items))
    except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError, OSError, KeyError) as e:
        return skipped, [f"critic skipped (LLM answer unusable): {str(e)[:160]}"]

    n_ctx = int(cfg.get("context_segments", 6))
    min_s, max_s = float(p["clips"]["min_s"]), float(p["clips"]["max_s"])
    out: dict[str, Critique] = {}
    warnings: list[str] = []
    for k, (clip, _failed, start, end) in enumerate(items, 1):
        if k not in got:
            out[clip.clip_id] = Critique(verdict="skipped")
            warnings.append(f"critic gave no answer for {clip.clip_id}")
            continue
        window, _ = clip_window(tr.segments, start, end, n_ctx)
        out[clip.clip_id] = to_critique(got[k], start, end, window, min_s, max_s)
    return out, warnings
