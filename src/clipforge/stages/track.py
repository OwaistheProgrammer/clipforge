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

VERSION = "1"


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


def detect(video: Path, start: float, end: float, src_w: int, src_h: int, fps: float,
           analysis_h: int, model: Path, score_threshold: float, offset: float = 0.0) -> list[FaceSample]:
    """offset: source time of the file start (mode b section), sample times stay in source time."""
    h = min(analysis_h, src_h) // 2 * 2
    w = int(round(src_w * h / src_h / 2)) * 2
    pw, ph = _ceil32(w), _ceil32(h)
    det = cv2.FaceDetectorYN.create(str(model), "", (pw, ph), score_threshold, 0.3, 5000)
    samples: list[FaceSample] = []
    for t, frame in tools.read_frames(video, start, end - start, fps, w, h, offset):
        padded = cv2.copyMakeBorder(frame, 0, ph - h, 0, pw - w, cv2.BORDER_CONSTANT, value=0)
        _, faces = det.detect(padded)
        out = []
        if faces is not None:
            for row in faces:
                x, y, fw, fh, score = float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[-1])
                out.append(Face(x=max(0.0, x / w), y=max(0.0, y / h), w=fw / w, h=fh / h, score=round(score, 3)))
        samples.append(FaceSample(t=round(t, 3), faces=out))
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
