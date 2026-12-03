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

from ..models import BurnedSubs, FormatPlan, Keyframe, Panel, ProbeInfo, Reframe, Speakers, SpeakerTurn, Tracks

VERSION = "10"
ACTIONS = ("keep", "crop", "cover", "delogo", "ignore")
LAYOUTS = ("auto", "crop", "blur", "black", "split", "facecam")
# fallbacks when config/pipeline.toml [layout] lacks a key (the config values win)
DEFAULTS = {"blur_zoom": 1.0, "auto_face_share": 0.5, "auto_second_face": 0.5, "auto_same_aspect": 0.2,
            "caption_in_video": 0.8, "split_min_share": 0.5, "split_min_distance": 0.2, "split_zoom_h": 0.8,
            "split_chosen_min_share": 0.2, "split_fill_gap_s": 1.0, "split_min_range_s": 2.0,
            "split_full_share": 0.9,
            "facecam_max_area": 0.02, "facecam_max_move": 0.03, "facecam_min_share": 0.6, "facecam_share": 0.4,
            "facecam_pad": 3.0, "empty_center": True, "empty_center_s": 1.0, "empty_shot_change": 0.25, "facecam_grid_spots": 2, "facecam_grid_share": 0.25, "peak_zoom": 1.0, "peak_zoom_before_s": 0.3, "peak_zoom_hold_s": 2.0,
            "peak_zoom_anchor_y": 0.4, "auto_speaker_share": 0.3,
            "avoid_cut": True, "avoid_cut_min_face": 0.2, "avoid_cut_visible": 0.1, "avoid_cut_smooth_s": 1.0}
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


def _near(faces: dict, x: float | None, dx: float) -> int | None:
    """The track id of the face whose centre is closest to x (within dx), else None."""
    if x is None:
        return None
    d = {tid: abs(f.x + f.w / 2 - x) for tid, f in faces.items()}
    tid = min(d, key=d.get) if d else None
    return tid if tid is not None and d[tid] <= dx else None


def voice_at(voice: list[SpeakerTurn] | None, t: float) -> SpeakerTurn | None:
    """The voice turn at source time t (M18; overlapping turns: the longer one wins)."""
    hit = [v for v in voice or () if v.start <= t <= v.end]
    return max(hit, key=lambda v: v.end - v.start) if hit else None


