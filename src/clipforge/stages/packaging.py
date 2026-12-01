"""Packaging (ported idea from AutoClip): headline lines for the hook and highlight words for the captions,
plus optional translated captions.

- run(): one LLM call for all clips -> packaging.json {clip id: headline, highlights}. The headline replaces the
  clip title in the hook (when [packaging] headline_hook), highlights get the keyword colour first.
- translate(): transcript segments inside the clips -> translations.json {language: {segment id: text}}; only
  missing segments are sent, in batches. Captions then show the translation with times shared by length.
LLM answers are validated; anything unusable falls back to the old behaviour (title hook, keyword rules).
"""

from __future__ import annotations

import json
import re

import httpx
from pydantic import BaseModel, ValidationError

from ..models import PlannedClip, SourceInfo, Transcript, Word
from ..text import join_words
from .select import LlmFn, LlmUnavailable, _mmss, make_llm, prompt_text

VERSION = "1"
FILE = "packaging.json"
TRANSLATIONS = "translations.json"
MAX_CHARS_PER_CLIP = 1500


class LlmPack(BaseModel):
    id: int
    headline: list[str] = []
    highlights: list[str] = []


class LlmPacks(BaseModel):
    items: list[LlmPack]


class Pack(BaseModel):
    headline: list[str] = []
    highlights: list[str] = []


class Packs(BaseModel):
    items: dict[str, Pack] = {}


class LlmLine(BaseModel):
    id: int
    text: str


class LlmLines(BaseModel):
    lines: list[LlmLine]


def cfg(pipeline: dict) -> dict:
    return pipeline.get("packaging", {})


def translate_to(pipeline: dict) -> str:
    return (pipeline.get("captions", {}).get("translate_to") or "").strip()


def _clip_text(tr: Transcript, clip: PlannedClip) -> str:
    return join_words([s.text for s in tr.segments if s.start < clip.end and s.end > clip.start])


def _json(raw: str) -> str:
    text = raw.strip()
    return text.strip("`").split("\n", 1)[-1] if text.startswith("```") else text


def clean(item: LlmPack, text: str, c: dict) -> Pack:
    lc = c.get("line_chars", 28)
    lines = [ln.strip().strip('"«»') for ln in item.headline if ln.strip()][:2]
    lines = [ln if len(ln) <= lc else ln[:lc].rsplit(" ", 1)[0] for ln in lines]
    words = set(re.findall(r"\w+", text.lower(), flags=re.UNICODE))
    hl = []
    for h in item.highlights:
        w = re.sub(r"[^\w]", "", h.strip(), flags=re.UNICODE)
        if w and w.lower() in words and w.lower() not in {x.lower() for x in hl}:   # must really be said
            hl.append(w)
    return Pack(headline=[ln for ln in lines if ln], highlights=hl[:c.get("max_highlights", 6)])


def run(job, settings, clips: list[PlannedClip], llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    c = cfg(p)
    tr = job.load_model("transcript.json", Transcript)
    texts = [_clip_text(tr, cl) for cl in clips]
    warnings: list[str] = []
    items: dict[str, Pack] = {}
    if clips:
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmPacks, c.get("timeout_s", 300))
            except LlmUnavailable as e:
                warnings.append(f"no headlines: {e}")
        if llm_fn is not None:
            src = job.load_model("source.json", SourceInfo)
            body = "\n\n".join(f"[{k}] ({_mmss(cl.start)}, {cl.end - cl.start:.0f}s) title: {cl.title}\n"
                               f"{t[:MAX_CHARS_PER_CLIP]}" for k, (cl, t) in enumerate(zip(clips, texts), 1))
            prompt = prompt_text(c.get("prompt", "package_v1")).format(
                title=src.title or "unknown", language=tr.language or "same as transcript",
                line_chars=c.get("line_chars", 28), max_highlights=c.get("max_highlights", 6), clips=body)
            try:
                log(f"          LLM headlines for {len(clips)} clip(s)")
                got = LlmPacks.model_validate_json(_json(llm_fn(prompt)))
                for it in got.items:
                    if 1 <= it.id <= len(clips):
                        items[clips[it.id - 1].clip_id] = clean(it, texts[it.id - 1], c)
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"no headlines (LLM answer unusable): {str(e)[:160]}")
    job.save_model(FILE, Packs(items=items))
    return {"outputs": [FILE], "device": "CPU", "warnings": warnings, "retry": bool(clips) and len(items) < len(clips)}


