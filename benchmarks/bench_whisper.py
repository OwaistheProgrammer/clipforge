"""Benchmark one Whisper configuration and write the result as JSON.

Usage:
  uv run python benchmarks/bench_whisper.py --engine fw --model large-v3-turbo --device CPU --audio data/bench/audio_5min.wav --out benchmarks/results/x.json
  uv run python benchmarks/bench_whisper.py --engine ov --model models/ov/whisper-small-int8-ov --device GPU ...

Each run is a separate process so peak RAM is measured cleanly.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import wave
from pathlib import Path

import numpy as np
import psutil


class PeakRss:
    """Samples the resident memory of this process in a background thread."""

    def __init__(self, interval_s: float = 0.2) -> None:
        self.peak = 0
        self._stop = threading.Event()
        self._proc = psutil.Process()
        self._thread = threading.Thread(target=self._run, args=(interval_s,), daemon=True)

    def _run(self, interval_s: float) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, self._proc.memory_info().rss)
            time.sleep(interval_s)

    def __enter__(self) -> "PeakRss":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()


def load_wav_16k_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("expected 16 kHz mono 16-bit wav")
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def run_faster_whisper(model: str, device: str, audio: Path, language: str) -> dict:
    from faster_whisper import WhisperModel

    t0 = time.perf_counter()
    wm = WhisperModel(model, device=device.lower(), compute_type="int8")
    load_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    # Pass samples instead of a path: avoids faster-whisper's PyAV decoder
    # (incompatible with the installed PyAV version) and matches the pipeline,
    # which always extracts a 16 kHz wav with FFmpeg first.
    samples = load_wav_16k_mono(audio)
    segments, info = wm.transcribe(
        samples, language=language, word_timestamps=True, vad_filter=True, beam_size=5
    )
    words, texts = [], []
    for seg in segments:  # generator: decoding happens while iterating
        texts.append(seg.text.strip())
        for w in seg.words or []:
            words.append({"w": w.word.strip(), "start": round(w.start, 2), "end": round(w.end, 2)})
    run_s = time.perf_counter() - t1
    return {"load_s": load_s, "run_s": run_s, "text": " ".join(texts), "words": words}


def run_openvino(model_dir: str, device: str, audio: Path, language: str, word_ts: bool = True, beams: int = 1) -> dict:
    import openvino_genai as ov_genai

    t0 = time.perf_counter()
    # word_timestamps must be enabled at compile time (decomposes cross-attention).
    if word_ts:
        try:
            pipe = ov_genai.WhisperPipeline(model_dir, device, word_timestamps=True)
        except Exception as exc:
            print(f"compile with word_timestamps failed ({exc}); compiling without")
            pipe = ov_genai.WhisperPipeline(model_dir, device)
            word_ts = False
    else:
        pipe = ov_genai.WhisperPipeline(model_dir, device)
    load_s = time.perf_counter() - t0
    print(f"compiled on {device} in {load_s:.1f}s", flush=True)

    raw = load_wav_16k_mono(audio).tolist()
    t1 = time.perf_counter()
    kwargs = {"language": f"<|{language}|>", "task": "transcribe", "return_timestamps": True}
    if beams > 1:
        kwargs["num_beams"] = beams
    if word_ts:
        try:
            result = pipe.generate(raw, word_timestamps=True, **kwargs)
        except Exception as exc:  # devices without word timestamps
            print(f"word_timestamps failed ({exc}); retrying without")
            result = pipe.generate(raw, **kwargs)
            word_ts = False
    else:
        result = pipe.generate(raw, **kwargs)
    run_s = time.perf_counter() - t1

    words = []
    for w in getattr(result, "words", None) or []:
        words.append({"w": w.word.strip(), "start": round(w.start_ts, 2), "end": round(w.end_ts, 2)})
    text = result.texts[0] if getattr(result, "texts", None) else str(result)
    return {"load_s": load_s, "run_s": run_s, "text": text.strip(), "words": words, "word_ts_requested": word_ts}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["fw", "ov"], required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--device", default="CPU")
    ap.add_argument("--audio", type=Path, required=True)
    ap.add_argument("--language", default="en")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--no-word-ts", action="store_true", help="OpenVINO: skip word timestamps")
    ap.add_argument("--beams", type=int, default=1, help="OpenVINO: beam search width (1 = greedy)")
    args = ap.parse_args()

    with wave.open(str(args.audio), "rb") as wf:
        audio_s = wf.getnframes() / wf.getframerate()

    result: dict = {"engine": args.engine, "model": args.model, "device": args.device, "audio_s": audio_s}
    try:
        with PeakRss() as mem:
            if args.engine == "fw":
                result.update(run_faster_whisper(args.model, args.device, args.audio, args.language))
            else:
                result.update(run_openvino(args.model, args.device, args.audio, args.language,
                                           not args.no_word_ts, args.beams))
                result["beams"] = args.beams
        result["peak_rss_mb"] = round(mem.peak / 2**20)
        result["rtf"] = round(result["run_s"] / audio_s, 3)  # < 1 means faster than real time
        result["ok"] = True
    except Exception as exc:
        result.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {k: result.get(k) for k in ("engine", "model", "device", "ok", "load_s", "run_s", "rtf", "peak_rss_mb", "error")}
    summary["n_words"] = len(result.get("words", []))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