def speaker_points(tracks: Tracks, clip_start: float, cfg: dict,
                   voice: list[SpeakerTurn] | None = None) -> list[tuple[float, float]] | None:
    """Face centre x over time of the person who talks, or None when there is nobody to choose between (one
    person, or neither voice turns nor mouth data). voice (M18, speakers.json): a voice matched to a place in
    the picture decides who talks: the crop cuts to that face right away, speaker_voice_lead_s before the turn
    (a cut slightly early feels on time). While nobody or an unmatched voice talks, the crop stays (a mouth that
    always moves, wind or a scarf, would pull it to the wrong person). Without matched voices the mouth motion
    decides as before M18: a new speaker must talk for speaker_hold_s before the crop moves."""
    if not cfg.get("speaker_follow", True):
        return None
    weights = _track_weights(tracks)
    total = sum(weights.values())
    big = {tid for tid, v in weights.items() if total and v / total >= cfg.get("speaker_min_share", 0.15)}
    if not cfg.get("speaker_voice", True) or not any(v.face_x is not None for v in voice or ()):
        voice = []
    lead = cfg.get("speaker_voice_lead_s", 0.3)
    dx = cfg.get("speaker_place_dx", 0.1)
    if not (voice or (len(big) >= 2 and any(f.mouth is not None for s in tracks.samples for f in s.faces))):
        return None
    win = max(1, int(round(cfg.get("speaker_window_s", 1.0) * tracks.sample_fps)))
    hold = max(1, int(round(cfg.get("speaker_hold_s", 0.6) * tracks.sample_fps)))
    thr = cfg.get("speaker_mouth_min", 4.0)
    hist: dict[int, list[float]] = {}
    current = tracks.dominant_track_id if tracks.dominant_track_id in big else next(iter(big), None)
    last_x = None
    challenger, count = None, 0
    pts = []
    switches = 0
    for s in tracks.samples:
        everyone = {f.track_id: f for f in s.faces}
        # with voices every face counts (the tracker splits people into short tracks), without only the big ones
        here = dict(everyone) if voice else {tid: f for tid, f in everyone.items() if tid in big}
        for tid in big | set(here):
            m = here[tid].mouth if tid in here and here[tid].mouth is not None else 0.0
            hist.setdefault(tid, []).append(m)
        if voice:                                 # the voice knows who talks: no guessing from the mouth
            turn = voice_at(voice, s.t + lead)
            said = _near(everyone, turn.face_x, dx) if turn and turn.face_x is not None else None
            if said is not None:
                here[said] = everyone[said]
                if said != current:
                    current, challenger, count = said, None, 0
                    switches += 1
            talks = False
        else:
            level = {tid: statistics.median(hist[tid][-win:]) for tid in here}   # median: one noisy sample is no speech
            best = max(level, key=level.get) if level else None
            cur = statistics.median(hist[current][-win:]) if current in here and current in hist else 0.0
            talks = best is not None and best != current and level[best] >= thr and level[best] > cur
        if talks:
            count = count + 1 if challenger == best else 1
            challenger = best
            if count >= hold or current not in here:
                current, challenger, count = best, None, 0
                switches += 1
        else:
            challenger, count = None, 0
        if current not in here and here:          # the speaker's track ended: the face at the same place, else the biggest
            same = _near(here, last_x, dx)
            current = same if same is not None else max(here, key=lambda k: here[k].w * here[k].h)
        f = here.get(current)
        if f is not None:
            last_x = f.x + f.w / 2
            pts.append((s.t - clip_start, last_x))
    return pts if switches and len(pts) >= 2 else None


def follow_path(tracks: Tracks, track_id: int, clip_start: float, cx0: float, cy0: float, half_w: float,
                cfg: dict, pts: list[tuple[float, float]] | None = None) -> list[tuple[float, float]]:
    """Crop centre x over time (clip-relative seconds, source 0-1) that follows one face calmly.

    - dead zone: the crop only moves when the face leaves the middle part of the crop
    - smoothing + speed limit: moves are soft pans, not jitter
    - a big jump (camera cut) moves the crop at once instead of a long pan
    Returns (t, cx) points; one point = the crop stands still."""
    if pts is None:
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


def path_at(keys: list[tuple[float, float]], t: float) -> float:
    """The crop path (t, cx) at time t, linear between its points."""
    if len(keys) == 1 or t <= keys[0][0]:
        return keys[0][1]
    for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
        if t <= t1:
            return x0 + (x1 - x0) * (t - t0) / (t1 - t0) if t1 > t0 else x1
    return keys[-1][1]


def empty_shots(tracks: Tracks, clip_start: float, cfg: dict) -> list[tuple[float, float]]:
    """Clip-relative ranges without any face that start with a clear change of the picture: a zoom, a pan or
    an insert that shows no people (measured 2026-12-03: a zoom from a webcam grid onto the answer boards,
    change 0.38, missed as a cut at 0.45). A person who only looks away changes the picture little (~0.03)."""
    S = tracks.samples
    step = 1 / tracks.sample_fps
    out, i = [], 0
    while i < len(S):
        if S[i].faces:
            i += 1
            continue
        j = i
        while j < len(S) and not S[j].faces:
            j += 1
        a = S[i].t - clip_start
        b = (S[j].t if j < len(S) else S[-1].t + step) - clip_start
        change = max(S[k].change for k in range(i, min(i + 2, j)))     # the change may come one sample late
        if b - a >= cfg["empty_center_s"] and change >= cfg["empty_shot_change"]:
            out.append((max(a, 0.0), b))
        i = j
    return out