def load(job) -> Packs:
    try:
        return job.load_model(FILE, Packs) if job.path(FILE).exists() else Packs()
    except (ValidationError, ValueError):
        return Packs()


def pack_for(job, clip: PlannedClip) -> Pack | None:
    return load(job).items.get(clip.clip_id)


def headline_text(pipeline: dict, job, clip: PlannedClip) -> str | None:
    """The hook text from the packaging headline, None to keep the clip title."""
    if not cfg(pipeline).get("enabled", True) or not cfg(pipeline).get("headline_hook", True):
        return None
    pk = pack_for(job, clip)
    return " ".join(pk.headline) if pk and pk.headline else None


# --- translation ---------------------------------------------------------------

def load_translations(job) -> dict[str, dict[str, str]]:
    try:
        return json.loads(job.path(TRANSLATIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def translate(job, settings, clips: list[PlannedClip], llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    target = translate_to(p)
    tr = job.load_model("transcript.json", Transcript)
    if not target or (tr.language or "").lower() == target.lower():
        return {"outputs": [], "device": "CPU"}
    done = load_translations(job)
    have = done.setdefault(target, {})
    segs = {s.id: s for cl in clips for s in tr.segments if s.start < cl.end and s.end > cl.start}
    todo = [s for sid, s in sorted(segs.items()) if str(sid) not in have and s.text.strip()]
    warnings: list[str] = []
    if todo:
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmLines, cfg(p).get("timeout_s", 300))
            except LlmUnavailable as e:
                return {"outputs": [], "device": "CPU", "warnings": [f"no translation: {e}"], "retry": True}
        batch_chars = cfg(p).get("translate_batch_chars", 4000)
        batches, cur = [], []
        for s in todo:
            if cur and sum(len(x.text) for x in cur) + len(s.text) > batch_chars:
                batches.append(cur)
                cur = []
            cur.append(s)
        batches.append(cur)
        for b in batches:
            lines = "\n".join(f"[{s.id}] {s.text}" for s in b)
            prompt = prompt_text(cfg(p).get("translate_prompt", "translate_v1")).format(target=target, lines=lines)
            try:
                log(f"          LLM translation of {len(b)} caption line(s) to {target}")
                got = LlmLines.model_validate_json(_json(llm_fn(prompt)))
                ids = {s.id for s in b}
                for ln in got.lines:
                    if ln.id in ids and ln.text.strip():
                        have[str(ln.id)] = ln.text.strip()
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"translation incomplete (LLM answer unusable): {str(e)[:160]}")
        job.path(TRANSLATIONS).write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    missing = [s for s in todo if str(s.id) not in have]
    return {"outputs": [TRANSLATIONS], "device": "CPU", "warnings": warnings, "retry": bool(missing)}


def translated_words(tr: Transcript, texts: dict[str, str], start: float, end: float) -> list[Word] | None:
    """Clip-relative words of the translation: each segment's words share its time by length.
    None when a segment inside the clip has no translation (then the original captions are used)."""
    out: list[Word] = []
    for s in tr.segments:
        if s.end <= start or s.start >= end or not s.text.strip():
            continue
        t = texts.get(str(s.id))
        if t is None:
            return None
        a = max(s.words[0].start if s.words else s.start, start)
        b = min(s.words[-1].end if s.words else s.end, end)
        parts = t.split()
        if not parts or b <= a:
            continue
        total = sum(len(x) + 1 for x in parts)
        pos = a
        for x in parts:
            d = (b - a) * (len(x) + 1) / total
            out.append(Word(w=x, start=round(pos - start, 3), end=round(pos + d - start, 3)))
            pos += d
    return out
