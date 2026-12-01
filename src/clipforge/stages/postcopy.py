"""Post copy (posting kit, ported idea from AutoClip): title, caption and hashtags per clip and platform.

One LLM call for all clips and platforms. The LLM only proposes: lengths and tag counts are cut in code.
Without an LLM (or with an unusable answer) every clip still gets a fallback text from its title and transcript.
"""

from __future__ import annotations

import json
import re
from collections import Counter

import httpx
from pydantic import ValidationError

from .. import platforms
from ..models import ClipPosts, LlmPosts, PlannedClip, PostCopies, PostCopy, SourceInfo, Transcript
from ..text import join_words
from .select import LlmFn, LlmUnavailable, _mmss, make_llm, prompt_text

VERSION = "1"
FILE = "postcopy.json"
MAX_CHARS_PER_CLIP = 1500


def cfg(pipeline: dict) -> dict:
    return pipeline.get("package", {})


def targets(pipeline: dict) -> list[str]:
    """Platforms that get a post: the chosen ones, else the configured default list."""
    known = platforms.load()
    chosen = [n for n in platforms.chosen(pipeline) if n in known]
    return chosen or [n for n in cfg(pipeline).get("default_platforms", []) if n in known]


def rules_for(pipeline: dict, name: str) -> dict:
    posts = cfg(pipeline).get("post", {})
    return {**posts.get("default", {}), **posts.get(name, {})}


def cut(text: str, limit: int) -> str:
    """Shorten at a word edge so the text fits the limit (with an ellipsis when cut)."""
    text = " ".join(text.split())
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,.;:-") + "…"


def clean_tag(tag: str, max_chars: int) -> str:
    t = re.sub(r"[^\w]", "", tag.strip().lstrip("#"), flags=re.UNICODE)
    return t[:max_chars]


def transcript_tags(text: str, min_len: int, max_chars: int) -> list[str]:
    """Most used long words of the clip, as tag candidates (fallback and filler)."""
    words = [clean_tag(w, max_chars) for w in re.findall(r"\w+", text, flags=re.UNICODE)]
    words = [w for w in words if len(w) >= min_len and not w.isdigit()]
    count = Counter(w.lower() for w in words)
    first = {}
    for w in words:
        first.setdefault(w.lower(), w)
    return [first[k] for k, _ in count.most_common()]


def fix_tags(tags: list[str], extra: list[str], lo: int, hi: int, max_chars: int) -> list[str]:
    """The LLM's tags (cleaned, at most hi), filled up to lo with transcript words."""
    out, seen = [], set()
    for t in tags:
        c = clean_tag(t, max_chars)
        if c and c.lower() not in seen and len(out) < hi:
            seen.add(c.lower())
            out.append(c)
    for t in extra:
        if len(out) >= lo:
            break
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out     # fewer than lo only when the clip has too few long words


def finish(post: PostCopy, rules: dict, extra_tags: list[str], max_chars: int) -> PostCopy:
    lo, hi = rules.get("tags", [3, 5])
    desc = re.sub(r"(^|\s)#\w+", " ", post.description)       # hashtags belong in tags
    return post.model_copy(update={"title": cut(post.title, rules.get("title_max", 100)),
                                   "description": cut(desc, rules.get("desc_max", 300)),
                                   "tags": fix_tags(post.tags, extra_tags, lo, hi, max_chars)})


def clip_text(tr: Transcript, clip: PlannedClip) -> str:
    return join_words([s.text for s in tr.segments if s.start < clip.end and s.end > clip.start])


def fallback(clip: PlannedClip, text: str) -> PostCopy:
    first = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0] if text.strip() else ""
    return PostCopy(title=clip.title, description=first, tags=[], source="fallback")


def build_prompt(template: str, pipeline: dict, names: list[str], clips: list[PlannedClip], texts: list[str],
                 title: str, language: str | None) -> str:
    rules = []
    for n in names:
        r = rules_for(pipeline, n)
        lo, hi = r.get("tags", [3, 5])
        rules.append(f"- {n}: title max {r.get('title_max', 100)} chars, description max {r.get('desc_max', 300)} "
                     f"chars, {lo}-{hi} hashtags, tone: {r.get('tone', '')}")
    lines = []
    for k, (c, text) in enumerate(zip(clips, texts), 1):
        if len(text) > MAX_CHARS_PER_CLIP:
            text = text[:MAX_CHARS_PER_CLIP] + " ..."
        lines.append(f"[{k}] ({_mmss(c.start)}, {c.end - c.start:.0f}s) clip title: {c.title}\n{text}")
    return template.format(title=title or "unknown", rules="\n".join(rules),
                           language=language or "same as transcript", clips="\n\n".join(lines))


def parse(raw: str, n: int, names: list[str]) -> dict[tuple[int, str], PostCopy]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    got = LlmPosts.model_validate_json(text)
    return {(p.id, p.platform): PostCopy(title=p.title, description=p.description, tags=p.tags)
            for p in got.posts if 1 <= p.id <= n and p.platform in names}


def run(job, settings, clips: list[PlannedClip], llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    c = cfg(p)
    names = targets(p)
    max_chars = c.get("tag_max_chars", 20)
    min_len = c.get("tag_min_len", 5)
    tr = job.load_model("transcript.json", Transcript)
    texts = [clip_text(tr, cl) for cl in clips]
    warnings: list[str] = []
    got: dict[tuple[int, str], PostCopy] = {}
    if clips and names:
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmPosts, c.get("timeout_s", 300))
            except LlmUnavailable as e:
                warnings.append(f"post texts from titles only: {e}")
        if llm_fn is not None:
            source = job.load_model("source.json", SourceInfo)
            prompt = build_prompt(prompt_text(c.get("prompt", "postcopy_v1")), p, names, clips, texts,
                                  source.title or "", tr.language)
            try:
                log(f"          LLM post texts for {len(clips)} clip(s) x {len(names)} platform(s)")
                got = parse(llm_fn(prompt), len(clips), names)
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"post texts from titles only (LLM answer unusable): {str(e)[:160]}")
    items = {}
    missing = 0
    for k, (cl, text) in enumerate(zip(clips, texts), 1):
        extra = transcript_tags(f"{cl.title} {text}", min_len, max_chars)
        posts = {}
        for n in names:
            post = got.get((k, n))
            if post is None:
                missing += 1
                post = fallback(cl, text)
            posts[n] = finish(post, rules_for(p, n), extra, max_chars)
        items[cl.clip_id] = ClipPosts(start=cl.start, end=cl.end, title=cl.title, posts=posts)
    job.save_model(FILE, PostCopies(items=items))
    # LLM down or answer incomplete: the fallback texts are usable, but try the LLM again next run
    return {"outputs": [FILE], "device": "CPU", "warnings": warnings, "retry": missing > 0}


def load(job) -> PostCopies:
    if not job.path(FILE).exists():
        return PostCopies()
    try:
        return job.load_model(FILE, PostCopies)
    except (ValidationError, ValueError):
        return PostCopies()


def posts_for(job, clip: PlannedClip) -> dict[str, PostCopy]:
    """Posts of this clip, only when they were written for the same times and title."""
    it = load(job).items.get(clip.clip_id)
    if it and abs(it.start - clip.start) < 1e-3 and abs(it.end - clip.end) < 1e-3 and it.title == clip.title:
        return it.posts
    return {}


def as_text(post: PostCopy) -> str:
    tags = " ".join(f"#{t}" for t in post.tags)
    return "\n\n".join(x for x in (post.title, post.description, tags) if x) + "\n"