def center_in(keys: list[tuple[float, float]], ranges: list[tuple[float, float]], step: float,
              x: float = 0.5) -> list[tuple[float, float]]:
    """The crop path with the crop at x during the ranges; it jumps there within one sample step, like a cut."""
    def at(t: float) -> float:
        return path_at(keys, t)
    pts = {t: v for t, v in keys if not any(a - step < t < b + step for a, b in ranges)}
    for a, b in ranges:
        if a - step >= 0:
            pts[round(a - step, 3)] = at(a - step)
        pts[round(a, 3)] = x
        pts[round(b, 3)] = x
        pts[round(b + step, 3)] = at(b + step)
    return sorted(pts.items())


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


def no_cut_x(cx: float, faces: list, half_w: float, cfg: dict) -> float:
    """The crop centre nearest to cx at which no face is cut in half: the face nearest the centre (the one
    the crop shows) is fully inside, every other face of some size (avoid_cut_min_face of the biggest) is fully
    inside or at most avoid_cut_visible of it is. cx when there is no such place (people too close)."""
    if not faces:
        return cx
    big = max(f.w * f.h for f in faces)
    faces = [f for f in faces if f.w * f.h >= cfg["avoid_cut_min_face"] * big]
    main = min(faces, key=lambda f: abs(f.x + f.w / 2 - cx))
    vis = cfg["avoid_cut_visible"]
    lo, hi = half_w, 1 - half_w

    def ok(x: float) -> bool:
        a, b = x - half_w, x + half_w
        for f in faces:
            seen = max(0.0, min(b, f.x + f.w) - max(a, f.x)) / f.w if f.w > 0 else 1.0
            if seen < (0.999 if f is main else 1 - 1e-6) and (f is main or seen > vis + 1e-6):
                return False
        return True
    if ok(cx):
        return cx
    cands = []                       # the edges of every face's "fully in" and "out" ranges are the only places
    for f in faces:                  # where ok() can change
        cands += [f.x + f.w - half_w, f.x + half_w,                     # fully inside
                  f.x - half_w, f.x + f.w + half_w]           # outside, left / right (all of it: a face
                                                                # that shakes then stays out)
    good = [x for x in cands if lo - 1e-9 <= x <= hi + 1e-9 and ok(min(max(x, lo), hi))]
    return min(max(min(good, key=lambda x: abs(x - cx)), lo), hi) if good else cx


def avoid_cuts(keys: list[tuple[float, float]], tracks: Tracks, clip_start: float, half_w: float,
               cfg: dict) -> list[tuple[float, float]]:
    """Move the crop path (t clip-relative, cx) a little wherever it would cut a face in half (no_cut_x), the
    moves smoothed (median over avoid_cut_smooth_s, so a face at the edge does not make the crop wobble)."""
    if not tracks.samples:
        return keys
    pts = [(max(s.t - clip_start, 0.0), path_at(keys, s.t - clip_start), s.faces) for s in tracks.samples]
    delta = [no_cut_x(x, faces, half_w, cfg) - x for _, x, faces in pts]
    if not any(abs(d) > 1e-6 for d in delta):
        return keys
    w = max(1, int(round(cfg["avoid_cut_smooth_s"] * tracks.sample_fps / 2)))
    smooth = [statistics.median(delta[max(0, i - w):i + w + 1]) for i in range(len(delta))]
    out = [(round(t, 3), min(max(x + d, half_w), 1 - half_w)) for (t, x, _), d in zip(pts, smooth)]
    return simplify(out, cfg.get("follow_tolerance", 0.002))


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


