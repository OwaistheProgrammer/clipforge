"""Render: cut, crop to 9:16, burn in captions, normalize loudness.

FFmpeg runs with cwd = clip folder so the subtitles filter only sees short
relative paths (no Windows drive colons to escape).
"""

from __future__ import annotations

from pathlib import Path

from .. import tools
from ..models import BurnedSubs, PlannedClip, ProbeInfo, Reframe, SourceInfo
from .reframe import crop_xy

VERSION = "2"


def band_px(bs: BurnedSubs, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Subtitle band as (x, y, w, h) in source pixels, kept 1 px away from the frame edge."""
    x = max(1, int(bs.x0 * src_w))
    y = max(1, int(bs.y0 * src_h))
    x2 = min(src_w - 2, int(round(bs.x1 * src_w)))
    y2 = min(src_h - 2, int(round(bs.y1 * src_h)))
    return x, y, max(4, x2 - x) // 2 * 2, max(4, y2 - y) // 2 * 2


def hide_filter(action: str, band: tuple[int, int, int, int] | None, blur: int) -> str:
    """Filter (in source pixels) that hides burned-in subtitles, or '' when nothing to hide."""
    if band is None or action not in ("cover", "delogo"):
        return ""
    bx, by, bw, bh = band
    if action == "delogo":
        return f"delogo=x={bx}:y={by}:w={bw}:h={bh},"
    r = max(1, min(blur, min(bw, bh) // 2 - 1))
    rc = max(1, min(blur, min(bw, bh) // 4 - 1))  # chroma planes are half size in yuv420p
    return (f"split[a][b];[b]crop={bw}:{bh}:{bx}:{by},"
            f"boxblur=luma_radius={r}:luma_power=3:chroma_radius={rc}:chroma_power=3[bl];"
            f"[a][bl]overlay={bx}:{by},")


def build_args(src: Path, clip: PlannedClip, crop: tuple[int, int, int, int], out_w: int, out_h: int,
               encoder: str, profile_render: dict, render_cfg: dict, fonts_rel: str | None,
               pre: str = "", add_captions: bool = True) -> list[str]:
    cw, ch, x, y = crop
    sub = (",subtitles=captions.ass" + (f":fontsdir={fonts_rel}" if fonts_rel else "")) if add_captions else ""
    vf = f"{pre}crop={cw}:{ch}:{x}:{y},scale={out_w}:{out_h}:flags=lanczos,setsar=1{sub}"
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
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    x, y = crop_xy(fp, probe.width, probe.height)
    band = band_px(bs, probe.width, probe.height) if bs.detected else None
    pre = hide_filter(fp.burned_subs_action, band, settings.pipeline["burned_subs"]["blur"])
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
                                    settings.profile["render"], settings.pipeline["render"], fonts_rel,
                                    pre, fp.add_captions), cwd=folder)
            used = enc
            break
        except tools.ToolError as e:
            warnings.append(f"{enc} failed: {str(e)[:200]}")
    if used is None:
        raise RuntimeError(f"render failed for {clip.clip_id}: " + " | ".join(warnings))
    return {"outputs": [f"clips/{clip.clip_id}/clip.mp4"], "device": used, "warnings": warnings}
