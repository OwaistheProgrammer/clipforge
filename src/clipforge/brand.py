"""Brand kit (ported idea from AutoClip): your logo on every clip and a short outro video at the end.

Both are optional and off by default: [brand] enabled in config/pipeline.toml, CLI --brand on|off, or the
review page. Files: [brand] logo (PNG with transparency) and outro (short video), paths relative to the project
folder or absolute. The logo is copied into the job folder so FFmpeg can use a short relative path.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .config import ROOT

POSITIONS = {   # overlay x, y expressions (W/H = video, w/h = logo, m = margin in px)
    "top_left": ("{m}", "{m}"),
    "top_right": ("W-w-{m}", "{m}"),
    "bottom_left": ("{m}", "H-h-{m}"),
    "bottom_right": ("W-w-{m}", "H-h-{m}"),
}


def cfg(pipeline: dict) -> dict:
    return pipeline.get("brand", {})


def _file(value: str | None) -> Path | None:
    if not value:
        return None
    p = Path(value)
    p = p if p.is_absolute() else ROOT / p
    return p if p.is_file() else None


def logo_file(pipeline: dict) -> Path | None:
    c = cfg(pipeline)
    return _file(c.get("logo")) if c.get("enabled", False) and c.get("logo_on", True) else None


def outro_file(pipeline: dict) -> Path | None:
    c = cfg(pipeline)
    return _file(c.get("outro")) if c.get("enabled", False) and c.get("outro_on", True) else None


def missing(pipeline: dict) -> list[str]:
    """Warnings for brand files that are switched on but not found."""
    c = cfg(pipeline)
    if not c.get("enabled", False):
        return []
    out = []
    for key, on in (("logo", "logo_on"), ("outro", "outro_on")):
        if c.get(on, True) and c.get(key) and _file(c.get(key)) is None:
            out.append(f"brand {key} not found: {c.get(key)}")
    return out


def job_logo(job, pipeline: dict) -> str | None:
    """Copy the logo into <job>/brand/ and return its path relative to a clip folder (FFmpeg cwd)."""
    src = logo_file(pipeline)
    if src is None:
        return None
    dst = job.path("brand")
    dst.mkdir(exist_ok=True)
    target = dst / f"logo{src.suffix.lower()}"
    if not target.exists() or target.stat().st_mtime < src.stat().st_mtime or target.stat().st_size != src.stat().st_size:
        shutil.copy2(src, target)
    return f"../../brand/{target.name}"


def logo_filter(rel: str | None, out_w: int, pipeline: dict) -> str:
    """Appended to the -vf chain after the captions: [v] -> overlay with the logo."""
    if not rel:
        return ""
    c = cfg(pipeline)
    w = max(16, int(out_w * c.get("logo_width", 0.16)) // 2 * 2)
    m = int(out_w * c.get("logo_margin", 0.04))
    x, y = POSITIONS.get(c.get("logo_pos", "top_right"), POSITIONS["top_right"])
    alpha = c.get("logo_opacity", 0.9)
    return (f"[brand_v];movie={rel},scale={w}:-1,format=rgba,colorchannelmixer=aa={alpha}[brand_l];"
            f"[brand_v][brand_l]overlay={x.format(m=m)}:{y.format(m=m)}:format=auto")


def key(pipeline: dict) -> dict:
    """Cache key part of the render: settings and the identity of the files in use."""
    from .jobs import file_key
    c = cfg(pipeline)
    if not c.get("enabled", False):
        return {}
    lg, ou = logo_file(pipeline), outro_file(pipeline)
    return {"cfg": c, "logo": file_key(lg) if lg else None, "outro": file_key(ou) if ou else None}


def outro_seconds(pipeline: dict) -> float:
    from . import tools
    ou = outro_file(pipeline)
    if ou is None:
        return 0.0
    try:
        return float(tools.ffprobe_json(ou)["format"]["duration"])
    except (KeyError, ValueError, tools.ToolError):
        return 0.0


def outro_args(clip_file: str, outro: Path, out_name: str, out_w: int, out_h: int, fps: float,
               audio_rate: int, venc: list[str], audio_bitrate: str, outro_has_audio: bool = True,
               outro_s: float = 0.0) -> list[str]:
    """FFmpeg arguments that put the outro after the finished clip (outro fitted onto black, same fps/audio).
    An outro without sound gets silence."""
    silent = [] if outro_has_audio else ["-f", "lavfi", "-t", f"{outro_s:.3f}", "-i",
                                         f"anullsrc=r={audio_rate}:cl=stereo"]
    oa = "1:a" if outro_has_audio else "2:a"
    return [
        "-i", clip_file, "-i", str(outro), *silent,
        "-filter_complex",
        f"[1:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={fps},format=yuv420p[ov];[0:v]fps={fps},format=yuv420p,setsar=1[cv];"
        f"[{oa}]aresample={audio_rate},aformat=channel_layouts=stereo[oa];"
        f"[0:a]aresample={audio_rate},aformat=channel_layouts=stereo[ca];"
        f"[cv][ca][ov][oa]concat=n=2:v=1:a=1[v][a]",
        "-map", "[v]", "-map", "[a]", *venc, "-c:a", "aac", "-b:a", audio_bitrate, "-movflags", "+faststart", out_name,
    ]
