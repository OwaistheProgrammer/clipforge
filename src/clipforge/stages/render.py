"""Render: cut, crop to 9:16, burn in captions, normalize loudness.

FFmpeg runs with cwd = clip folder so the subtitles filter only sees short
relative paths (no Windows drive colons to escape).
"""

from __future__ import annotations

from pathlib import Path

from .. import tools
from ..models import PlannedClip, ProbeInfo, Reframe, SourceInfo
from .reframe import crop_xy

VERSION = "1"


def build_args(src: Path, clip: PlannedClip, crop: tuple[int, int, int, int], out_w: int, out_h: int,
               encoder: str, profile_render: dict, render_cfg: dict, fonts_rel: str | None) -> list[str]:
    cw, ch, x, y = crop
    sub = "subtitles=captions.ass" + (f":fontsdir={fonts_rel}" if fonts_rel else "")
    vf = f"crop={cw}:{ch}:{x}:{y},scale={out_w}:{out_h}:flags=lanczos,setsar=1,{sub}"
    if encoder == "h264_qsv":
        venc = ["-c:v", "h264_qsv", "-global_quality", str(profile_render.get("global_quality", 23)),
                "-look_ahead", "0"]
    else:
        venc = ["-c:v", "libx264", "-preset", render_cfg["libx264_preset"], "-crf", str(render_cfg["libx264_crf"]),
                "-pix_fmt", "yuv420p"]
    return [
        "-ss", f"{clip.start:.3f}", "-i", str(src), "-t", f"{clip.end - clip.start:.3f}",
        "-vf", vf,
        "-af", f"loudnorm={render_cfg['loudnorm']}", "-ar", str(render_cfg["audio_rate"]),
        *venc,
        "-c:a", "aac", "-b:a", render_cfg["audio_bitrate"],
        "-movflags", "+faststart",
        "clip.mp4",
    ]


def run(job, clip: PlannedClip, settings, fonts_dir: Path | None) -> dict:
    src = job.load_model("source.json", SourceInfo)
    probe = job.load_model("probe.json", ProbeInfo)
    fp = job.load_model(f"clips/{clip.clip_id}/reframe.json", Reframe).formats["9x16"]
    x, y = crop_xy(fp, probe.width, probe.height)
    folder = job.path(f"clips/{clip.clip_id}")
    fonts_rel = "../../fonts" if fonts_dir else None
    order = [settings.profile["render"]["encoder"]] + [e for e in settings.devices["render"]["encoders"]
                                                       if e != settings.profile["render"]["encoder"]]
    available = tools.available_encoders()
    warnings, used = [], None
    for enc in order:
        if enc not in available:
            continue
        try:
            tools.ffmpeg(build_args(Path(src.path), clip, (fp.crop_w, fp.crop_h, x, y), fp.out_w, fp.out_h, enc,
                                    settings.profile["render"], settings.pipeline["render"], fonts_rel), cwd=folder)
            used = enc
            break
        except tools.ToolError as e:
            warnings.append(f"{enc} failed: {str(e)[:200]}")
    if used is None:
        raise RuntimeError(f"render failed for {clip.clip_id}: " + " | ".join(warnings))
    return {"outputs": [f"clips/{clip.clip_id}/clip.mp4"], "device": used, "warnings": warnings}
