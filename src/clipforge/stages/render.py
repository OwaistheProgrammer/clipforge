"""Render: cut, crop to 9:16, burn in captions, normalize loudness.

FFmpeg runs with cwd = clip folder so the subtitles filter only sees short
relative paths (no Windows drive colons to escape).
"""

from __future__ import annotations

from pathlib import Path

from .. import brand, tightcut
from .. import sources, tools
from ..models import BurnedSubs, FormatPlan, PlannedClip, ProbeInfo, Reframe
from .reframe import crop_x_expr, crop_xy, fitted_box

VERSION = "6"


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


def layout_filter(fp: FormatPlan, x: int | str, y: int, layout_cfg: dict) -> str:
    """Filter from the (already cleaned) source to the output picture, without captions.
    x may be an expression over t (moving crop)."""
    W, H = fp.out_w, fp.out_h
    if fp.panels:   # split / facecam: panels stacked from top to bottom
        n = len(fp.panels)
        ins = "".join(f"[pin{i}]" for i in range(n))
        outs = "".join(f"[pout{i}]" for i in range(n))
        parts = [f"[pin{i}]crop={p.w}:{p.h}:{p.x}:{p.y},scale={W}:{p.out_h}:flags=lanczos,setsar=1[pout{i}]"
                 for i, p in enumerate(fp.panels)]
        return f"split={n}{ins};" + ";".join(parts) + f";{outs}vstack=inputs={n},setsar=1"
    crop = f"crop={fp.crop_w}:{fp.crop_h}:{x}:{y}" if isinstance(x, int) else f"crop={fp.crop_w}:{fp.crop_h}:'{x}':{y}"
    if fp.layout in ("face_center", "center"):
        return f"{crop},scale={W}:{H}:flags=lanczos,setsar=1"
    bx, by, bw, bh = fitted_box(fp.crop_w, fp.crop_h, W, H)
    if fp.layout == "black":
        return f"{crop},scale={bw}:{bh}:flags=lanczos,pad={W}:{H}:{bx}:{by}:black,setsar=1"
    # blur: background = same picture, filling the frame, blurred at quarter size (fast), darkened a bit
    qw, qh = max(2, W // 4 // 2 * 2), max(2, H // 4 // 2 * 2)
    r = max(1, min(int(layout_cfg.get("blur_sigma", 30) / 3), min(qw, qh) // 2 - 1))
    rc = max(1, min(r, min(qw, qh) // 4 - 1))
    bright = layout_cfg.get("blur_brightness", -0.08)
    return (f"{crop},split[bgsrc][fgsrc];"
            f"[bgsrc]scale={qw}:{qh}:force_original_aspect_ratio=increase,crop={qw}:{qh},"
            f"boxblur=luma_radius={r}:luma_power=2:chroma_radius={rc}:chroma_power=2,"
            f"scale={W}:{H},eq=brightness={bright}[bg];"
            f"[fgsrc]scale={bw}:{bh}:flags=lanczos[fg];"
            f"[bg][fg]overlay={bx}:{by},setsar=1")


def zoom_filter(fp: FormatPlan, ramp_s: float = 0.35) -> str:
    """Punch-in zoom over time (after the layout, before the captions so they stay sharp and still).
    Scales the picture up by the factor inside each zoom window (soft ramps) and crops back to the output."""
    if not fp.zoom or fp.zoom_factor <= 1.0:
        return ""
    W, H, k = fp.out_w, fp.out_h, fp.zoom_factor - 1.0
    ramps = "+".join(f"clip((t-{a:.3f})/{ramp_s},0,1)*clip(({b:.3f}-t)/{ramp_s},0,1)" for a, b in fp.zoom)
    z = f"(1+{k:.4f}*({ramps}))"
    return (f",scale=w='trunc({W}*{z}/2)*2':h='trunc({H}*{z}/2)*2':eval=frame:flags=bicubic,"
            f"crop={W}:{H}:'(iw-{W})/2':'(ih-{H})*{fp.zoom_anchor_y:.3f}'")


def picture_filter(fp: FormatPlan, src_w: int, src_h: int, layout_cfg: dict) -> str:
    """Layout (and zoom) filter of a plan. Split per shot: the stacked picture over the alt plan (crop/blur),
    shown only inside fp.split_ranges."""
    def one(f: FormatPlan) -> str:
        x, y = crop_xy(f, src_w, src_h)
        if len(f.keyframes) > 1:
            x = crop_x_expr(f, src_w, src_h)
        return layout_filter(f, x, y, layout_cfg) + zoom_filter(f)

    if not (fp.alt and fp.split_ranges):
        return one(fp)
    on = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in fp.split_ranges)
    return (f"split=2[mix_s][mix_a];[mix_s]{one(fp)}[mix_sv];[mix_a]{one(fp.alt)}[mix_av];"
            f"[mix_av][mix_sv]overlay=0:0:enable='{on}',setsar=1")


def video_encoder(encoder: str, profile_render: dict, render_cfg: dict) -> list[str]:
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", str(profile_render.get("global_quality", 23)), "-look_ahead", "0"]
    return ["-c:v", "libx264", "-preset", render_cfg["libx264_preset"], "-crf", str(render_cfg["libx264_crf"]),
            "-pix_fmt", "yuv420p"]


def add_outro(folder: Path, out_name: str, fp, p: dict, encoder: str, profile_render: dict, fps: float) -> None:
    """Put the brand outro after the finished clip (re-encode into a temp file, then replace)."""
    outro = brand.outro_file(p)
    if outro is None:
        return
    info = tools.ffprobe_json(outro)
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    tmp = f"outro_tmp_{out_name}"
    tools.ffmpeg(["-y", *brand.outro_args(out_name, outro, tmp, fp.out_w, fp.out_h, fps, p["render"]["audio_rate"],
                                          video_encoder(encoder, profile_render, p["render"]),
                                          p["render"]["audio_bitrate"], has_audio, dur)], cwd=folder)
    (folder / tmp).replace(folder / out_name)


def build_args(src: Path, clip: PlannedClip, vf_core: str, ass_name: str, out_name: str,
               encoder: str, profile_render: dict, render_cfg: dict, fonts_rel: str | None,
               pre: str = "", add_captions: bool = True, offset: float = 0.0,
               cuts: list[tuple[float, float]] | None = None, logo: str = "", depth: str = "") -> list[str]:
    """offset: source time of the file start (mode b section). Clip times are source time, the seek is
    file time; after the input seek FFmpeg starts at t=0, so ASS and crop expressions stay clip-relative."""
    sub = (f",subtitles={ass_name}" + (f":fontsdir={fonts_rel}" if fonts_rel else "")) if add_captions else ""
    vf = f"{pre}{vf_core}{depth}{sub}{logo}{tightcut.video_filter(cuts or [])}"   # cut after the captions: they keep their times
    venc = video_encoder(encoder, profile_render, render_cfg)
    return [
        # with cuts the input must stop at the clip end (as an output limit FFmpeg would read on past it)
        *(["-ss", f"{max(0.0, clip.start - offset):.3f}", "-t", f"{clip.end - clip.start:.3f}", "-i", str(src)] if cuts
          else ["-ss", f"{max(0.0, clip.start - offset):.3f}", "-i", str(src), "-t", f"{clip.end - clip.start:.3f}"]),
        "-vf", vf,
        "-af", ",".join(f for f in (tightcut.audio_filter(cuts or []), f"loudnorm={render_cfg['loudnorm']}",
                                    render_cfg.get("limiter")) if f), "-ar", str(render_cfg["audio_rate"]),
        *venc,
        "-c:a", "aac", "-b:a", render_cfg["audio_bitrate"],
        "-movflags", "+faststart",
        out_name,
    ]


def run(job, clip: PlannedClip, settings, fonts_dir: Path | None, fmt: str, plate: bool = False,
        pipeline: dict | None = None) -> dict:
    """plate: the editor's clean video (M13): same picture, no captions, half size, fast settings
    (plate_<fmt>.mp4); the editor draws the captions on top with libass in the browser.
    pipeline: settings of this clip (editor settings applied), default settings.pipeline."""
    p = pipeline or settings.pipeline
    video, offset = sources.source_for(job, clip.start, clip.end)
    probe = job.load_model("probe.json", ProbeInfo)
    fp = job.load_model(f"clips/{clip.clip_id}/reframe.json", Reframe).formats[fmt]
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    band = band_px(bs, probe.width, probe.height) if bs.detected else None
    pre = hide_filter(fp.burned_subs_action, band, p["burned_subs"]["blur"])
    folder = job.path(f"clips/{clip.clip_id}")
    fonts_rel = "../../fonts" if fonts_dir else None
    order = [settings.profile["render"]["encoder"]] + [e for e in settings.devices["render"]["encoders"]
                                                       if e != settings.profile["render"]["encoder"]]
    available = tools.available_encoders()
    warnings, used = [], None
    out_name = f"plate_{fmt}.mp4" if plate else f"clip_{fmt}.mp4"
    core = picture_filter(fp, probe.width, probe.height, p["layout"])
    logo = "" if plate else brand.logo_filter(brand.job_logo(job, p), fp.out_w, p)
    from .matte import render_filter
    depth = "" if plate else render_filter(p, folder, fmt, fp.out_w, fp.out_h, fonts_rel)
    if plate:
        core += f",scale={fp.out_w // 4 * 2}:{fp.out_h // 4 * 2}"
    for enc in order:
        if enc not in available:
            continue
        try:
            tools.ffmpeg(build_args(video, clip, core, f"captions_{fmt}.ass", out_name, enc,
                                    settings.profile["render"], p["render"], fonts_rel,
                                    pre, fp.add_captions and not plate, offset,
                                    None if plate else tightcut.load(folder), logo, depth), cwd=folder)
            if not plate:
                add_outro(folder, out_name, fp, p, enc, settings.profile["render"], probe.fps or 30.0)
            used = enc
            break
        except tools.ToolError as e:
            warnings.append(f"{enc} failed: {str(e)[:200]}")
    if used is None:
        raise RuntimeError(f"render failed for {clip.clip_id}: " + " | ".join(warnings))
    return {"outputs": [f"clips/{clip.clip_id}/{out_name}"], "device": used, "warnings": warnings}
