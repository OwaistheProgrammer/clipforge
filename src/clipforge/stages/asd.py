"""Active speaker detection: how much each face on screen is talking, from mouth pictures and sound together.

LR-ASD (three small ONNX models, ~3 MB, from DeepTalk-ASD, `clipforge models`) looks at 25 grey 112x112 mouth
pictures per second and the MFCC of the sound at the same time and gives each frame a score: > 0 = this face
says what we hear, < 0 = silent or someone else talks. The old measure (mouth motion alone, track.mouth_motion)
cannot tell talking from laughing, chewing or a head turn and does not know whose mouth matches the voice.

Faces come from the face tracks (5 per second); between two samples of a track the box is interpolated, a track
is cut into runs at scene cuts and gaps. Result: a score for every face of every sample (None = too short a run).
Settings: [speakers.asd] in config/pipeline.toml. Measured 2026-12-03 on three clips of a talk with 4-6 people:
the same face wins during a voice's turns in 65 % instead of 45 % of the samples, voice turns with a face 31 of 54
instead of 22; ~20 s per 50 s clip (8 threads). The model does not check that sound and mouth are in sync (sound
shifted by 5 s scores the same): it is a learned "this face is talking now" detector, the voice model still says
who is who.
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from .. import tools
from ..config import ROOT
from ..models import Tracks

FPS = 25                 # the model was trained on 25 video frames per second ...
MFCC_PER_FRAME = 4       # ... and 100 MFCC rows per second (10 ms step)
MODELS = ("audio_frontend.onnx", "visual_frontend.onnx", "av_backend.onnx")
_SESS: dict = {}


def cfg(pipeline: dict) -> dict:
    return pipeline.get("speakers", {}).get("asd", {})


def model_dir(c: dict) -> Path:
    p = Path(c.get("model_dir", "models/asd"))
    return p if p.is_absolute() else ROOT / p


def available(pipeline: dict) -> bool:
    c = cfg(pipeline)
    return c.get("enabled", True) and all((model_dir(c) / m).is_file() for m in MODELS)


def _sessions(c: dict):
    import onnxruntime as ort
    key = (str(model_dir(c)), c.get("threads", 8))
    if key not in _SESS:
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = key[1]
        _SESS.clear()
        _SESS[key] = [ort.InferenceSession(str(model_dir(c) / m), opt, providers=["CPUExecutionProvider"])
                      for m in MODELS]
    return _SESS[key]


def mfcc(audio: np.ndarray) -> np.ndarray:
    """13 MFCC per 10 ms of 16 kHz mono float audio (scaled like 16-bit PCM, as the model was trained)."""
    import python_speech_features as psf
    return psf.mfcc(audio * 32768.0, samplerate=16000, winlen=0.025, winstep=0.010, numcep=13).astype(np.float32)


def mouth_picture(gray: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray | None:
    """112x112 grey picture of the lower face: the face box scaled to 224x224, the part around the mouth
    (DeepTalk-ASD without landmarks: centre x, 3/4 down). box: x, y, w, h in pixels."""
    h, w = gray.shape
    x, y, bw, bh = box
    x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
    x1, y1 = min(w, int(round(x + bw))), min(h, int(round(y + bh)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    face = cv2.resize(gray[y0:y1, x0:x1], (224, 224))
    return face[112:224, 56:168]


def score_run(sess, frames: np.ndarray, feats: np.ndarray, windows: list[float]) -> np.ndarray:
    """Per-frame talk scores of one run: frames (T, 112, 112), feats (>= 4T, 13). Like LR-ASD's demo, the run is
    cut into windows of each length in `windows` (seconds) and the scores of all lengths are averaged. The two
    front parts (sound, pictures; the pictures take ~90 % of the time) run once over the whole run, only the
    small back part per window."""
    a_sess, v_sess, b_sess = sess
    n = frames.shape[0]
    feats = feats[:n * MFCC_PER_FRAME]
    if feats.shape[0] < n * MFCC_PER_FRAME:
        feats = np.pad(feats, ((0, n * MFCC_PER_FRAME - feats.shape[0]), (0, 0)), "wrap")
    ae = a_sess.run(None, {"audio_feature": feats[None]})[0]
    ve = v_sess.run(None, {"visual_feature": frames[None]})[0]
    m = min(ae.shape[1], ve.shape[1])
    out = []
    for sec in windows:
        step = max(1, int(round(sec * FPS)))
        sc = []
        for i in range(0, m, step):
            sc.extend(b_sess.run(None, {"audio_embed": ae[:, i:i + step], "visual_embed": ve[:, i:i + step]})[0]
                      .reshape(-1).tolist())
        sc = np.array(sc[:n], dtype=np.float32)
        out.append(np.pad(sc, (0, n - len(sc)), "edge") if len(sc) < n else sc)
    return np.mean(out, axis=0)


def _runs(tracks: Tracks, c: dict, only: set[int] | None = None) -> list[list[tuple[int, int]]]:
    """Per track (only: these track ids): runs of (sample index, face index) without a scene cut or a gap
    longer than max_gap_s."""
    by_track: dict[int, list[tuple[int, int]]] = {}
    for i, s in enumerate(tracks.samples):
        for j, f in enumerate(s.faces):
            if only is None or f.track_id in only:
                by_track.setdefault(f.track_id, []).append((i, j))
    gap = c.get("max_gap_s", 0.5)
    out = []
    for items in by_track.values():
        run = [items[0]]
        for (i, j) in items[1:]:
            prev = run[-1][0]
            cut = any(tracks.samples[k].cut for k in range(prev + 1, i + 1))
            if cut or tracks.samples[i].t - tracks.samples[prev].t > gap:
                out.append(run)
                run = []
            run.append((i, j))
        out.append(run)
    return [r for r in out if len(r) >= 2]


def talk_scores(video: Path, offset: float, start: float, end: float, src_w: int, src_h: int,
                tracks: Tracks, audio: np.ndarray, audio_start: float, pipeline: dict,
                only: set[int] | None = None) -> dict[tuple[int, int], float]:
    """Talk score for (sample index, face index) of tracks (only: of these track ids, e.g. the faces at the
    places of people; tiny faces in the background cost time and say nothing). audio: 16 kHz mono float from
    audio_start (source time) and at least to end. video/offset: as sources.source_for gives them."""
    c = cfg(pipeline)
    runs = _runs(tracks, c, only)
    if not runs:
        return {}
    h = min(c.get("analysis_height", 720), src_h) // 2 * 2
    w = int(round(src_w * h / src_h / 2)) * 2
    S = tracks.samples
    # per run: frame times (25 fps) from its first to its last sample and the interpolated box at each
    plan = []
    for run in runs:
        t0, t1 = S[run[0][0]].t, S[run[-1][0]].t
        times = np.arange(math.ceil((t0 - start) * FPS), math.floor((t1 - start) * FPS) + 1) / FPS + start
        ts = np.array([S[i].t for i, _ in run])
        boxes = np.array([[S[i].faces[j].x * w, S[i].faces[j].y * h, S[i].faces[j].w * w, S[i].faces[j].h * h]
                          for i, j in run])
        interp = np.stack([np.interp(times, ts, boxes[:, k]) for k in range(4)], axis=1) if len(times) else []
        plan.append({"run": run, "times": times, "boxes": interp, "pics": [None] * len(times)})
    # one pass over the video: cut each run's mouth pictures from the frames it covers
    frame_at = {}
    for p, item in enumerate(plan):
        for k, t in enumerate(item["times"]):
            frame_at.setdefault(int(round((t - start) * FPS)), []).append((p, k))
    for t, frame in tools.read_frames(video, start, end - start, FPS, w, h, offset):
        idx = int(round((t - start) * FPS))
        if idx not in frame_at:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        for p, k in frame_at[idx]:
            plan[p]["pics"][k] = mouth_picture(gray, tuple(plan[p]["boxes"][k]))
    sess = _sessions(c)
    windows = c.get("windows_s", [1.0, 2.0])
    out: dict[tuple[int, int], float] = {}
    half = c.get("sample_window_s", 0.2) / 2
    for item in plan:
        ok = [k for k, pic in enumerate(item["pics"]) if pic is not None]
        if len(ok) < c.get("min_frames", 8):
            continue
        pics = [item["pics"][k] if item["pics"][k] is not None else item["pics"][ok[0]] for k in range(len(item["pics"]))]
        times = item["times"]
        a0 = int(round((times[0] - audio_start) * 16000))
        a1 = int(round((times[-1] + 1 / FPS - audio_start) * 16000))
        if a0 < 0 or a1 > len(audio):
            continue
        sc = score_run(sess, np.array(pics, dtype=np.float32), mfcc(audio[a0:a1]), windows)
        for i, j in item["run"]:
            near = np.abs(times - S[i].t) <= half + 1e-6
            if near.any():
                out[(i, j)] = round(float(sc[near].mean()), 3)
    return out
