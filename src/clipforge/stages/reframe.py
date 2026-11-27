"""Reframe: compute a static 9:16 crop centred on the dominant face (M1: one keyframe).

Also decides what happens with subtitles already burned into the source:
keep (add none), crop (zoom so they are outside the frame), cover/delogo (hide them
and put ours on the same spot), ignore (add ours anyway).
"""

from __future__ import annotations

import statistics

from ..models import BurnedSubs, FormatPlan, Keyframe, ProbeInfo, Reframe, Tracks

VERSION = "2"
ACTIONS = ("keep", "crop", "cover", "delogo", "ignore")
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


def _face_center(tracks: Tracks) -> tuple[float, float] | None:
    if tracks.dominant_track_id is None:
        return None
    faces = [f for s in tracks.samples for f in s.faces if f.track_id == tracks.dominant_track_id]
    if not faces:
        return None
    return (statistics.median(f.x + f.w / 2 for f in faces), statistics.median(f.y + f.h / 2 for f in faces))


def plan(tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int,
         bs: BurnedSubs | None = None, action: str = "keep") -> FormatPlan:
    if action not in ACTIONS:
        raise ValueError(f"unknown burned_subs action '{action}', choose one of {ACTIONS}")
    detected = bool(bs and bs.detected)
    act = action if detected else "none"

    # vertical room: for "crop" the frame must stay above (or below) the subtitle band
    lo, hi = 0.0, 1.0
    if act == "crop":
        band_mid = (bs.y0 + bs.y1) / 2
        lo, hi = (0.0, bs.y0) if band_mid >= 0.5 else (bs.y1, 1.0)
        if (hi - lo) < MIN_CROP_SHARE:
            act, lo, hi = "cover", 0.0, 1.0   # not enough room left: hide them instead
    cw, ch = crop_size(src_w, src_h, out_w, out_h, max_h=int((hi - lo) * src_h))

    fc = _face_center(tracks)
    if fc:
        cx, cy = fc[0], fc[1] + (ch / src_h) * 0.1   # keep eyes in the upper part
        layout = "face_center"
    else:
        cx, cy, layout = 0.5, (lo + hi) / 2, "center"
    half_w, half_h = cw / src_w / 2, ch / src_h / 2
    cx = min(max(cx, half_w), 1 - half_w)
    cy = min(max(cy, lo + half_h), hi - half_h)

    caption_y = None
    if act in ("cover", "delogo"):
        # our captions sit where theirs were (output coordinates)
        y_top = cy - half_h
        caption_y = min(max(((bs.y0 + bs.y1) / 2 - y_top) / (ch / src_h), 0.05), 0.95)
    return FormatPlan(layout=layout, out_w=out_w, out_h=out_h, crop_w=cw, crop_h=ch,
                      keyframes=[Keyframe(t=0.0, cx=round(cx, 4), cy=round(cy, 4))],
                      burned_subs_action=act, caption_center_y=None if caption_y is None else round(caption_y, 4),
                      add_captions=act != "keep")


def crop_xy(fp: FormatPlan, src_w: int, src_h: int) -> tuple[int, int]:
    k = fp.keyframes[0]
    x = int(round(k.cx * src_w - fp.crop_w / 2))
    y = int(round(k.cy * src_h - fp.crop_h / 2))
    return max(0, min(x, src_w - fp.crop_w)), max(0, min(y, src_h - fp.crop_h))


def run(job, clip, pipeline: dict, action: str | None = None) -> dict:
    probe = job.load_model("probe.json", ProbeInfo)
    tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    o = pipeline["output"]
    fp = plan(tracks, probe.width, probe.height, o["width"], o["height"], bs,
              action or pipeline["burned_subs"]["action"])
    name = f"clips/{clip.clip_id}/reframe.json"
    job.save_model(name, Reframe(formats={"9x16": fp}))
    return {"outputs": [name]}
