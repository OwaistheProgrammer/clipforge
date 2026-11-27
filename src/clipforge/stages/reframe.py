"""Reframe: compute a static 9:16 crop centred on the dominant face (M1: one keyframe)."""

from __future__ import annotations

import statistics

from ..models import FormatPlan, Keyframe, ProbeInfo, Reframe, Tracks

VERSION = "1"


def crop_size(src_w: int, src_h: int, out_w: int, out_h: int) -> tuple[int, int]:
    """Largest crop with the output aspect ratio that fits the source (even numbers)."""
    target = out_w / out_h
    if src_w / src_h > target:          # source wider: full height
        ch = src_h
        cw = int(round(src_h * target))
    else:                               # source narrower/taller: full width
        cw = src_w
        ch = int(round(src_w / target))
    return min(cw, src_w) // 2 * 2, min(ch, src_h) // 2 * 2


def plan(tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int) -> FormatPlan:
    cw, ch = crop_size(src_w, src_h, out_w, out_h)
    faces = [f for s in tracks.samples for f in s.faces if f.track_id == tracks.dominant_track_id] \
        if tracks.dominant_track_id is not None else []
    if faces:
        cx = statistics.median(f.x + f.w / 2 for f in faces)
        # keep eyes in the upper third when the crop is shorter than the source
        cy = statistics.median(f.y + f.h / 2 for f in faces) + (ch / src_h) * 0.1
        layout = "face_center"
    else:
        cx, cy, layout = 0.5, 0.5, "center"
    # clamp so the crop stays inside the frame
    half_w, half_h = cw / src_w / 2, ch / src_h / 2
    cx = min(max(cx, half_w), 1 - half_w)
    cy = min(max(cy, half_h), 1 - half_h)
    return FormatPlan(layout=layout, out_w=out_w, out_h=out_h, crop_w=cw, crop_h=ch,
                      keyframes=[Keyframe(t=0.0, cx=round(cx, 4), cy=round(cy, 4))])


def crop_xy(fp: FormatPlan, src_w: int, src_h: int) -> tuple[int, int]:
    k = fp.keyframes[0]
    x = int(round(k.cx * src_w - fp.crop_w / 2))
    y = int(round(k.cy * src_h - fp.crop_h / 2))
    return max(0, min(x, src_w - fp.crop_w)), max(0, min(y, src_h - fp.crop_h))


def run(job, clip, pipeline: dict) -> dict:
    probe = job.load_model("probe.json", ProbeInfo)
    tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
    o = pipeline["output"]
    fp = plan(tracks, probe.width, probe.height, o["width"], o["height"])
    name = f"clips/{clip.clip_id}/reframe.json"
    job.save_model(name, Reframe(formats={"9x16": fp}))
    return {"outputs": [name]}
