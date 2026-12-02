"""Cliffhanger (M12): a teaser line at the end of every story part except the last.

One short LLM call for all parts of all stories in the plan (prompt prompts/cliffhanger_v<n>.md). It sees how
a part ends and how the next part begins and writes one line that makes viewers want the next part. Results go
to cliffhangers.json, keyed by story and part (a person may still trim the times). Without the LLM (down, bad
answer, [series] cliffhanger = "template") the card shows only the next-part label ("Teil 2 folgt").
The captions stage draws the card (style "cliffhanger", else the hook style) for the last seconds of the part.
"""

from __future__ import annotations

import json

import httpx
from pydantic import ValidationError

from ..models import Cliffhanger, Cliffhangers, LlmCliffs, Plan, PlannedClip, SourceInfo, Transcript
from ..text import join_words
from .select import LlmFn, LlmUnavailable, make_llm, prompt_text

VERSION = "1"
FILE = "cliffhangers.json"
END_S = 20.0        # the prompt shows the last seconds of a part ...
NEXT_S = 30.0       # ... and the first seconds of the next one
MODES = ("llm", "template", "off")


def cfg(pipeline: dict) -> dict:
    s = pipeline.get("series", {})
    return {"mode": s.get("cliffhanger", "llm"), "prompt": s.get("cliffhanger_prompt", "cliffhanger_v1"),
            "duration_s": float(s.get("cliffhanger_s", 2.5)), "max_chars": int(s.get("cliffhanger_chars", 50)),
            "labels": s.get("next_labels", {})}


def parts_needing(plan: Plan) -> list[tuple[PlannedClip, PlannedClip]]:
    """(part, next part) for every part of a story that has a next part."""
    by_story: dict[str, dict[int, PlannedClip]] = {}
    for c in plan.clips:
        if c.series_id and c.part:
            by_story.setdefault(c.series_id, {})[c.part] = c
    out = []
    for parts in by_story.values():
        for k, c in sorted(parts.items()):
            if k + 1 in parts:
                out.append((c, parts[k + 1]))
    return out


def text_between(tr: Transcript, start: float, end: float) -> str:
    return join_words([w.w for s in tr.segments for w in s.words if w.end > start and w.start < end])


def chars_for(language: str | None, max_chars: int) -> int:
    """Chinese and Japanese characters are twice as wide on the screen."""
    from .captions import NO_SPACES
    return max_chars // 2 if (language or "").lower() in NO_SPACES else max_chars


def build_prompt(template: str, pairs, tr: Transcript, title: str, max_chars: int) -> str:
    lines = []
    for k, (c, nxt) in enumerate(pairs, 1):
        end_text = text_between(tr, max(c.start, c.end - END_S), c.end)
        next_text = text_between(tr, nxt.start, min(nxt.end, nxt.start + NEXT_S))
        lines.append(f"[{k}] Story: {c.title}\n  Part {c.part} ends: ... {end_text}\n"
                     f"  Part {nxt.part} begins: {next_text} ...")
    return template.format(title=title or "unknown", language=tr.language or "same as transcript",
                           max_chars=chars_for(tr.language, max_chars), parts="\n\n".join(lines))


def clean(text: str, max_chars: int) -> str:
    t = " ".join(str(text).replace('"', "").replace("«", "").replace("»", "").split())
    if len(t) > max_chars:      # cut at a word, keep it short on the screen
        t = t[:max_chars].rsplit(" ", 1)[0].rstrip(",;:-") + "…"
    return t


def parse(raw: str, n: int, max_chars: int) -> dict[int, str]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    got = LlmCliffs.model_validate_json(text)
    return {i.id: t for i in got.items if 1 <= i.id <= n and (t := clean(i.text, max_chars))}


def run(job, settings, llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    c = cfg(p)
    pairs = parts_needing(job.load_model("plan.json", Plan))
    # lines of an earlier run stay when the LLM is down or leaves a part out (no new wording on every run)
    old = {(i.series_id, i.part): i for i in job.load_model(FILE, Cliffhangers).items} if job.path(FILE).exists() else {}
    items: list[Cliffhanger] = []
    warnings: list[str] = []
    failed = False
    if pairs and c["mode"] == "llm":
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmCliffs, p["select"]["timeout_s"])
            except LlmUnavailable as e:
                warnings.append(f"no cliffhanger texts: {e}")
                failed = True
        if llm_fn is not None:
            tr = job.load_model("transcript.json", Transcript)
            source = job.load_model("source.json", SourceInfo)
            prompt = build_prompt(prompt_text(c["prompt"]), pairs, tr, source.title or "", c["max_chars"])
            limit = chars_for(tr.language, c["max_chars"])
            try:
                log(f"          LLM cliffhanger texts for {len(pairs)} part(s)")
                got = parse(llm_fn(prompt), len(pairs), limit)
                items = [Cliffhanger(series_id=a.series_id, part=a.part, text=got[k])
                         for k, (a, _) in enumerate(pairs, 1) if k in got]
                missing = len(pairs) - len(items)
                if missing:
                    warnings.append(f"no cliffhanger text for {missing} part(s), they show the next-part label only")
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"no cliffhanger texts (LLM answer unusable): {str(e)[:160]}")
                failed = True
        have = {(i.series_id, i.part) for i in items}
        items += [old[(a.series_id, a.part)] for a, _ in pairs
                  if (a.series_id, a.part) not in have and (a.series_id, a.part) in old]
    job.save_model(FILE, Cliffhangers(items=items))
    # LLM down or no usable answer: try again next run (a partial answer counts as done)
    return {"outputs": [FILE], "device": "CPU", "warnings": warnings, "retry": failed}


def next_label(pipeline: dict, language: str | None, clip: PlannedClip) -> str:
    labels = cfg(pipeline)["labels"]
    tmpl = labels.get((language or "").lower(), labels.get("default", "Part {next} coming up"))
    return tmpl.format(next=clip.part + 1, parts=clip.parts)


def next_rejected(job, clip: PlannedClip, rev=None) -> bool:
    """The person rejected the next part in the review page: this part gets no "Part 3 coming up"."""
    from .. import review

    rev = rev if rev is not None else review.load(job)
    if not rev.clips:
        return False
    plan = job.load_model("plan.json", Plan)
    return any(c.series_id == clip.series_id and c.part == clip.part + 1 and c.status == "rejected"
               for c in review.apply(plan.clips, rev))


def card(job, pipeline: dict, clip: PlannedClip, language: str | None, rev=None) -> tuple[str, str] | None:
    """(teaser line or "", next-part label) for the end of this part, None when there is no card.
    output.cliff_text (editor, M13 ClipEdit): the person's own line, "" = no card."""
    if not clip.series_id or not clip.part or not clip.parts or clip.part >= clip.parts:
        return None
    if next_rejected(job, clip, rev):
        return None
    nxt = pipeline["output"].get("cliff_next")          # editor: own second line, "" = none
    nxt = next_label(pipeline, language, clip) if nxt is None else nxt.strip()
    own = pipeline["output"].get("cliff_text")
    if own is not None:
        return (own, nxt) if own.strip() else None
    if cfg(pipeline)["mode"] == "off":
        return None
    text = auto_text(job, clip)
    return (text, nxt) if text.strip() or nxt else None


def auto_text(job, clip: PlannedClip) -> str:
    """The LLM's line for this part ("" when there is none)."""
    if not job.path(FILE).exists():
        return ""
    for i in job.load_model(FILE, Cliffhangers).items:
        if i.series_id == clip.series_id and i.part == clip.part:
            return i.text
    return ""
