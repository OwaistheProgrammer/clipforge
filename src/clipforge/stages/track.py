"""Track: detect faces in a clip window (YuNet via OpenCV) and link them into tracks.

M1 runs YuNet on the CPU through OpenCV for simplicity. NPU/GPU via OpenVINO
(faster per BENCHMARKS.md) comes in a later milestone.
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2

from .. import sources, tools
from ..config import ROOT
from ..models import Face, FaceSample, ProbeInfo, Tracks

VERSION = "2"


def _ceil32(x: int) -> int:
    return int(math.ceil(x / 32) * 32)


def iou(a: Face, b: Face) -> float:
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def link_tracks(samples: list[FaceSample], iou_match: float, max_gap_s: float) -> int | None:
    """Greedy IoU tracking. Sets face.track_id in place; returns the dominant track id.

    Dominant = largest sum of face area over time (big face that is on screen most of the time).
    """
    last: dict[int, tuple[float, Face]] = {}  # track_id -> (t, face)
    weight: dict[int, float] = {}
    next_id = 0
    for s in samples:
        used: set[int] = set()
        for f in sorted(s.faces, key=lambda f: f.w * f.h, reverse=True):
            best, best_iou = None, iou_match
            for tid, (t, g) in last.items():
                if tid in used or s.t - t > max_gap_s:
                    continue
                v = iou(f, g)
                if v >= best_iou:
                    best, best_iou = tid, v
            if best is None:
                best, next_id = next_id, next_id + 1
            f.track_id = best
            used.add(best)
            last[best] = (s.t, f)
            weight[best] = weight.get(best, 0.0) + f.w * f.h
    return max(weight, key=weight.get) if weight else None


MOUTH_SIZE = (32, 16)     # mouth patches are compared at this size (w, h)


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


def _patch(gray, box):
    x0, y0, x1, y1 = box
    return cv2.resize(gray[y0:y1, x0:x1], MOUTH_SIZE, interpolation=cv2.INTER_AREA).astype("float32")


def upper_box(row, w: int, h: int) -> tuple[int, int, int, int] | None:
    """Eyes and forehead: moves with the head and the camera, but not when the person talks."""
    x, y, fw, fh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
    x0, y0, x1, y1 = int(max(0, x + fw * 0.15)), int(max(0, y + fh * 0.1)), int(min(w, x + fw * 0.85)), int(min(h, y + fh * 0.45))
    return (x0, y0, x1, y1) if x1 - x0 >= 4 and y1 - y0 >= 4 else None


def mouth_motion(gray, prev_gray, box, prev_box, upper, prev_upper) -> float:
    """Mouth change of one person between two samples minus the change of their upper face
    (camera shake, head turns and light changes move both, talking moves only the mouth).
    Boxes of the previous sample come from the same person, so a moving camera does not count."""
    import numpy as np
    m = float(np.abs(_patch(gray, box) - _patch(prev_gray, prev_box)).mean())
    if upper and prev_upper:
        m -= float(np.abs(_patch(gray, upper) - _patch(prev_gray, prev_upper)).mean())
    return max(0.0, m)


def detect(video: Path, start: float, end: float, src_w: int, src_h: int, fps: float,
           analysis_h: int, model: Path, score_threshold: float, offset: float = 0.0) -> list[FaceSample]:
    """offset: source time of the file start (mode b section), sample times stay in source time."""
    h = min(analysis_h, src_h) // 2 * 2
    w = int(round(src_w * h / src_h / 2)) * 2
    pw, ph = _ceil32(w), _ceil32(h)
    det = cv2.FaceDetectorYN.create(str(model), "", (pw, ph), score_threshold, 0.3, 5000)
    samples: list[FaceSample] = []
    prev_gray, prev = None, []          # prev: (face, mouth box, upper box) of the last sample
    for t, frame in tools.read_frames(video, start, end - start, fps, w, h, offset):
        padded = cv2.copyMakeBorder(frame, 0, ph - h, 0, pw - w, cv2.BORDER_CONSTANT, value=0)
        _, faces = det.detect(padded)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        out, now = [], []
        if faces is not None:
            for row in faces:
                x, y, fw, fh, score = float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[-1])
                face = Face(x=max(0.0, x / w), y=max(0.0, y / h), w=fw / w, h=fh / h, score=round(score, 3))
                box, up = mouth_box(row, w, h), upper_box(row, w, h)
                match = max(prev, key=lambda q: iou(face, q[0]), default=None)
                if box and match and match[1] and iou(face, match[0]) >= 0.3:
                    face.mouth = round(mouth_motion(gray, prev_gray, box, match[1], up, match[2]), 2)
                out.append(face)
                now.append((face, box, up))
        samples.append(FaceSample(t=round(t, 3), faces=out))
        prev_gray, prev = gray, now
    return samples


def run(job, clip, settings) -> dict:
    video, offset = sources.source_for(job, clip.start, clip.end)
    probe = job.load_model("probe.json", ProbeInfo)
    fc = settings.pipeline["faces"]
    fps = settings.profile["faces"]["sample_fps"]
    if not (ROOT / fc["model"]).is_file():
        raise FileNotFoundError(f"face model missing ({fc['model']}). Get it with: uv run clipforge models")
    samples = detect(video, clip.start, clip.end, probe.width, probe.height, fps,
                     fc["analysis_height"], ROOT / fc["model"], fc["score_threshold"], offset)
    dominant = link_tracks(samples, fc["iou_match"], fc["max_gap_s"])
    name = f"clips/{clip.clip_id}/tracks.json"
    job.save_model(name, Tracks(sample_fps=fps, analysis_height=fc["analysis_height"],
                                dominant_track_id=dominant, samples=samples))
    hits = sum(1 for s in samples if s.faces)
    warn = [] if hits else [f"{clip.clip_id}: no face found, using center crop"]
    return {"outputs": [name], "device": "CPU", "warnings": warn}
