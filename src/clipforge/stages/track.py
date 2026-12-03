"""Track: detect faces in a clip window (YuNet via OpenCV) and link them into tracks.

M1 runs YuNet on the CPU through OpenCV for simplicity. NPU/GPU via OpenVINO
(faster per BENCHMARKS.md) comes in a later milestone.

Linking (VERSION 5, ByteTrack-like): each sample, all live tracks and all faces are paired at once (Hungarian
method) by the distance of the face to where the track is expected (last place + speed), measured in face
sizes, plus size change and look (colour histogram of the face). Faces with a low detector score only
continue a track, they never start one. A scene cut (the whole picture changes) stops the speed guess; a
track then only continues with a face at the same place that looks the same. The old greedy overlap (IoU)
linking split small, slightly shaking faces into hundreds of tracks (2026-12-03: 91 tracks per clip).
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2

from .. import sources, tools
from ..config import ROOT
from ..models import Face, FaceSample, ProbeInfo, Tracks

VERSION = "6"


def _ceil32(x: int) -> int:
    return int(math.ceil(x / 32) * 32)


def iou(a: Face, b: Face) -> float:
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def _pair_cost(tr: dict, f: Face, t: float, epoch: int, cfg: dict, look) -> float | None:
    """Cost of continuing track tr with face f at time t (lower = better), None when it cannot be the same
    face: too far from where the track should be, size changed too much, or (after a cut) a different look."""
    g, dt = tr["face"], t - tr["t"]
    same_shot = tr["epoch"] == epoch
    lead = min(dt, cfg.get("predict_max_s", 0.6)) if same_shot else 0.0
    px = g.x + g.w / 2 + tr["vx"] * lead
    py = g.y + g.h / 2 + tr["vy"] * lead
    sw, sh = (g.w + f.w) / 2, (g.h + f.h) / 2
    fx, fy = f.x + f.w / 2, f.y + f.h / 2
    # from the expected place (moving face) or the last place (shaking face, whose "speed" is only noise)
    d = min(math.hypot((fx - px) / sw, (fy - py) / sh),
            math.hypot((fx - g.x - g.w / 2) / sw, (fy - g.y - g.h / 2) / sh))
    allowed = cfg.get("match_dist", 1.5) + (cfg.get("match_dist_per_s", 1.0) * dt if same_shot else 0.0)
    ratio = max(f.w / g.w, g.w / f.w) if f.w > 0 and g.w > 0 else 99.0
    if d > allowed or ratio > cfg.get("max_size_ratio", 1.6):
        return None
    cost = d / allowed + 0.5 * math.log(ratio)
    if look is not None and tr["look"] is not None:
        diff = float(cv2.compareHist(tr["look"], look, cv2.HISTCMP_BHATTACHARYYA))
        if not same_shot and diff > cfg.get("look_max", 0.5):
            return None
        cost += diff
    return cost


def link_faces(samples: list[FaceSample], cfg: dict, looks: list[list] | None = None) -> int | None:
    """Link the faces of all samples into tracks (sets face.track_id in place, drops low-score faces that
    continue no track) and return the dominant track id: largest sum of face area over time (the big face that
    is on screen most of the time). looks: per sample, per face a colour histogram (or None), from detect()."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    high = cfg.get("score_threshold", 0.6)
    max_gap = cfg.get("max_gap_s", 2.0)
    tracks: dict[int, dict] = {}
    weight: dict[int, float] = {}
    next_id, epoch = 0, 0
    for i, s in enumerate(samples):
        epoch += 1 if s.cut else 0
        sl = looks[i] if looks else [None] * len(s.faces)
        live = [tid for tid, tr in tracks.items() if s.t - tr["t"] <= max_gap]
        order = [j for j in range(len(s.faces)) if s.faces[j].score >= high]
        low = [j for j in range(len(s.faces)) if s.faces[j].score < high]
        taken: dict[int, int] = {}                      # face index -> track id
        for group in (order, low):                      # ByteTrack: sure faces first, then the unsure ones
            free = [tid for tid in live if tid not in taken.values()]
            if not group or not free:
                continue
            cost = np.full((len(free), len(group)), 1e6)
            for a, tid in enumerate(free):
                for b, j in enumerate(group):
                    c = _pair_cost(tracks[tid], s.faces[j], s.t, epoch, cfg, sl[j])
                    if c is not None:
                        cost[a, b] = c
            for a, b in zip(*linear_sum_assignment(cost)):
                if cost[a, b] < 1e6:
                    taken[group[b]] = free[a]
        keep = []
        for j, f in enumerate(s.faces):
            tid = taken.get(j)
            if tid is None:
                if f.score < high:                      # an unsure face starts no track
                    continue
                tid, next_id = next_id, next_id + 1
                tracks[tid] = {"t": s.t, "face": f, "vx": 0.0, "vy": 0.0, "look": sl[j], "epoch": epoch}
            else:
                tr = tracks[tid]
                dt = s.t - tr["t"]
                if tr["epoch"] == epoch and dt > 0:    # speed: smoothed change of the centre per second
                    g = tr["face"]
                    tr["vx"] = 0.5 * tr["vx"] + 0.5 * ((f.x + f.w / 2) - (g.x + g.w / 2)) / dt
                    tr["vy"] = 0.5 * tr["vy"] + 0.5 * ((f.y + f.h / 2) - (g.y + g.h / 2)) / dt
                else:
                    tr["vx"] = tr["vy"] = 0.0
                if sl[j] is not None:
                    tr["look"] = sl[j] if tr["look"] is None else cv2.addWeighted(tr["look"], 0.7, sl[j], 0.3, 0)
                tr.update(t=s.t, face=f, epoch=epoch)
            f.track_id = tid
            weight[tid] = weight.get(tid, 0.0) + f.w * f.h
            keep.append(f)
        if len(keep) != len(s.faces):
            s.faces[:] = keep
    return max(weight, key=weight.get) if weight else None


