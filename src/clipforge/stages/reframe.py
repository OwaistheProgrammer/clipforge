"""Reframe: decide per output format which part of the source is shown and how.

Layouts:
  crop  - the region fills the output, centred on the dominant face (face_center) or the middle (center)
  blur  - the whole picture (optionally zoomed) fits inside, a blurred copy fills the rest
  black - like blur, but with black bars
  split   - two speakers stacked: the left person on top, the right one below
  facecam - a small fixed webcam face (gaming): webcam on top, the game below
  auto  - crop when the aspect ratios are close; facecam when a small fixed face sits near an edge;
          split when two people are on screen side by side; crop with one clear face; else blur

Burned-in subtitles: keep (add none), crop (region stays above/below their band),
cover/delogo (hide them and put ours on the same spot), ignore (add ours anyway).
"""

from __future__ import annotations

import math
import statistics

from ..models import BurnedSubs, FormatPlan, Keyframe, Panel, ProbeInfo, Reframe, Tracks

VERSION = "5"
ACTIONS = ("keep", "crop", "cover", "delogo", "ignore")
LAYOUTS = ("auto", "crop", "blur", "black", "split", "facecam")
# fallbacks when config/pipeline.toml [layout] lacks a key (the config values win)
DEFAULTS = {"blur_zoom": 1.0, "auto_face_share": 0.5, "auto_second_face": 0.5, "auto_same_aspect": 0.2,
            "caption_in_video": 0.8, "split_min_share": 0.5, "split_min_distance": 0.2, "split_zoom_h": 0.8,
            "facecam_max_area": 0.02, "facecam_max_move": 0.03, "facecam_min_share": 0.6, "facecam_share": 0.4,
            "facecam_pad": 3.0, "peak_zoom": 1.0, "peak_zoom_before_s": 0.3, "peak_zoom_hold_s": 2.0,
            "peak_zoom_anchor_y": 0.4}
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


def follow_path(tracks: Tracks, track_id: int, clip_start: float, cx0: float, cy0: float, half_w: float,
                cfg: dict) -> list[tuple[float, float]]:
    """Crop centre x over time (clip-relative seconds, source 0-1) that follows one face calmly.

    - dead zone: the crop only moves when the face leaves the middle part of the crop
    - smoothing + speed limit: moves are soft pans, not jitter
    - a big jump (camera cut) moves the crop at once instead of a long pan
    Returns (t, cx) points; one point = the crop stands still."""
    pts = [(s.t - clip_start, f.x + f.w / 2) for s in tracks.samples for f in s.faces if f.track_id == track_id]
    if len(pts) < 2:
        return [(0.0, cx0)]
    dz = cfg["follow_deadzone"] * half_w * 2           # share of the crop width the face may move in
    jump = cfg["follow_jump"]
    alpha = min(1.0, 1.0 / max(cfg["follow_smooth_s"] * tracks.sample_fps, 1.0))
    max_step = cfg["follow_max_speed"] * half_w * 2 / tracks.sample_fps
    out = []
    cx, target, smooth = cx0, cx0, cx0
    for t, fx in pts:
        if abs(fx - smooth) > jump:                     # camera cut / other shot: jump there
            target = smooth = cx = fx
        else:
            smooth += alpha * (fx - smooth)
            if abs(smooth - target) > dz:
                target = smooth - math.copysign(dz, smooth - target)
            step = max(-max_step, min(max_step, target - cx))
            cx += step
        out.append((max(t, 0.0), min(max(cx, half_w), 1 - half_w)))
    return simplify(out, cfg.get("follow_tolerance", 0.002))


def simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Fewer keyframes: drop points that lie on the line between their neighbours (within tol)."""
    if len(pts) <= 2:
        return pts if len(pts) < 2 or abs(pts[0][1] - pts[1][1]) > tol else pts[:1]
    keep = [pts[0]]
    for i in range(1, len(pts) - 1):
        (t0, x0), (t1, x1), (t2, x2) = keep[-1], pts[i], pts[i + 1]
        lin = x0 + (x2 - x0) * (t1 - t0) / (t2 - t0) if t2 > t0 else x1
        if abs(x1 - lin) > tol:
            keep.append(pts[i])
    keep.append(pts[-1])
    if all(abs(x - keep[0][1]) <= tol for _, x in keep):
        return keep[:1]
    return keep


def _faces_of(tracks: Tracks, tid: int) -> list:
    return [f for s in tracks.samples for f in s.faces if f.track_id == tid]


def _seen(tracks: Tracks, tid: int) -> float:
    if not tracks.samples:
        return 0.0
    return sum(1 for s in tracks.samples if any(f.track_id == tid for f in s.faces)) / len(tracks.samples)


def spots(tracks: Tracks, rx: float, ry: float, max_area: float | None = None) -> list[dict]:
    """Places in the picture where faces sit, merging tracks at the same place (the tracker often splits one
    person into several tracks, and a cut swaps the person at the same place). Each spot: centre cx, cy,
    median size w, h, its faces and share = part of the frames with a face there. Biggest share first."""
    groups: list[dict] = []
    weights = _track_weights(tracks)
    for tid in sorted(weights, key=weights.get, reverse=True):
        faces = [f for f in _faces_of(tracks, tid) if max_area is None or f.w * f.h <= max_area]
        if not faces:
            continue
        cx = statistics.median(f.x + f.w / 2 for f in faces)
        cy = statistics.median(f.y + f.h / 2 for f in faces)
        for g in groups:
            if abs(g["cx0"] - cx) <= rx and abs(g["cy0"] - cy) <= ry:
                g["ids"].add(tid)
                g["faces"] += faces
                break
        else:
            groups.append({"cx0": cx, "cy0": cy, "ids": {tid}, "faces": list(faces)})
    n = len(tracks.samples) or 1
    out = []
    for g in groups:
        fs = g["faces"]
        seen = sum(1 for s in tracks.samples
                   if any(f.track_id in g["ids"] and (max_area is None or f.w * f.h <= max_area) for f in s.faces))
        out.append({"cx": statistics.median(f.x + f.w / 2 for f in fs), "cy": statistics.median(f.y + f.h / 2 for f in fs),
                    "w": statistics.median(f.w for f in fs), "h": statistics.median(f.h for f in fs),
                    "faces": fs, "share": seen / n})
    return sorted(out, key=lambda s: s["share"], reverse=True)


def two_speakers(tracks: Tracks, cfg: dict) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Exactly two places side by side with a face most of the time: centres (left, right), else None.
    Three or more such places: None (decision 2026-11-28: split at most two people)."""
    found = [s for s in spots(tracks, cfg["split_min_distance"] / 2, 0.25) if s["share"] >= cfg["split_min_share"]]
    if len(found) != 2 or abs(found[0]["cx"] - found[1]["cx"]) < cfg["split_min_distance"]:
        return None
    left, right = sorted(found, key=lambda s: s["cx"])
    return (left["cx"], left["cy"]), (right["cx"], right["cy"])


def facecam_box(tracks: Tracks, cfg: dict) -> tuple[float, float, float, float] | None:
    """A small face that does not move and sits near an edge (webcam over gameplay): median box (x, y, w, h)."""
    found = spots(tracks, 0.05, 0.05, max_area=cfg["facecam_max_area"])
    if not found or found[0]["share"] < cfg["facecam_min_share"]:
        return None
    s = found[0]
    if len(s["faces"]) < 3:
        return None
    cx = [f.x + f.w / 2 for f in s["faces"]]
    cy = [f.y + f.h / 2 for f in s["faces"]]
    if statistics.pstdev(cx) > cfg["facecam_max_move"] or statistics.pstdev(cy) > cfg["facecam_max_move"]:
        return None
    if 0.3 < s["cx"] < 0.7 and 0.3 < s["cy"] < 0.7:
        return None   # in the middle: a person, not a webcam overlay
    others = [o for o in spots(tracks, 0.1, 0.25)
              if o["share"] >= cfg["split_min_share"] and (abs(o["cx"] - s["cx"]) > 0.1 or abs(o["cy"] - s["cy"]) > 0.25)]
    if others:
        return None   # another face is on screen most of the time: people talking, not a webcam over a game
    return s["cx"] - s["w"] / 2, s["cy"] - s["h"] / 2, s["w"], s["h"]


