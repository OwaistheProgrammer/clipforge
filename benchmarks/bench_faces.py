"""Benchmark face detection on frames sampled from a video.

Compares MediaPipe (CPU) with YuNet run through OpenVINO on CPU, GPU and NPU.
Frames are decoded once with FFmpeg (720p, 5 fps) so only detection is timed.

Usage:
  uv run python benchmarks/bench_faces.py --video data/bench/k9LRyn0sMGQ.mp4 --yunet models/faces/face_detection_yunet_2023mar.onnx --mediapipe models/faces/blaze_face_short_range.tflite
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import numpy as np

W, H = 1280, 720


def decode_frames(video: Path, start_s: float, seconds: float, fps: int) -> np.ndarray:
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-ss", str(start_s), "-t", str(seconds), "-i", str(video),
        "-vf", f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W, 3)


def bench_mediapipe(frames: np.ndarray, model: Path) -> dict:
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python.vision import FaceDetector, FaceDetectorOptions

    det = FaceDetector.create_from_options(
        FaceDetectorOptions(base_options=BaseOptions(model_asset_path=str(model)), min_detection_confidence=0.5)
    )
    hits = 0
    t0 = time.perf_counter()
    for f in frames:
        res = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(f)))
        hits += bool(res.detections)
    dt = time.perf_counter() - t0
    return {"engine": "mediapipe", "device": "CPU", "ms_per_frame": 1000 * dt / len(frames), "frames_with_face": hits}


def bench_yunet_openvino(frames: np.ndarray, model: Path, device: str) -> dict:
    """Runs the YuNet ONNX graph with OpenVINO. Counts frames with any score > 0.6.

    Decoding YuNet boxes fully is done in the real stage; here we only need
    timing plus a rough hit count to compare against MediaPipe.
    """
    import openvino as ov

    core = ov.Core()
    m = core.read_model(str(model))
    # YuNet needs both sides divisible by 32: pad 720 -> 736 at the bottom.
    ph = (H + 31) // 32 * 32
    frames = np.pad(frames, ((0, 0), (0, ph - H), (0, 0), (0, 0)))
    m.reshape([1, 3, ph, W])
    t0 = time.perf_counter()
    compiled = core.compile_model(m, device)
    compile_s = time.perf_counter() - t0
    req = compiled.create_infer_request()
    score_outputs = [o for o in compiled.outputs if "cls" in o.any_name or "obj" in o.any_name]

    hits = 0
    t1 = time.perf_counter()
    for f in frames:
        blob = f[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32)  # RGB -> BGR, NCHW
        req.infer({0: blob})
        if score_outputs:
            cls = [req.get_tensor(o).data for o in score_outputs if "cls" in o.any_name]
            obj = [req.get_tensor(o).data for o in score_outputs if "obj" in o.any_name]
            best = max(float(np.max(np.sqrt(np.clip(c, 0, 1) * np.clip(o, 0, 1)))) for c, o in zip(cls, obj))
            hits += best > 0.6
    dt = time.perf_counter() - t1
    return {"engine": "yunet-openvino", "device": device, "compile_s": compile_s,
            "ms_per_frame": 1000 * dt / len(frames), "frames_with_face": hits}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--yunet", type=Path, required=True)
    ap.add_argument("--mediapipe", type=Path, required=True)
    ap.add_argument("--start", type=float, default=120)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--fps", type=int, default=5)
    ap.add_argument("--out", type=Path, default=Path("benchmarks/results/faces.json"))
    args = ap.parse_args()

    frames = decode_frames(args.video, args.start, args.seconds, args.fps)
    results = [{"frames": len(frames), "resolution": f"{W}x{H}"}]
    for fn, kw in [(bench_mediapipe, {"model": args.mediapipe})] + [
        (bench_yunet_openvino, {"model": args.yunet, "device": d}) for d in ("CPU", "GPU", "NPU")
    ]:
        try:
            r = fn(frames, **kw)
        except Exception as exc:
            r = {"engine": fn.__name__, "device": kw.get("device", "CPU"), "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(r))
        results.append(r)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