def face_look(hsv, x0: int, y0: int, x1: int, y1: int):
    """Colour histogram (hue x saturation) of a face box, normalised; None when the box is empty."""
    patch = hsv[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
    if patch.size == 0:
        return None
    hist = cv2.calcHist([patch], [0, 1], None, [16, 8], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).astype("float32")


def frame_look(hsv):
    """Colour histogram of the whole (small) picture, for cut detection."""
    hist = cv2.calcHist([hsv], [0, 1], None, [32, 16], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).astype("float32")


def mouth_box(row, w: int, h: int) -> tuple[int, int, int, int] | None:
    """Pixel box around the mouth from YuNet landmarks (mouth corners = values 10-13), None when too small."""
    rx, ry, lx, ly = float(row[10]), float(row[11]), float(row[12]), float(row[13])
    span = math.hypot(lx - rx, ly - ry)
    if span < 4:
        return None
    cx, cy = (rx + lx) / 2, (ry + ly) / 2
    bw, bh = span * 1.6, max(span * 0.9, float(row[3]) * 0.22)
    x0, y0 = int(max(0, cx - bw / 2)), int(max(0, cy - bh / 2))
    x1, y1 = int(min(w, cx + bw / 2)), int(min(h, cy + bh / 2))
    return (x0, y0, x1, y1) if x1 - x0 >= 4 and y1 - y0 >= 4 else None


def mouth_motion(gray, prev_gray, prev_box, pad: float = 0.25, box=None) -> float:
    """How much the mouth changed since the previous sample: the previous mouth patch is searched near its old
    place and near the new mouth box (box, from the current landmarks) in the new picture (template matching);
    the remaining difference (RMS grey) is the motion. The search removes jitter of the landmarks and head or
    camera moves, so a still mouth gives ~0 and a talking one a clear value (M18: the old "mouth minus eyes"
    measure failed with glasses, hair and scarves)."""
    import numpy as np
    x0, y0, x1, y1 = prev_box
    tpl = prev_gray[y0:y1, x0:x1].astype("float32")
    p = max(2, int((x1 - x0) * pad))
    h, w = gray.shape[:2]
    best = None
    for bx0, by0, bx1, by1 in [prev_box] + ([box] if box else []):
        cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2          # same size as the template, centred on this box
        ax0, ay0 = cx - (x1 - x0) // 2 - p, cy - (y1 - y0) // 2 - p
        area = gray[max(0, ay0):min(h, ay0 + (y1 - y0) + 2 * p), max(0, ax0):min(w, ax0 + (x1 - x0) + 2 * p)]
        if tpl.size == 0 or area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
            continue
        res = float(cv2.matchTemplate(area.astype("float32"), tpl, cv2.TM_SQDIFF).min())
        best = res if best is None else min(best, res)
    return 0.0 if best is None else float(np.sqrt(max(best, 0.0) / tpl.size))


def detect(video: Path, start: float, end: float, src_w: int, src_h: int, fps: float,
           analysis_h: int, model: Path, score_threshold: float, offset: float = 0.0,
           cut_threshold: float = 0.0, looks: list | None = None) -> list[FaceSample]:
    """offset: source time of the file start (mode b section), sample times stay in source time.
    score_threshold: lowest detector score kept (the linking decides what the unsure faces are good for).
    cut_threshold > 0: mark a sample as a scene cut when its colour histogram differs this much (Bhattacharyya
    0-1) from the previous one. looks: a list that gets, per sample, the colour histogram of each face."""
    h = min(analysis_h, src_h) // 2 * 2
    w = int(round(src_w * h / src_h / 2)) * 2
    pw, ph = _ceil32(w), _ceil32(h)
    det = cv2.FaceDetectorYN.create(str(model), "", (pw, ph), score_threshold, 0.3, 5000)
    samples: list[FaceSample] = []
    prev_gray, prev = None, []          # prev: (face, mouth box) of the last sample
    prev_look = None
    for t, frame in tools.read_frames(video, start, end - start, fps, w, h, offset):
        padded = cv2.copyMakeBorder(frame, 0, ph - h, 0, pw - w, cv2.BORDER_CONSTANT, value=0)
        _, faces = det.detect(padded)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        whole = frame_look(cv2.resize(hsv, (160, max(2, 160 * h // w)), interpolation=cv2.INTER_AREA))
        change = 0.0 if prev_look is None else float(cv2.compareHist(prev_look, whole, cv2.HISTCMP_BHATTACHARYYA))
        cut = bool(cut_threshold and change > cut_threshold)
        prev_look = whole
        out, now, sl = [], [], []
        if faces is not None:
            for row in faces:
                x, y, fw, fh, score = float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[-1])
                face = Face(x=max(0.0, x / w), y=max(0.0, y / h), w=fw / w, h=fh / h, score=round(score, 3))
                box = mouth_box(row, w, h)
                match = max(prev, key=lambda q: iou(face, q[0]), default=None)
                if box and match and match[1] and iou(face, match[0]) >= 0.3:
                    face.mouth = round(mouth_motion(gray, prev_gray, match[1], box=box), 2)
                out.append(face)
                now.append((face, box))
                sl.append(face_look(hsv, int(x), int(y), int(x + fw), int(y + fh)))
        samples.append(FaceSample(t=round(t, 3), faces=out, cut=cut, change=round(change, 3)))
        if looks is not None:
            looks.append(sl)
        prev_gray, prev = gray, now
    return samples


def run(job, clip, settings) -> dict:
    video, offset = sources.source_for(job, clip.start, clip.end)
    probe = job.load_model("probe.json", ProbeInfo)
    fc = settings.pipeline["faces"]
    fps = settings.profile["faces"]["sample_fps"]
    if not (ROOT / fc["model"]).is_file():
        raise FileNotFoundError(f"face model missing ({fc['model']}). Get it with: uv run clipforge models")
    looks: list = []
    lowest = min(fc["score_threshold"], fc.get("low_score", fc["score_threshold"]))
    samples = detect(video, clip.start, clip.end, probe.width, probe.height, fps,
                     fc["analysis_height"], ROOT / fc["model"], lowest, offset,
                     fc.get("cut_threshold", 0.0), looks)
    dominant = link_faces(samples, fc, looks)
    name = f"clips/{clip.clip_id}/tracks.json"
    job.save_model(name, Tracks(sample_fps=fps, analysis_height=fc["analysis_height"],
                                dominant_track_id=dominant, samples=samples))
    hits = sum(1 for s in samples if s.faces)
    warn = [] if hits else [f"{clip.clip_id}: no face found, using center crop"]
    return {"outputs": [name], "device": "CPU", "warnings": warn}
