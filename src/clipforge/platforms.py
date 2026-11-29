"""Platform presets (M11): config/platforms.toml.

A preset names the output format, the length and file size the platform accepts and its UI safe zone
(the share of the picture that buttons, captions and the user name cover). Choosing platforms
(--platform tiktok,shorts or the review page) sets the output formats; captions, the hook and the part label
then stay inside the strictest safe zone of all chosen platforms that use the same format.
Without platforms nothing changes (the [captions] safe zone of config/pipeline.toml counts, as before M11).
"""

from __future__ import annotations

import tomllib

from .config import CONFIG_DIR

PLATFORMS_FILE = CONFIG_DIR / "platforms.toml"
SIDES = ("top", "bottom", "left", "right")


def load() -> dict[str, dict]:
    if not PLATFORMS_FILE.exists():
        return {}
    return tomllib.loads(PLATFORMS_FILE.read_text(encoding="utf-8"))


def names(value) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip().lower() for v in (value or []) if str(v).strip()]


def check(chosen: list[str], formats: dict) -> None:
    known = load()
    unknown = [n for n in chosen if n not in known]
    if unknown:
        raise ValueError(f"unknown platform {unknown}, choose from {', '.join(known)}")
    bad = [n for n in chosen if known[n].get("format") not in formats]
    if bad:
        raise ValueError(f"platform {bad} uses a format missing in config/formats.toml")


def formats_for(chosen: list[str]) -> list[str]:
    """Output formats of the chosen platforms, in order, each once."""
    known = load()
    out: list[str] = []
    for n in chosen:
        f = known[n]["format"]
        if f not in out:
            out.append(f)
    return out


def chosen(pipeline: dict) -> list[str]:
    return names(pipeline.get("output", {}).get("platforms"))


def safe_zone(pipeline: dict, fmt: str) -> dict | None:
    """Covered share per side for this format: the largest of all chosen platforms with this format.
    None when no platform with this format is chosen (then the old [captions] limits count)."""
    known = load()
    using = [known[n] for n in chosen(pipeline) if n in known and known[n]["format"] == fmt]
    if not using:
        return None
    zone = {s: max(float(p.get(f"safe_{s}", 0.0)) for p in using) for s in SIDES}
    zone["platforms"] = [p.get("label", "") for p in using]
    return zone


def limits(pipeline: dict, fmt: str) -> tuple[float, float]:
    """(safe_top, safe_bottom) as heights 0-1 for captions and the safe-zone check."""
    cc = pipeline.get("captions", {})
    zone = safe_zone(pipeline, fmt)
    top, bottom = cc.get("safe_top", 0.14), cc.get("safe_bottom", 0.80)
    if zone is None:
        return top, bottom
    return max(top, zone["top"]), min(bottom, 1.0 - zone["bottom"])


def checks_for(pipeline: dict, fmt: str, duration_s: float, size_bytes: int) -> list[str]:
    """Warnings when a finished clip breaks a chosen platform's length or file size."""
    known, out = load(), []
    for n in chosen(pipeline):
        p = known.get(n)
        if not p or p["format"] != fmt:
            continue
        if p.get("max_s") and duration_s > p["max_s"] + 0.5:
            out.append(f"{p.get('label', n)}: {duration_s:.0f} s, erlaubt sind höchstens {p['max_s']} s")
        if p.get("min_s") and duration_s < p["min_s"]:
            out.append(f"{p.get('label', n)}: {duration_s:.0f} s, mindestens {p['min_s']} s nötig")
        if p.get("max_mb") and size_bytes > p["max_mb"] * 1024 * 1024:
            out.append(f"{p.get('label', n)}: Datei {size_bytes / 1048576:.0f} MB, erlaubt sind {p['max_mb']} MB")
    return out
