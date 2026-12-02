"""Run options (CLI flags or the review UI) on top of config/: one place, stored per job.

A job remembers the options of its last run in options.json, so a rerender from the review UI
uses the same style, formats and layout as the run that made the clips. It also remembers the LLM and the
cloud transcription it was made with (M14b): switching the provider later does not redo old jobs.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import STYLES_DIR, Settings, load_settings

OPTIONS = "options.json"
CHOICES = {"layout": ("auto", "crop", "blur", "black", "split", "facecam"), "variant": ("short", "medium", "long"),
           "mode": ("auto", "a", "b"), "burned_subs": ("keep", "crop", "cover", "delogo", "ignore"),
           "profile": ("fast", "balanced", "quality"), "hook_style": ("box", "card", "impact"),
           "depth": ("off", "blur", "title", "both"),
           "content": ("auto", "talk", "gameplay")}
KEYS = ("profile", "clips", "min_score", "captions", "style", "hook", "series", "variant", "formats", "layout",
        "zoom", "burned_subs", "mode", "language", "platforms", "llm", "transcribe_cloud", "tight_cut",
        "caption_lang", "brand", "brand_logo", "brand_outro", "subs", "collection",
        "hook_style", "progress_bar", "depth", "parts", "parts_from", "parts_to", "content")
ENGINES = ("llm", "transcribe_cloud")       # dicts: which LLM / cloud Whisper made the job


def clean(opts: dict | None) -> dict:
    """Only known keys with a value; formats as a list."""
    out = {k: v for k, v in (opts or {}).items() if k in KEYS and v is not None and v != ""}
    for k in ENGINES:
        if k in out and not isinstance(out[k], dict):
            del out[k]
        elif k in out:
            from .llm import RUN_FIELDS
            out[k] = {a: b for a, b in out[k].items() if a in RUN_FIELDS and isinstance(b, str | int | float)}
    if "platforms" in out:
        from .platforms import names

        out["platforms"] = names(out["platforms"])
        if not out["platforms"]:
            del out["platforms"]
    if isinstance(out.get("formats"), str):
        out["formats"] = [f.strip() for f in out["formats"].split(",") if f.strip()]
    for k in ("captions", "hook", "series", "tight_cut", "brand", "brand_logo", "brand_outro", "collection", "progress_bar"):      # "on"/"off" from the CLI, true/false from JSON
        if isinstance(out.get(k), str):
            out[k] = out[k] == "on"
    return out


def check(o: dict) -> None:
    """Same choices as the CLI (argparse) checks, for options from the review page."""
    for k, allowed in CHOICES.items():
        if k in o and o[k] not in allowed:
            raise ValueError(f"unknown {k} '{o[k]}', choose from {', '.join(allowed)}")
    if "style" in o and o["style"] not in {x.stem for x in STYLES_DIR.glob("*.json")}:
        raise ValueError(f"unknown style '{o['style']}'")
    if "subs" in o and not Path(str(o["subs"])).expanduser().is_file():
        raise ValueError(f"subtitle file not found: {o['subs']}")
    for k in ("clips", "min_score"):
        if k in o and not isinstance(o[k], int | float):
            raise ValueError(f"{k} must be a number")
    for k in ("parts", "parts_from", "parts_to"):
        if k in o:
            o[k] = seconds(o[k])
    if o.get("parts") and not 5 <= o["parts"] <= 3600:
        raise ValueError("parts: length per part between 5 and 3600 seconds")
    if o.get("parts_to") and o["parts_to"] <= o.get("parts_from", 0):
        raise ValueError("parts: the end must lie after the start")


def seconds(v) -> float:
    """60, "60", "1:30", "1:02:03" -> seconds."""
    if isinstance(v, int | float):
        return float(v)
    try:
        n = 0.0
        for x in str(v).strip().split(":"):
            n = n * 60 + float(x)
        return n
    except ValueError:
        raise ValueError(f"not a time: {v!r} (seconds or m:ss)") from None


def apply(settings: Settings, opts: dict) -> Settings:
    p = settings.pipeline
    o = clean(opts)
    check(o)
    if o.get("clips"):
        p["clips"]["render_max"] = int(o["clips"])
    if "min_score" in o:
        p["clips"]["render_min_score"] = int(o["min_score"])
    if "captions" in o:
        p["output"]["captions"] = bool(o["captions"])
    if "style" in o:
        p["output"]["style"] = o["style"]
    if "hook" in o:
        p["output"]["hook"] = bool(o["hook"])
    if "series" in o:
        p["series"]["enabled"] = bool(o["series"])
    if "content" in o:         # M21: auto | talk | gameplay
        p.setdefault("gameplay", {})["content"] = o["content"]
    if o.get("parts"):         # M19: whole video / range in parts instead of picked moments
        pc = p.setdefault("parts", {})
        pc.update(length_s=float(o["parts"]), start_s=float(o.get("parts_from") or 0), end_s=float(o.get("parts_to") or 0))
        p["series"]["cliffhanger"] = pc.get("cliffhanger", "template")
    if "caption_lang" in o:
        p.setdefault("captions", {})["translate_to"] = "" if o["caption_lang"] in ("off", "none") else str(o["caption_lang"])
    if "subs" in o:
        p["transcribe"]["subs_file"] = str(Path(str(o["subs"])).expanduser().resolve())
    if "brand" in o:
        p.setdefault("brand", {})["enabled"] = bool(o["brand"])
    if "brand_logo" in o:
        p.setdefault("brand", {})["logo_on"] = bool(o["brand_logo"])
    if "brand_outro" in o:
        p.setdefault("brand", {})["outro_on"] = bool(o["brand_outro"])
    if "collection" in o:
        p.setdefault("collection", {})["enabled"] = bool(o["collection"])
    if "depth" in o:
        p.setdefault("depth", {})["mode"] = o["depth"]
    if "hook_style" in o:
        p.setdefault("captions", {})["hook_style"] = o["hook_style"]
    if "progress_bar" in o:
        p.setdefault("captions", {})["progress_bar"] = bool(o["progress_bar"])
    if "tight_cut" in o:
        p.setdefault("tightcut", {})["enabled"] = bool(o["tight_cut"])
    if "variant" in o:
        p["variants"]["render"] = o["variant"]
    if "formats" in o:
        unknown = [f for f in o["formats"] if f not in p["format_sizes"]]
        if unknown or not o["formats"]:
            raise ValueError(f"unknown format {unknown}, choose from {list(p['format_sizes'])}")
        p["output"]["formats"] = list(o["formats"])
    if "platforms" in o:     # the platforms' formats (first: the quality checks use the first format), then
                             # the formats chosen with --format; the default formats of the config are replaced
        from . import platforms

        platforms.check(o["platforms"], p["format_sizes"])
        p["output"]["platforms"] = list(o["platforms"])
        fmts = platforms.formats_for(o["platforms"])
        base = list(o["formats"]) if "formats" in o else []
        p["output"]["formats"] = fmts + [f for f in base if f not in fmts]
    if "layout" in o:
        p["output"]["layout"] = o["layout"]
    if o.get("zoom"):      # like the CLI before: 0 means "not set"
        p["layout"]["blur_zoom"] = float(o["zoom"])
    if "burned_subs" in o:
        p["burned_subs"]["action"] = o["burned_subs"]
    if "mode" in o:
        p.setdefault("mode_b", {})["mode"] = o["mode"]
    if "language" in o:
        from .stages.transcribe import check_language

        p["transcribe"]["language"] = check_language(o["language"])
    if o.get("llm"):
        settings.profile["llm"] = dict(o["llm"])
    if "transcribe_cloud" in o:
        if o["transcribe_cloud"]:
            settings.profile["transcribe_cloud"] = dict(o["transcribe_cloud"])
        else:
            settings.profile.pop("transcribe_cloud", None)
    return settings


def engines(settings: Settings) -> dict:
    """The LLM and cloud transcription of this run (stored with the job)."""
    return {"llm": dict(settings.profile["llm"]), "transcribe_cloud": dict(settings.profile.get("transcribe_cloud") or {})}


def settings_for(opts: dict | None, data_dir=None) -> Settings:
    o = clean(opts)
    return apply(load_settings(o.get("profile"), data_dir), o)


def save(job, opts: dict | None, profile_name: str, used: dict | None = None) -> None:
    o = clean(opts)
    o["profile"] = profile_name
    o.update(used or {})
    job.path(OPTIONS).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")


def load(job) -> dict | None:
    """Options of the job's last run, None for jobs from before M10."""
    p = job.path(OPTIONS)
    if not p.exists():
        return None
    try:
        o = clean(json.loads(p.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return None
    if "platforms" in o:     # a preset removed from config/platforms.toml since: leave it out
        from .platforms import load as presets

        known = presets()
        o["platforms"] = [n for n in o["platforms"] if n in known]
        if not o["platforms"]:
            del o["platforms"]
    return o
