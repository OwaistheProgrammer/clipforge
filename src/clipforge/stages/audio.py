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