def choose_layout(requested: str, tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int, cfg: dict) -> str:
    if requested != "auto":
        return requested
    cfg = {**DEFAULTS, **cfg}
    if abs(math.log((src_w / src_h) / (out_w / out_h))) <= cfg["auto_same_aspect"]:
        return "crop"  # almost the same shape: cropping loses little
    if out_w / out_h < 1 and cfg.get("auto_split", True):   # stacking only makes sense for tall outputs
        if facecam_box(tracks, cfg):
            return "facecam"
        if two_speakers(tracks, cfg):
            return "split"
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
         layout_cfg: dict | None = None, caption_y: float = 0.68, clip_start: float = 0.0,
         peak: float | None = None, clip_end: float | None = None) -> FormatPlan:
    """peak: source time of the key moment; with [layout] peak_zoom > 1 the crop punches in there."""
    if action not in ACTIONS:
        raise ValueError(f"unknown burned_subs action '{action}', choose one of {ACTIONS}")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout '{layout}', choose one of {LAYOUTS}")
    cfg = {**DEFAULTS, **(layout_cfg or {})}
    mode = choose_layout(layout, tracks, src_w, src_h, out_w, out_h, cfg)
    if mode in ("split", "facecam"):
        panels = split_panels(mode, tracks, src_w, src_h, out_w, out_h, cfg)
        if panels:
            act = action if (bs and bs.detected) else "none"
            act = "cover" if act == "crop" else act       # no room to crop around their band in a split
            seam = panels[0].out_h / out_h
            return FormatPlan(layout=mode, out_w=out_w, out_h=out_h, crop_w=src_w, crop_h=src_h,
                              keyframes=[Keyframe(t=0.0, cx=0.5, cy=0.5)], burned_subs_action=act,
                              caption_center_y=round(seam, 4), add_captions=act != "keep", panels=panels)
        # asked for split/facecam but the clip does not fit it: decide like auto, without stacking
        mode = choose_layout("auto", tracks, src_w, src_h, out_w, out_h, {**cfg, "auto_split": False})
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
    manual = cfg.get("manual_cx")       # editor (M13): the person placed the crop, no following
    if manual is not None and mode == "crop" and cw < src_w:
        cx = min(max(float(manual), half_w), 1 - half_w)
    keys = [Keyframe(t=0.0, cx=round(cx, 4), cy=round(cy, 4))]
    if fc and mode == "crop" and cfg.get("follow") and cw < src_w and manual is None:
        keys = [Keyframe(t=round(t, 3), cx=round(x, 4), cy=round(cy, 4))
                for t, x in follow_path(tracks, tracks.dominant_track_id, clip_start, cx, cy, half_w, cfg)]
    zoom = []
    if mode == "crop" and peak is not None and cfg["peak_zoom"] > 1.0:
        a = max(peak - clip_start - cfg["peak_zoom_before_s"], 0.0)
        b = a + cfg["peak_zoom_hold_s"]
        if clip_end is not None:
            b = min(b, clip_end - clip_start)
        if b - a >= 0.5:
            zoom = [(round(a, 3), round(b, 3))]
    return FormatPlan(layout=name, out_w=out_w, out_h=out_h, crop_w=cw, crop_h=ch, keyframes=keys,
                      zoom=zoom, zoom_factor=cfg["peak_zoom"] if zoom else 1.0,
                      zoom_anchor_y=cfg["peak_zoom_anchor_y"],
                      burned_subs_action=act, caption_center_y=round(min(max(cap, 0.05), 0.95), 4),
                      add_captions=act != "keep")


