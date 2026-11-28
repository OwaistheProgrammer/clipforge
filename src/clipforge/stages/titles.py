"""Titles: moments that signals added (heatmap, laughter) get a title and reason from the LLM.

One short LLM call for all added moments. Results go to titles.json; apply() copies them into
moments.json and plan.json (cheap, idempotent, runs every time after boundaries).
"""

from __future__ import annotations

import json

import httpx
from pydantic import ValidationError

from ..models import Candidates, LlmTitles, MomentTitle, MomentTitles, Plan, SourceInfo, Transcript
from ..text import join_words
from .select import LlmFn, LlmUnavailable, _mmss, ollama_fn, ollama_preflight, prompt_text

VERSION = "1"
MAX_CHARS_PER_MOMENT = 1500


def prompt_name(pipeline: dict) -> str:
    return pipeline.get("titles", {}).get("prompt", "title_v1")


def added_moments(cands: Candidates) -> list:
    return [c for c in cands.candidates if c.llm_score is None]


def build_prompt(template: str, moments: list, tr: Transcript, title: str, reason_language: str) -> str:
    lines = []
    for k, c in enumerate(moments, 1):
        text = join_words([s.text for s in tr.segments if s.start < c.end and s.end > c.start])
        if len(text) > MAX_CHARS_PER_MOMENT:
            text = text[:MAX_CHARS_PER_MOMENT] + " ..."
        lines.append(f"[{k}] ({_mmss(c.start)}, {c.end - c.start:.0f}s) {text}")
    return template.format(title=title or "unknown", language=tr.language or "same as transcript",
                           reason_language=reason_language, moments="\n\n".join(lines))


def parse_titles(raw: str, n: int) -> dict[int, tuple[str, str]]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    got = LlmTitles.model_validate_json(text)
    return {t.id: (t.title.strip(), t.reason.strip()) for t in got.titles if 1 <= t.id <= n}


def run(job, settings, llm_fn: LlmFn | None = None, log=print) -> dict:
    p, llm = settings.pipeline, settings.profile["llm"]
    cands = job.load_model("moments.json", Candidates)
    moments = added_moments(cands)
    items: list[MomentTitle] = []
    warnings: list[str] = []
    if moments:
        if llm_fn is None:
            try:
                ollama_preflight(settings.ollama_url, llm["model"])
                llm_fn = ollama_fn(settings.ollama_url, llm, p["select"]["timeout_s"], schema=LlmTitles)
            except LlmUnavailable as e:
                warnings.append(f"no titles for added moments: {e}")
        if llm_fn is not None:
            tr = job.load_model("transcript.json", Transcript)
            source = job.load_model("source.json", SourceInfo)
            prompt = build_prompt(prompt_text(prompt_name(p)), moments, tr,
                                  source.title or "", p["select"]["reason_language"])
            try:
                log(f"          LLM titles for {len(moments)} added moment(s)")
                got = parse_titles(llm_fn(prompt), len(moments))
                for k, c in enumerate(moments, 1):
                    if k in got:
                        t, r = got[k]
                        items.append(MomentTitle(start=c.start, end=c.end, title=t, reason=r))
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"no titles for added moments (LLM answer unusable): {str(e)[:160]}")
    job.save_model("titles.json", MomentTitles(items=items))
    # LLM down or bad answer: keep going without titles, but try again next run
    return {"outputs": ["titles.json"], "device": "CPU", "warnings": warnings, "retry": bool(moments and not items)}


def apply(job) -> int:
    """Copy titles.json into moments.json and plan.json. Returns how many moments got a title."""
    if not job.path("titles.json").exists():
        return 0
    titles = job.load_model("titles.json", MomentTitles).items
    key = {(round(t.start, 2), round(t.end, 2)): t for t in titles}
    cands = job.load_model("moments.json", Candidates)
    n = 0
    new = []
    for c in cands.candidates:
        t = key.get((round(c.start, 2), round(c.end, 2))) if c.llm_score is None else None
        if t:
            reason = f"{t.reason} ({c.signal_reason})" if c.signal_reason else t.reason
            c = c.model_copy(update={"title": t.title, "reason": reason})
            n += 1
        new.append(c)
    job.save_model("moments.json", cands.model_copy(update={"candidates": new}))
    by_id = {c.id: c for c in new}
    plan = job.load_model("plan.json", Plan)
    clips = [pc.model_copy(update={"title": by_id[pc.candidate_id].title, "reason": by_id[pc.candidate_id].reason})
             if pc.candidate_id in by_id else pc for pc in plan.clips]
    job.save_model("plan.json", plan.model_copy(update={"clips": clips}))
    return n
