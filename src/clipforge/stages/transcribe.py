"""Transcribe: Whisper with word timestamps, then rebuild sentence/pause units.

Engines: OpenVINO GenAI (GPU first, then CPU) and faster-whisper (CPU) as fallback.
Language is auto-detected; subtitles stay in the spoken language.
"""

from __future__ import annotations

import gc
from pathlib import Path

import numpy as np

from ..config import MODELS_DIR
from ..models import Segment, Transcript, Word
from .audio import load_wav_16k

VERSION = "1"
SR = 16000
_SENT_END = (".", "!", "?", "…", "。", "！", "？")


# --- sentence/pause units ---------------------------------------------------

def build_units(words: list[Word], split_gap_s: float, max_unit_s: float) -> list[Segment]:
    """Group words into units: end on sentence punctuation, long pauses, or when a unit gets too long."""
    units: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur and (w.start - cur[-1].end > split_gap_s or w.start - cur[0].start > max_unit_s):
            units.append(cur)
            cur = []
        cur.append(w)
        if w.w.rstrip("\"')]”»").endswith(_SENT_END):
            units.append(cur)
            cur = []
    if cur:
        units.append(cur)
    return [Segment(id=i, start=u[0].start, end=u[-1].end, text=" ".join(x.w for x in u), words=u)
            for i, u in enumerate(units)]


def _clean_words(raw: list[tuple[str, float, float, float | None]]) -> list[Word]:
    out: list[Word] = []
    last_end = 0.0
    for text, s, e, p in raw:
        t = text.strip()
        if not t:
            continue
        s = max(s, last_end)          # keep times monotonic
        e = max(e, s + 0.01)
        out.append(Word(w=t, start=round(s, 3), end=round(e, 3), p=None if p is None else round(p, 3)))
        last_end = e
    return out


# --- audio chunking for OpenVINO --------------------------------------------

def quiet_cuts(audio: np.ndarray, chunk_s: float, search_s: float) -> list[int]:
    """Sample indices where to cut long audio: the quietest 50 ms frame near each chunk border."""
    n = len(audio)
    hop = SR // 20
    cuts = [0]
    target = chunk_s * SR
    while n - cuts[-1] > target + search_s * SR:
        center = cuts[-1] + int(target)
        lo, hi = max(cuts[-1] + SR, center - int(search_s * SR)), min(n - hop, center + int(search_s * SR))
        frames = audio[lo:hi][: (hi - lo) // hop * hop].reshape(-1, hop)
        rms = np.sqrt((frames ** 2).mean(axis=1))
        cuts.append(lo + int(rms.argmin()) * hop + hop // 2)
    cuts.append(n)
    return cuts


def _lang_code(token: str | None) -> str | None:
    if not token:
        return None
    return token.strip("<|>") or None


def transcribe_openvino(audio: np.ndarray, model: str, device: str, chunk_s: float, search_s: float,
                        log=print) -> tuple[list[Word], str | None]:
    import openvino_genai as ov_genai

    model_dir = MODELS_DIR / "ov" / model
    if not model_dir.exists():
        raise FileNotFoundError(f"OpenVINO model missing: {model_dir}")
    pipe = ov_genai.WhisperPipeline(str(model_dir), device, word_timestamps=True)
    raw: list[tuple[str, float, float, float | None]] = []
    language: str | None = None
    cuts = quiet_cuts(audio, chunk_s, search_s)
    try:
        for i in range(len(cuts) - 1):
            a, b = cuts[i], cuts[i + 1]
            offset = a / SR
            kwargs = dict(return_timestamps=True, word_timestamps=True, task="transcribe")
            if language:
                kwargs["language"] = f"<|{language}|>"
            res = pipe.generate(audio[a:b].tolist(), **kwargs)
            if language is None:
                language = _lang_code(getattr(res, "language", None))
            for w in res.words or []:
                raw.append((w.word, offset + w.start_ts, offset + w.end_ts, None))
            log(f"          chunk {i + 1}/{len(cuts) - 1} ({b / SR / 60:.1f} min)")
    finally:
        del pipe
        gc.collect()
    return _clean_words(raw), language


def transcribe_faster_whisper(audio: np.ndarray, model: str, compute_type: str = "int8",
                              beam_size: int = 5, vad_filter: bool = True) -> tuple[list[Word], str | None]:
    from faster_whisper import WhisperModel

    wm = WhisperModel(model, device="cpu", compute_type=compute_type)
    try:
        segments, info = wm.transcribe(audio, beam_size=beam_size, vad_filter=vad_filter,
                                       word_timestamps=True, task="transcribe")
        raw = [(w.word, w.start, w.end, w.probability) for seg in segments for w in (seg.words or [])]
    finally:
        del wm
        gc.collect()
    return _clean_words(raw), info.language


def run(job, profile: dict, devices: dict, pipeline: dict, log=print) -> dict:
    cfg = profile["transcribe"]
    seg_cfg = pipeline["segments"]
    tr_cfg = pipeline["transcribe"]
    audio = load_wav_16k(job.path("audio.wav"))
    warnings: list[str] = []
    words: list[Word] | None = None
    language = None
    engine, model, device = cfg["engine"], cfg["model"], cfg.get("device", "CPU")

    if engine == "openvino":
        order = [device] + [d for d in devices["stages"]["transcribe"] if d != device]
        for dev in order:
            try:
                words, language = transcribe_openvino(audio, model, dev, tr_cfg["chunk_minutes"] * 60,
                                                      tr_cfg["cut_search_s"], log)
                device = dev
                break
            except Exception as e:  # noqa: BLE001 - any engine error means: try the next device
                warnings.append(f"openvino on {dev} failed: {str(e)[:200]}")
        if words is None:
            engine, model, device = "faster-whisper", "large-v3-turbo", "CPU"
            warnings.append("falling back to faster-whisper large-v3-turbo on CPU")

    if words is None:
        words, language = transcribe_faster_whisper(
            audio, model, cfg.get("compute_type", "int8"), cfg.get("beam_size", 5), cfg.get("vad_filter", True))
        device = "CPU"

    if not words:
        raise RuntimeError("no speech found in the audio")
    segs = build_units(words, seg_cfg["split_gap_s"], seg_cfg["max_unit_s"])
    job.save_model("transcript.json", Transcript(language=language, model=model, engine=engine,
                                                 device=device, segments=segs))
    return {"outputs": ["transcript.json"], "device": device, "warnings": warnings}


def write_srt_full(transcript: Transcript, path: Path) -> None:
    """Debug helper: whole transcript as SRT (source time)."""
    from .captions import srt_time

    lines = []
    for i, s in enumerate(transcript.segments, 1):
        lines += [str(i), f"{srt_time(s.start)} --> {srt_time(s.end)}", s.text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
