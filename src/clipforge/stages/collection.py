"""Best-of collection (ported idea from AutoClip): one longer video made of the finished clips.

The LLM picks which clips belong together, their order and a short chapter title per clip (it only chooses clip
numbers, the code takes the files). Before each clip a short chapter card (blurred frame of the clip, number
and chapter title). A brand outro inside the clips is cut off and put once at the very end.
Output: collection/collection.json and collection/best_of_<fmt>.mp4 (export copies it as best_of*.mp4).
Off by default: [collection] enabled, CLI --collection on|off.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import httpx
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ValidationError

from .. import brand, tightcut, tools
from ..models import PlannedClip, Reframe, SourceInfo, Transcript
from ..text import script_of
from .captions import load_style
from .cover import best_frame, font_file, wrap
from .postcopy import clip_text
from .render import video_encoder
from .select import LlmFn, LlmUnavailable, _mmss, make_llm, prompt_text

VERSION = "1"
FILE = "collection/collection.json"


class LlmChapter(BaseModel):
    id: int
    title: str = ""


class LlmCollection(BaseModel):
    title: str
    chapters: list[LlmChapter]


class Chapter(BaseModel):
    clip_id: str
    title: str
    start: float
    end: float


class Collection(BaseModel):
    title: str
    chapters: list[Chapter]
    llm: bool = True           # False: fallback order (best clips in source order)
    videos: dict[str, str] = {}   # format -> collection/best_of_<fmt>.mp4
    duration_s: float = 0.0


def cfg(pipeline: dict) -> dict:
    return pipeline.get("collection", {})


def enabled(pipeline: dict) -> bool:
    return bool(cfg(pipeline).get("enabled", False))


def _json(raw: str) -> str:
    text = raw.strip()
    return text.strip("`").split("\n", 1)[-1] if text.startswith("```") else text


def _short(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def build_prompt(template: str, clips: list[PlannedClip], texts: list[str], c: dict, title: str,
                 language: str | None) -> str:
    rows = [f"[{k}] {_mmss(cl.start)}-{_mmss(cl.end)} score {cl.score} | {cl.title} | {_short(t, 400)}"
            for k, (cl, t) in enumerate(zip(clips, texts), 1)]
    return template.format(title=title or "?", language=language or "the transcript's language",
                           min_clips=c.get("min_clips", 3), max_clips=c.get("max_clips", 8),
                           chapter_chars=c.get("chapter_chars", 32), clips="\n".join(rows))


def parse(raw: str, clips: list[PlannedClip], c: dict) -> Collection:
    """Validated LLM choice: known clip numbers, each once, at least min_clips, cut to max_clips."""
    got = LlmCollection.model_validate_json(_json(raw))
    seen, chapters = set(), []
    for ch in got.chapters:
        if 1 <= ch.id <= len(clips) and ch.id not in seen:
            seen.add(ch.id)
            cl = clips[ch.id - 1]
            chapters.append(Chapter(clip_id=cl.clip_id, title=_short(ch.title or cl.title, c.get("chapter_chars", 32)),
                                    start=cl.start, end=cl.end))
    chapters = chapters[: c.get("max_clips", 8)]
    if len(chapters) < min(c.get("min_clips", 3), len(clips)):
        raise ValueError(f"only {len(chapters)} usable clip(s) chosen")
    return Collection(title=_short(got.title, c.get("title_chars", 60)) or c.get("fallback_title", "Best of"),
                      chapters=chapters)


def fallback(clips: list[PlannedClip], c: dict) -> Collection:
    """Best clips by score, shown in source order (the story stays in order)."""
    best = sorted(clips, key=lambda x: x.score, reverse=True)[: c.get("max_clips", 8)]
    best.sort(key=lambda x: x.start)
    return Collection(title=c.get("fallback_title", "Best of"), llm=False,
                      chapters=[Chapter(clip_id=x.clip_id, title=_short(x.title, c.get("chapter_chars", 32)),
                                        start=x.start, end=x.end) for x in best])


def card(frame, size: tuple[int, int], number: str, title: str, heading: str, style: dict, c: dict,
         language: str | None) -> Image.Image:
    """Chapter card: the blurred, darkened frame, small number line and the chapter title in the middle."""
    w, h = size
    if frame is not None:
        img = cv2.resize(frame, (w, h))
        k = max(3, (w // 18) | 1)
        img = cv2.GaussianBlur(img, (k, k), 0)
        img = (img * c.get("card_dim", 0.45)).astype("uint8")
        im = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    else:
        im = Image.new("RGB", (w, h), (12, 12, 14))
    draw = ImageDraw.Draw(im)
    path = font_file(title or heading, style, language)
    big = max(14, int(w * c.get("card_font_share", 0.085)))
    small = max(10, int(big * 0.5))
    fbig = ImageFont.truetype(str(path), big) if path else ImageFont.load_default(big)
    fsmall = ImageFont.truetype(str(path), small) if path else ImageFont.load_default(small)
    text = title.upper() if style.get("uppercase") and not script_of(title, language) else title
    margin = int(w * 0.08)
    lines = wrap(draw, text.split(), fbig, w - 2 * margin, c.get("card_title_lines", 3))
    hi = style.get("highlight", "#FFE135")
    fg = style.get("primary", "#FFFFFF")
    outline = max(2, big // 14)
    block = small * 1.6 + len(lines) * big * 1.15
    y = (h - block) / 2
    top = f"{heading}  ·  {number}" if heading else number
    draw.text(((w - draw.textlength(top, font=fsmall)) / 2, y), top, font=fsmall, fill=hi,
              stroke_width=max(1, outline // 2), stroke_fill="#000000")
    y += small * 1.6
    for ln in lines:
        s = " ".join(ln)
        draw.text(((w - draw.textlength(s, font=fbig)) / 2, y), s, font=fbig, fill=fg,
                  stroke_width=outline, stroke_fill="#000000")
        y += big * 1.15
    return im


def concat_args(parts: list[tuple[str, str, float]], out_w: int, out_h: int, fps: float, rate: int,
                venc: list[str], bitrate: str, out_name: str) -> list[str]:
    """parts: (kind, file, seconds) with kind "card" (still image, silent) or "video" (cut to seconds)."""
    args, chains, labels = [], [], []
    idx = 0
    for k, (kind, f, secs) in enumerate(parts):
        if kind == "card":
            args += ["-loop", "1", "-framerate", f"{fps}", "-t", f"{secs:.3f}", "-i", f,
                     "-f", "lavfi", "-t", f"{secs:.3f}", "-i", f"anullsrc=r={rate}:cl=stereo"]
            v, a = idx, idx + 1
            idx += 2
        else:
            args += ["-t", f"{secs:.3f}", "-i", f]
            v = a = idx
            idx += 1
        chains.append(f"[{v}:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,"
                      f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{k}]")
        chains.append(f"[{a}:a]aresample={rate},aformat=channel_layouts=stereo[a{k}]")
        labels.append(f"[v{k}][a{k}]")
    graph = ";".join(chains) + ";" + "".join(labels) + f"concat=n={len(parts)}:v=1:a=1[v][a]"
    return [*args, "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *venc,
            "-c:a", "aac", "-b:a", bitrate, "-movflags", "+faststart", out_name]


def choose(job, settings, clips: list[PlannedClip], llm_fn: LlmFn | None = None, log=print) -> dict:
    """LLM step (cached apart from the render): which clips, which order, chapter titles."""
    p = settings.pipeline
    c = cfg(p)
    warnings: list[str] = []
    job.path("collection").mkdir(exist_ok=True)
    col = None
    if len(clips) >= 2:
        if llm_fn is None:
            try:
                llm_fn = make_llm(settings, LlmCollection, c.get("timeout_s", 300))
            except LlmUnavailable as e:
                warnings.append(f"collection without LLM: {e}")
        if llm_fn is not None:
            tr = job.load_model("transcript.json", Transcript)
            src = job.load_model("source.json", SourceInfo)
            prompt = build_prompt(prompt_text(c.get("prompt", "collect_v1")), clips,
                                  [clip_text(tr, cl) for cl in clips], c, src.title or "", tr.language)
            try:
                log(f"          LLM collection from {len(clips)} clip(s)")
                col = parse(llm_fn(prompt), clips, c)
            except (ValidationError, ValueError, json.JSONDecodeError, httpx.HTTPError) as e:
                warnings.append(f"collection: best clips in order (LLM answer unusable): {str(e)[:160]}")
    retry = col is None and len(clips) >= 2
    col = col or fallback(clips, c)
    old = load(job)
    if old and old.title == col.title and old.chapters == col.chapters:   # same choice: the render stays valid
        col.videos, col.duration_s = old.videos, old.duration_s
    job.path(FILE).write_text(col.model_dump_json(indent=1), encoding="utf-8")
    return {"outputs": [FILE], "device": "CPU", "warnings": warnings, "retry": retry}


def render(job, settings, clips: list[PlannedClip], fmt: str, language: str | None) -> dict:
    p = settings.pipeline
    c = cfg(p)
    col = Collection.model_validate_json(job.path(FILE).read_text(encoding="utf-8"))
    by_id = {x.clip_id: x for x in clips}
    chapters = [ch for ch in col.chapters if ch.clip_id in by_id
                and job.path(f"clips/{ch.clip_id}/clip_{fmt}.mp4").exists()]
    if len(chapters) < 2:
        return {"outputs": [], "warnings": ["collection skipped: fewer than 2 rendered clips"]}
    folder = job.path("collection")
    fp = job.load_model(f"clips/{chapters[0].clip_id}/reframe.json", Reframe).formats[fmt]
    first = job.path(f"clips/{chapters[0].clip_id}/clip_{fmt}.mp4")
    try:
        st = next(s for s in tools.ffprobe_json(first)["streams"] if s.get("codec_type") == "video")
        num, den = st.get("r_frame_rate", "30/1").split("/")
        fps = round(float(num) / float(den or 1), 3) or 30.0
    except (StopIteration, ValueError, ZeroDivisionError, tools.ToolError):
        fps = 30.0
    style = load_style(p["output"].get("style", "default"))
    card_s = c.get("card_s", 1.5)
    heading = col.title if c.get("card_heading", True) else ""
    parts: list[tuple[str, str, float]] = []
    total = 0.0
    for k, ch in enumerate(chapters, 1):
        cl = by_id[ch.clip_id]
        clip_dir = job.path(f"clips/{ch.clip_id}")
        video = clip_dir / f"clip_{fmt}.mp4"
        length = cl.end - cl.start - tightcut.removed(tightcut.load(clip_dir))   # without a brand outro
        if card_s > 0:
            img = card(best_frame(video, 6, (0.3, 0.7)), (fp.out_w, fp.out_h), f"{k}/{len(chapters)}", ch.title,
                       heading, style, c, language)
            img.save(folder / f"card_{k:02d}_{fmt}.png")
            parts.append(("card", f"card_{k:02d}_{fmt}.png", card_s))
            total += card_s
        parts.append(("video", f"../clips/{ch.clip_id}/clip_{fmt}.mp4", length))
        total += length
    outro = brand.outro_file(p)
    if outro is not None:
        secs = brand.outro_seconds(p)
        if secs > 0 and any(s.get("codec_type") == "audio" for s in tools.ffprobe_json(outro)["streams"]):
            parts.append(("video", str(outro), secs))
            total += secs
    order = [settings.profile["render"]["encoder"]] + [e for e in settings.devices["render"]["encoders"]
                                                       if e != settings.profile["render"]["encoder"]]
    available = tools.available_encoders()
    out_name = f"best_of_{fmt}.mp4"
    warnings, used = [], None
    for enc in order:
        if enc not in available:
            continue
        try:
            tools.ffmpeg(concat_args(parts, fp.out_w, fp.out_h, fps, p["render"]["audio_rate"],
                                     video_encoder(enc, settings.profile["render"], p["render"]),
                                     p["render"]["audio_bitrate"], out_name), cwd=folder)
            used = enc
            break
        except tools.ToolError as e:
            warnings.append(f"{enc} failed: {str(e)[:200]}")
    if used is None:
        return {"outputs": [], "warnings": ["collection render failed: " + " | ".join(warnings)], "retry": True}
    col.videos[fmt] = f"collection/{out_name}"
    col.duration_s = round(total, 2)
    job.path(FILE).write_text(col.model_dump_json(indent=1), encoding="utf-8")
    return {"outputs": [f"collection/{out_name}"], "device": used, "warnings": warnings}


def render_key(job) -> dict:
    """What the render depends on from the LLM step (not the video paths the render writes back)."""
    col = load(job)
    return {"title": col.title, "chapters": [ch.model_dump() for ch in col.chapters]} if col else {}


def load(job) -> Collection | None:
    try:
        return Collection.model_validate_json(job.path(FILE).read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        return None
