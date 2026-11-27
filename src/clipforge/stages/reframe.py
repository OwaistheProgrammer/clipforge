"""Reframe: decide per output format which part of the source is shown and how.

Layouts:
  crop  - the region fills the output, centred on the dominant face (face_center) or the middle (center)
  blur  - the whole picture (optionally zoomed) fits inside, a blurred copy fills the rest
  black - like blur, but with black bars
  auto  - crop when there is one clear face (or the aspect ratios are close), else blur

Burned-in subtitles: keep (add none), crop (region stays above/below their band),
cover/delogo (hide them and put ours on the same spot), ignore (add ours anyway).
"""

from __future__ import annotations

import math
import statistics

from ..models import BurnedSubs, FormatPlan, Keyframe, ProbeInfo, Reframe, Tracks

VERSION = "3"
ACTIONS = ("keep", "crop", "cover", "delogo", "ignore")
LAYOUTS = ("auto", "crop", "blur", "black")
MIN_CROP_SHARE = 0.55  # "crop" needs at least this share of the source height, else "cover"


def crop_size(src_w: int, src_h: int, out_w: int, out_h: int, max_h: int | None = None) -> tuple[int, int]:
    """Largest crop with the output aspect ratio that fits the source (even numbers)."""
    target = out_w / out_h
    avail_h = min(src_h, max_h or src_h)
    if src_w / avail_h > target:        # source wider: full (available) height
        ch = avail_h
        cw = int(round(avail_h * target))
    else:                               # source narrower/taller: full width
        cw = src_w
        ch = int(round(src_w / target))
    return min(cw, src_w) // 2 * 2, min(ch, avail_h) // 2 * 2


def _track_weights(tracks: Tracks) -> dict[int, float]:
    w: dict[int, float] = {}
    for s in tracks.samples:
        for f in s.faces:
            w[f.track_id] = w.get(f.track_id, 0.0) + f.w * f.h
    return w


def _face_center(tracks: Tracks) -> tuple[float, float] | None:
    if tracks.dominant_track_id is None:
        return None
    faces = [f for s in tracks.samples for f in s.faces if f.track_id == tracks.dominant_track_id]
    if not faces:
        return None
    return (statistics.median(f.x + f.w / 2 for f in faces), statistics.median(f.y + f.h / 2 for f in faces))


def choose_layout(requested: str, tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int, cfg: dict) -> str:
    if requested != "auto":
        return requested
    if abs(math.log((src_w / src_h) / (out_w / out_h))) <= cfg["auto_same_aspect"]:
        return "crop"  # almost the same shape: cropping loses little
    dom = tracks.dominant_track_id
    if dom is None or not tracks.samples:
        return "blur"
    seen = sum(1 for s in tracks.samples if any(f.track_id == dom for f in s.faces)) / len(tracks.samples)
    weights = sorted(_track_weights(tracks).values(), reverse=True)
    second = weights[1] / weights[0] if len(weights) > 1 and weights[0] > 0 else 0.0
    return "crop" if seen >= cfg["auto_face_share"] and second < cfg["auto_second_face"] else "blur"


def fitted_box(region_w: int, region_h: int, out_w: int, out_h: int) -> tuple[int, int, int, int]:
    """Where the region lands inside the output when fitted (x, y, w, h), even numbers."""
    scale = min(out_w / region_w, out_h / region_h)
    w = int(region_w * scale) // 2 * 2
    h = int(region_h * scale) // 2 * 2
    return (out_w - w) // 4 * 2, (out_h - h) // 4 * 2, w, h  # even offsets for yuv420


def plan(tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int,
         bs: BurnedSubs | None = None, action: str = "keep", layout: str = "crop",
         layout_cfg: dict | None = None, caption_y: float = 0.68) -> FormatPlan:
    if action not in ACTIONS:
        raise ValueError(f"unknown burned_subs action '{action}', choose one of {ACTIONS}")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout '{layout}', choose one of {LAYOUTS}")
    cfg = {"blur_zoom": 1.0, "auto_face_share": 0.5, "auto_second_face": 0.5, "auto_same_aspect": 0.2,
           "caption_in_video": 0.8, **(layout_cfg or {})}
    mode = choose_layout(layout, tracks, src_w, src_h, out_w, out_h, cfg)
    detected = bool(bs and bs.detected)
    act = action if detected else "none"

    # vertical room: for "crop" the shown region must stay above (or below) the subtitle band
    lo, hi = 0.0, 1.0
    if act == "crop":
        band_mid = (bs.y0 + bs.y1) / 2
        lo, hi = (0.0, bs.y0) if band_mid >= 0.5 else (bs.y1, 1.0)
        if (hi - lo) < MIN_CROP_SHARE:
            act, lo, hi = "cover", 0.0, 1.0   # not enough room left: hide them instead

    fc = _face_center(tracks)
    if mode == "crop":
        cw, ch = crop_size(src_w, src_h, out_w, out_h, max_h=int((hi - lo) * src_h))
        name = "face_center" if fc else "center"
    else:
        # whole (available) picture, optionally zoomed in from the sides
        ch = int((hi - lo) * src_h) // 2 * 2
        cw = min(src_w, int(round(src_w / max(cfg["blur_zoom"], 1.0)))) // 2 * 2
        name = mode
    if fc and mode == "crop":
        cx, cy = fc[0], fc[1] + (ch / src_h) * 0.1   # keep eyes in the upper part
    else:
        cx, cy = (fc[0] if fc else 0.5), (lo + hi) / 2
    half_w, half_h = cw / src_w / 2, ch / src_h / 2
    cx = min(max(cx, half_w), 1 - half_w)
    cy = min(max(cy, lo + half_h), hi - half_h)

    # where the picture sits in the output (whole output for crop)
    bx, by, bw, bh = (0, 0, out_w, out_h) if mode == "crop" else fitted_box(cw, ch, out_w, out_h)
    if act in ("cover", "delogo"):
        # our captions sit where theirs were
        rel = ((bs.y0 + bs.y1) / 2 - (cy - half_h)) / (ch / src_h)
        cap = (by + rel * bh) / out_h
    elif mode == "crop":
        cap = caption_y
    else:
        cap = (by + cfg["caption_in_video"] * bh) / out_h
    return FormatPlan(layout=name, out_w=out_w, out_h=out_h, crop_w=cw, crop_h=ch,
                      keyframes=[Keyframe(t=0.0, cx=round(cx, 4), cy=round(cy, 4))],
                      burned_subs_action=act, caption_center_y=round(min(max(cap, 0.05), 0.95), 4),
                      add_captions=act != "keep")


def crop_xy(fp: FormatPlan, src_w: int, src_h: int) -> tuple[int, int]:
    k = fp.keyframes[0]
    x = int(round(k.cx * src_w - fp.crop_w / 2))
    y = int(round(k.cy * src_h - fp.crop_h / 2))
    return max(0, min(x, src_w - fp.crop_w)), max(0, min(y, src_h - fp.crop_h))


def run(job, clip, pipeline: dict, caption_y: float) -> dict:
    probe = job.load_model("probe.json", ProbeInfo)
    tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    o = pipeline["output"]
    formats = {}
    for name in o["formats"]:
        size = pipeline["format_sizes"].get(name)
        if size is None:
            raise ValueError(f"unknown format '{name}', see config/formats.toml")
        formats[name] = plan(tracks, probe.width, probe.height, size["width"], size["height"], bs,
                             pipeline["burned_subs"]["action"], o["layout"], pipeline["layout"], caption_y)
    out = f"clips/{clip.clip_id}/reframe.json"
    job.save_model(out, Reframe(formats=formats))
    return {"outputs": [out]}