def two_speakers(tracks: Tracks, cfg: dict, chosen: bool = False) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Two places side by side with a face: centres (left, right), else None.
    auto: exactly two places seen most of the time; three or more: None (decision 2026-11-28: split at most
    two people). chosen (the person picked split): a lower share is enough and the two places seen most
    that are far enough apart are used."""
    dist = cfg["split_min_distance"]
    share = cfg["split_chosen_min_share"] if chosen else cfg["split_min_share"]
    found = [s for s in spots(tracks, dist / 2, 0.25) if s["share"] >= share]
    if chosen and found:
        far = [s for s in found[1:] if abs(s["cx"] - found[0]["cx"]) >= dist]
        found = [found[0], far[0]] if far else found[:1]
    if len(found) != 2 or abs(found[0]["cx"] - found[1]["cx"]) < dist:
        return None
    left, right = sorted(found, key=lambda s: s["cx"])
    return (left["cx"], left["cy"]), (right["cx"], right["cy"])


def split_reason(tracks: Tracks, cfg: dict) -> str:
    """Why a chosen split did not fit (German, shown in the editor)."""
    found = [s for s in spots(tracks, cfg["split_min_distance"] / 2, 0.25)
             if s["share"] >= cfg["split_chosen_min_share"]]
    if not found:
        return "Es wurde kaum ein Gesicht gefunden."
    if len(found) == 1:
        return "Es ist meistens nur eine Person zu sehen."
    if two_speakers(tracks, cfg, chosen=True):
        return "Die zwei Personen sind nie lange genug gleichzeitig zu sehen."
    return "Die zwei Personen stehen zu nah beieinander."


def outside(tracks: Tracks, ranges: list[tuple[float, float]], clip_start: float) -> Tracks:
    """The face samples outside the stacked ranges, with the main face of those samples."""
    keep = [s for s in tracks.samples if not any(a <= s.t - clip_start <= b for a, b in ranges)]
    rest = tracks.model_copy(update={"samples": keep})
    weights = _track_weights(rest)
    return rest.model_copy(update={"dominant_track_id": max(weights, key=weights.get) if weights else None})


def both_visible(tracks: Tracks, pair, clip_start: float, clip_end: float, cfg: dict) -> list[tuple[float, float]]:
    """Clip-relative (start, end) ranges in which both split places show a face. Short gaps (a missed
    detection, a glance away) are filled, short ranges dropped, so the layout does not flicker."""
    if not pair or not tracks.samples:
        return []
    rx = cfg["split_min_distance"] / 2
    times = sorted(s.t for s in tracks.samples)
    step = statistics.median([b - a for a, b in zip(times, times[1:])]) if len(times) > 1 else 0.5
    marks = []
    for s in sorted(tracks.samples, key=lambda s: s.t):
        both = all(any(abs(f.x + f.w / 2 - cx) <= rx and abs(f.y + f.h / 2 - cy) <= 0.25 for f in s.faces)
                   for cx, cy in pair)
        marks.append((s.t - clip_start, both))
    runs: list[list[float]] = []
    for t, ok in marks:
        if not ok:
            continue
        a, b = t - step / 2, t + step / 2
        if runs and a - runs[-1][1] <= cfg["split_fill_gap_s"]:
            runs[-1][1] = b
        else:
            runs.append([a, b])
    length = clip_end - clip_start
    edge = max(step, cfg["split_fill_gap_s"])     # no short flash of the other layout at the start or end
    out = []
    for a, b in runs:
        a, b = max(a, 0.0), min(b, length)
        if b - a >= min(cfg["split_min_range_s"], length * cfg["split_full_share"]):   # short clips: share
            out.append((round(0.0 if a < edge else a, 3), round(length if length - b < edge else b, 3)))
    return out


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
    grid = [o for o in found[1:] if o["share"] >= cfg["facecam_grid_share"] and len(o["faces"]) >= 3
            and statistics.pstdev([f.x + f.w / 2 for f in o["faces"]]) <= cfg["facecam_max_move"]
            and statistics.pstdev([f.y + f.h / 2 for f in o["faces"]]) <= cfg["facecam_max_move"]]
    if len(grid) >= cfg["facecam_grid_spots"]:
        return None   # more small faces at fixed places: a video call of a group, not one webcam over a game
    others = [o for o in spots(tracks, 0.1, 0.25)
              if o["share"] >= cfg["split_min_share"] and (abs(o["cx"] - s["cx"]) > 0.1 or abs(o["cy"] - s["cy"]) > 0.25)]
    if others and not cfg.get("gameplay"):     # in a game other "faces" are characters, not people
        return None   # another face is on screen most of the time: people talking, not a webcam over a game
    return s["cx"] - s["w"] / 2, s["cy"] - s["h"] / 2, s["w"], s["h"]


def voiced_share(voice: list[SpeakerTurn] | None, clip_start: float, clip_end: float | None) -> float:
    """Share of the clip in which a voice matched to a face talks (M18)."""
    if not voice or clip_end is None or clip_end <= clip_start:
        return 0.0
    return sum(v.end - v.start for v in voice if v.face_x is not None) / (clip_end - clip_start)


def choose_layout(requested: str, tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int, cfg: dict,
                  voiced: float = 0.0) -> str:
    """voiced: share of the clip with a known speaker (M18); with enough, several people get a crop that
    jumps to whoever talks instead of blur."""
    if requested != "auto":
        return requested
    cfg = {**DEFAULTS, **cfg}
    if cfg.get("gameplay"):      # M21: webcam on top and the game below, else the whole game (no crop on a character)
        return "facecam" if out_w / out_h < 1 and facecam_box(tracks, cfg) else "blur"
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
    if seen >= cfg["auto_face_share"] and second < cfg["auto_second_face"]:
        return "crop"
    if cfg.get("speaker_follow", True) and cfg.get("speaker_voice", True) and voiced >= cfg["auto_speaker_share"]:
        return "crop"   # several people, and the voice says who talks: follow the speaker
    return "blur"


def fitted_box(region_w: int, region_h: int, out_w: int, out_h: int) -> tuple[int, int, int, int]:
    """Where the region lands inside the output when fitted (x, y, w, h), even numbers."""
    scale = min(out_w / region_w, out_h / region_h)
    w = int(region_w * scale) // 2 * 2
    h = int(region_h * scale) // 2 * 2
    return (out_w - w) // 4 * 2, (out_h - h) // 4 * 2, w, h  # even offsets for yuv420


def plan(tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int,
         bs: BurnedSubs | None = None, action: str = "keep", layout: str = "crop",
         layout_cfg: dict | None = None, caption_y: float = 0.68, clip_start: float = 0.0,
         peak: float | None = None, clip_end: float | None = None,
         voice: list[SpeakerTurn] | None = None) -> FormatPlan:
    """peak: source time of the key moment; with [layout] peak_zoom > 1 the crop punches in there.
    voice: who talks when (M18 speakers.json), the crop follows the speaker."""
    if action not in ACTIONS:
        raise ValueError(f"unknown burned_subs action '{action}', choose one of {ACTIONS}")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout '{layout}', choose one of {LAYOUTS}")
    cfg = {**DEFAULTS, **(layout_cfg or {})}
    voiced = voiced_share(voice, clip_start, clip_end)
    mode = choose_layout(layout, tracks, src_w, src_h, out_w, out_h, cfg, voiced)
    note = None
    if mode in ("split", "facecam"):
        chosen = layout == mode
        panels = split_panels(mode, tracks, src_w, src_h, out_w, out_h, cfg, chosen=chosen)
        ranges, alt = [], None
        if panels and mode == "split":
            # stacked only while both people are on screen; other shots (a cut, one person) get crop/blur
            end = clip_end if clip_end is not None else max((s.t for s in tracks.samples), default=clip_start)
            ranges = both_visible(tracks, two_speakers(tracks, cfg, chosen=chosen), clip_start, end, cfg)
            covered = sum(b - a for a, b in ranges) / max(end - clip_start, 1e-6)
            if not ranges:
                panels = []
            elif covered < cfg["split_full_share"]:
                rest = outside(tracks, ranges, clip_start)        # decide and follow on the other shots only
                other = choose_layout("auto", rest, src_w, src_h, out_w, out_h, {**cfg, "auto_split": False}, voiced)
                alt = plan(rest, src_w, src_h, out_w, out_h, bs, action, other, cfg, caption_y,
                           clip_start, None, clip_end, voice)
            else:
                ranges = []
        if panels:
            act = action if (bs and bs.detected) else "none"
            act = "cover" if act == "crop" else act       # no room to crop around their band in a split
            seam = panels[0].out_h / out_h
            return FormatPlan(layout=mode, out_w=out_w, out_h=out_h, crop_w=src_w, crop_h=src_h,
                              keyframes=[Keyframe(t=0.0, cx=0.5, cy=0.5)], burned_subs_action=act,
                              caption_center_y=round(seam, 4), add_captions=act != "keep", panels=panels,
                              split_ranges=ranges, alt=alt)
        # asked for split/facecam but the clip does not fit it: decide like auto, without stacking
        if layout == mode:
            note = (split_reason(tracks, cfg) if mode == "split"
                    else "Keine kleine, feste Webcam am Bildrand gefunden.")
        mode = choose_layout("auto", tracks, src_w, src_h, out_w, out_h, {**cfg, "auto_split": False}, voiced)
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
        fcfg = cfg
        if voiced > 0 and cfg.get("speaker_voice", True):    # known speakers: a change of person is a cut, not a pan
            fcfg = {**cfg, "follow_jump": min(cfg["follow_jump"], cfg.get("speaker_cut_dx", 0.12))}
        keys = [Keyframe(t=round(t, 3), cx=round(x, 4), cy=round(cy, 4))
                for t, x in follow_path(tracks, tracks.dominant_track_id, clip_start, cx, cy, half_w, fcfg,
                                        speaker_points(tracks, clip_start, cfg, voice))]
    if mode == "crop" and fc and cfg["empty_center"] and cw < src_w and manual is None:
        shots = empty_shots(tracks, clip_start, cfg)
        if shots:
            keys = [Keyframe(t=t, cx=round(x, 4), cy=keys[0].cy)
                    for t, x in center_in([(k.t, k.cx) for k in keys], shots, 1 / tracks.sample_fps)]
    if mode == "crop" and fc and cfg["avoid_cut"] and cw < src_w and manual is None:
        keys = [Keyframe(t=t, cx=round(x, 4), cy=keys[0].cy)
                for t, x in avoid_cuts([(k.t, k.cx) for k in keys], tracks, clip_start, half_w, cfg)]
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
                      add_captions=act != "keep", note=note)


def _region(cx: float, cy: float, rw: float, rh: float, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Region (pixels, even) of size rw x rh around a centre (0-1), kept inside the source."""
    w = max(2, min(int(rw), src_w) // 2 * 2)
    h = max(2, min(int(rh), src_h) // 2 * 2)
    x = int(round(cx * src_w - w / 2))
    y = int(round(cy * src_h - h / 2))
    return max(0, min(x, src_w - w)), max(0, min(y, src_h - h)), w, h


def split_panels(mode: str, tracks: Tracks, src_w: int, src_h: int, out_w: int, out_h: int,
                 cfg: dict, chosen: bool = False) -> list[Panel]:
    """Two stacked panels for split (speakers) or facecam (webcam + game). [] when it does not apply."""
    if mode == "split":
        pair = two_speakers(tracks, cfg, chosen=chosen)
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
    sp = f"clips/{clip.clip_id}/speakers.json"
    voice = job.load_model(sp, Speakers).turns if job.path(sp).exists() else None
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
                             clip.start, getattr(clip, "peak", None), clip.end, voice)
    out = f"clips/{clip.clip_id}/reframe.json"
    job.save_model(out, Reframe(formats=formats))
    return {"outputs": [out]}
