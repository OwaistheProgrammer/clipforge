"""Post copy (posting kit, ported idea from AutoClip): title, caption and hashtags per clip and platform.

The LLM writes ONE post per clip (hook, searchable title, caption, one short sentence, ranked hashtags), a few
clips per call ([package] batch_clips). Each platform takes its parts from it ([package.post.<name>] title_from,
desc_from) and the code cuts lengths and tag counts. Until 2026-12-03 (VERSION 1) one call had to write every
clip for every platform: the local model ran out of time or wrote only some, and most posts were fallbacks.
Without an LLM (or with an unusable answer) every clip still gets a fallback text from its titles and transcript.
"""

from __future__ import annotations

import json
import re
from collections import Counter

import httpx
from pydantic import ValidationError

from .. import platforms
from ..models import ClipPosts, LlmPost, LlmPosts, PlannedClip, PostCopies, PostCopy, SourceInfo, Transcript
from ..text import join_words
from .select import LlmFn, LlmUnavailable, _mmss, make_llm, prompt_text

VERSION = "2"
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


def transcript_tags(text: str, min_len: int, max_chars: int, stop: set[str] | None = None,
                    titles: str = "", min_count: int = 1) -> list[str]:
    """Tag candidates (fallback and filler): title words also said in the clip, then words said often, then the
    other title words (min_count: how often "often" is). stop: filler words that are never a tag."""
    stop = stop or set()

    def words(s: str) -> list[str]:
        out = [clean_tag(w, max_chars) for w in re.findall(r"\w+", s, flags=re.UNICODE)]
        return [w for w in out if len(w) >= min_len and not w.isdigit() and w.lower() not in stop]

    said = words(text)
    count = Counter(w.lower() for w in said)
    first = {}
    for w in said:
        first.setdefault(w.lower(), w)
    named = list(dict.fromkeys(words(titles)))
    order = [w for w in named if w.lower() in count]                       # title words that are said
    order += [first[k] for k, n in count.most_common() if n >= min_count]  # often said
    order += named                                                          # the other title words
    found, seen = [], set()
    for w in order:
        if w.lower() not in seen:
            seen.add(w.lower())
            found.append(w)
    return found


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


def for_platform(base: LlmPost, rules: dict) -> PostCopy:
    """The post of one platform from the clip's one post: title_from = hook | title, desc_from = caption |
    short | hook_caption (the hook as first line, then the caption)."""
    title = base.hook if rules.get("title_from", "title") == "hook" else base.title
    title = title or base.title or base.hook
    how = rules.get("desc_from", "caption")
    if how == "short":
        desc = base.short or base.caption
    elif how == "hook_caption" and base.hook and rules.get("title_from") != "hook":
        desc = f"{base.hook} {base.caption}".strip()
    else:
        desc = base.caption or base.short
    return PostCopy(title=title if rules.get("title_max", 100) > 0 else "", description=desc, tags=base.tags)


def finish(post: PostCopy, rules: dict, extra_tags: list[str], max_chars: int) -> PostCopy:
    lo, hi = rules.get("tags", [3, 5])
    desc = re.sub(r"(^|\s)#\w+", " ", post.description)       # hashtags belong in tags
    dash = re.compile(r"\s*[\u2014\u2013]\s*")                    # long dashes read as machine text
    desc = dash.sub(", ", desc)
    return post.model_copy(update={"title": cut(dash.sub(", ", post.title), rules.get("title_max", 100)),
                                   "description": cut(desc, rules.get("desc_max", 300)),
                                   "tags": fix_tags(post.tags, extra_tags, lo, hi, max_chars)})


def clip_text(tr: Transcript, clip: PlannedClip) -> str:
    return join_words([s.text for s in tr.segments if s.start < clip.end and s.end > clip.start])


def fallback(clip: PlannedClip, text: str) -> PostCopy:
    first = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0] if text.strip() else ""
    return PostCopy(title=clip.title, description=first, tags=[], source="fallback")


def build_prompt(template: str, clips: list[PlannedClip], texts: list[str], title: str,
                 language: str | None) -> str:
    lines = []
    for k, (c, text) in enumerate(zip(clips, texts), 1):
        if len(text) > MAX_CHARS_PER_CLIP:
            text = text[:MAX_CHARS_PER_CLIP] + " ..."
        lines.append(f"[{k}] ({_mmss(c.start)}, {c.end - c.start:.0f}s) clip title: {c.title}\n{text}")
    return template.format(title=title or "unknown", language=language or "same as transcript",
                           clips="\n\n".join(lines))


def parse(raw: str, n: int) -> dict[int, LlmPost]:
    """The usable posts of one LLM answer by clip number (1..n); a post without any text does not count."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    got = LlmPosts.model_validate_json(text)
    return {p.id: p for p in got.posts if 1 <= p.id <= n and (p.hook or p.title or p.caption)}


def run(job, settings, clips: list[PlannedClip], llm_fn: LlmFn | None = None, log=print) -> dict:
    p = settings.pipeline
    c = cfg(p)
    names = targets(p)
    max_chars = c.get("tag_max_chars", 20)
    min_len = c.get("tag_min_len", 5)
    stop = {w.lower() for w in c.get("tag_stopwords", [])}
    tr = job.load_model("transcript.json", Transcript)
    texts = [clip_text(tr, cl) for cl in clips]
    source = job.load_model("source.json", SourceInfo)
    warnings: list[str] = []
    got: dict[int, LlmPost] = {}                       # clip number (1..) -> its post
    if clips and names:
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmPosts, c.get("timeout_s", 300))
            except LlmUnavailable as e:
                warnings.append(f"post texts from titles only: {e}")
        if llm_fn is not None:
            template = prompt_text(c.get("prompt", "postcopy_v2"))
            size = max(1, int(c.get("batch_clips", 3)))
            for a in range(0, len(clips), size):        # a few clips per call: the answer stays short
                part = clips[a:a + size]
                prompt = build_prompt(template, part, texts[a:a + size], source.title or "", tr.language)
                try:
                    log(f"          LLM post texts for clip(s) {a + 1}-{a + len(part)} of {len(clips)}")
                    got.update({a + k: post for k, post in parse(llm_fn(prompt), len(part)).items()})
                except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                    warnings.append(f"post texts of clip(s) {a + 1}-{a + len(part)} from titles only "
                                    f"(LLM answer unusable): {str(e)[:160]}")
    items = {}
    missing = 0
    for k, (cl, text) in enumerate(zip(clips, texts), 1):
        extra = transcript_tags(text, min_len, max_chars, stop, f"{cl.title} {source.title or ''}",
                                c.get("tag_min_count", 2))
        base = got.get(k)
        posts = {}
        for n in names:
            rules = rules_for(p, n)
            if base is None:
                missing += 1
                post = fallback(cl, text)
            else:
                post = for_platform(base, rules)
            posts[n] = finish(post, rules, extra, max_chars)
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
