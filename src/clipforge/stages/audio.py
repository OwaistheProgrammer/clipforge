"""Audio: extract 16 kHz mono WAV for Whisper."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .. import tools
from ..models import SourceInfo

VERSION = "1"


def run(job) -> dict:
    src = job.load_model("source.json", SourceInfo)
    tools.ffmpeg(["-i", src.path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(job.path("audio.wav"))])
    return {"outputs": ["audio.wav"]}


def load_wav_16k(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1:
            raise ValueError("expected 16 kHz mono wav")
        data = wf.readframes(wf.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def read_wav_range(path: Path, start_s: float, dur_s: float) -> np.ndarray:
    """Part of a 16 kHz mono WAV as float32 (does not load the whole file, sources can be hours long)."""
    with wave.open(str(path), "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1:
            raise ValueError("expected 16 kHz mono wav")
        a = max(0, min(wf.getnframes(), int(round(start_s * 16000))))
        wf.setpos(a)
        data = wf.readframes(max(0, int(round(dur_s * 16000))))
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def loudness_per_second(path: Path, chunk_s: int = 600) -> list[float]:
    """RMS level per second of a 16 kHz mono WAV (read in chunks: sources can be hours long)."""
    out: list[float] = []
    with wave.open(str(path), "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1:
            raise ValueError("expected 16 kHz mono wav")
        while True:
            data = wf.readframes(16000 * chunk_s)
            if not data:
                break
            x = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
            n = len(x) // 16000
            if n:
                out += np.sqrt((x[: n * 16000].reshape(n, 16000) ** 2).mean(axis=1)).round(5).tolist()
            if len(x) % 16000:
                rest = x[n * 16000:]
                out.append(round(float(np.sqrt((rest ** 2).mean())), 5))
    return out