def _region(cx: float, cy: float, rw: float, rh: float, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Region (pixels, even) of size rw x rh around a centre (0-1), kept inside the source."""
    w = max(2, min(int(rw), src_w) // 2 * 2)
    h = max(2, min(int(rh), src_h) // 2 * 2)
    x = int(round(cx * src_w - w / 2))
    y = int(round(cy * src_h - h / 2))
    return max(0, min(x, src_w - w)), max(0, min(y, src_h - h)), w, h


def split_panels(mode: str, tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int,
                 cfg: dict) -> list[Panel]:
    """Two stacked panels for split (speakers) or facecam (webcam + game). [] when it does not apply."""
    if mode == "split":
        pair = two_speakers(tracks, cfg)
        if not pair:
            return []
        top_h = out_h // 4 * 2
        out_hs = [top_h, out_h - top_h]
        centres = list(pair)
        dist = abs(centres[0][0] - centres[1][0]) * src_w
        panels = []
        for (cx, cy), ph in zip(centres, out_hs):
            aspect = out_w / ph
            rh = min(src_h * cfg["split_zoom_h"], dist * 0.95 / aspect)   # keep the other person mostly out
            rw = rh * aspect
            x, y, w, h = _region(cx, cy + rh / src_h * 0.12, rw, rh, src_w, src_h)
            panels.append(Panel(x=x, y=y, w=w, h=h, out_h=ph))
        return panels
    box = facecam_box(tracks, cfg)
    if not box:
        return []
    fx, fy, fw, fh = box
    top_h = int(out_h * cfg["facecam_share"]) // 2 * 2
    aspect_top = out_w / top_h
    rh = min(fh * src_h * cfg["facecam_pad"], src_h)
    rw = rh * aspect_top
    if rw > src_w:
        rw, rh = src_w, src_w / aspect_top
    cam = _region(fx + fw / 2, fy + fh / 2, rw, rh, src_w, src_h)
    bottom_h = out_h - top_h
    gw, gh = crop_size(src_w, src_h, out_w, bottom_h)
    game = _region(0.5, 0.5, gw, gh, src_w, src_h)
    return [Panel(x=cam[0], y=cam[1], w=cam[2], h=cam[3], out_h=top_h),
            Panel(x=game[0], y=game[1], w=game[2], h=game[3], out_h=bottom_h)]


def crop_xy(fp: FormatPlan, src_w: int, src_h: int, k: Keyframe | None = None) -> tuple[int, int]:
    k = k or fp.keyframes[0]
    x = int(round(k.cx * src_w - fp.crop_w / 2))
    y = int(round(k.cy * src_h - fp.crop_h / 2))
    return max(0, min(x, src_w - fp.crop_w)), max(0, min(y, src_h - fp.crop_h))


def crop_x_expr(fp: FormatPlan, src_w: int, src_h: int) -> str:
    """FFmpeg expression for the crop x over time t (clip-relative): piecewise linear between keyframes."""
    xs = [(k.t, crop_xy(fp, src_w, src_h, k)[0]) for k in fp.keyframes]
    if len(xs) == 1:
        return str(xs[0][1])
    expr = str(xs[-1][1])
    for (t0, x0), (t1, x1) in reversed(list(zip(xs, xs[1:]))):
        seg = str(x0) if x0 == x1 or t1 <= t0 else f"{x0}+({x1 - x0})*(t-{t0:.3f})/{t1 - t0:.3f}"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return f"if(lt(t,{xs[0][0]:.3f}),{xs[0][1]},{expr})"


def run(job, clip, pipeline: dict, caption_y: float) -> dict:
    probe = job.load_model("probe.json", ProbeInfo)
    tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    o = pipeline["output"]
    formats = {}
    for name in o["formats"]:
        size = pipeline["format_sizes"].get(name)
        cfg = pipeline["layout"]
        if name != o["formats"][0] and "manual_cx" in cfg:     # the editor's crop was set on the first format
            cfg = {k: v for k, v in cfg.items() if k != "manual_cx"}
        if size is None:
            raise ValueError(f"unknown format '{name}', see config/formats.toml")
        formats[name] = plan(tracks, probe.width, probe.height, size["width"], size["height"], bs,
                             pipeline["burned_subs"]["action"], o["layout"], cfg, caption_y,
                             clip.start, getattr(clip, "peak", None), clip.end)
    out = f"clips/{clip.clip_id}/reframe.json"
    job.save_model(out, Reframe(formats=formats))
    return {"outputs": [out]}
