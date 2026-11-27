"""Transcribe: Whisper with word timestamps, then rebuild sentence/pause units.

Engines: OpenVINO GenAI (GPU first, then CPU) and faster-whisper (CPU) as fallback.
Language is auto-detected; subtitles stay in the spoken language.
"""

from __future__ import annotations

import gc
import json
import subprocess
import sys
import tempfile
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


def read_worker_output(lines: list[str]) -> tuple[dict[int, list], str | None, int | None]:
    """Parse the worker's JSON lines -> (words per finished chunk, language, chunk that was running last)."""
    done: dict[int, list] = {}
    language, running = None, None
    for line in lines:
        if not line.strip():
            continue
        rec = json.loads(line)
        if "start" in rec:
            running = rec["start"]
        else:
            done[rec["done"]] = rec["words"]
            language = language or rec.get("language")
            running = None
    return done, language, running


def transcribe_openvino(audio: np.ndarray, model: str, device: str, chunk_s: float, search_s: float,
                        log=print) -> tuple[dict[int, list], str | None, list[tuple[int, int, int]]]:
    """Run OpenVINO Whisper in a worker process. Returns (raw words per chunk, language, crashed chunks).

    Raises when the worker fails before any chunk starts (e.g. the device does not work)."""
    model_dir = MODELS_DIR / "ov" / model
    if not model_dir.exists():
        raise FileNotFoundError(f"OpenVINO model missing: {model_dir}")
    cuts = quiet_cuts(audio, chunk_s, search_s)
    pending = [(i, cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]
    total = len(pending)
    results: dict[int, list] = {}
    crashed: list[tuple[int, int, int]] = []
    language: str | None = None
    worker = Path(__file__).with_name("ov_worker.py")
    with tempfile.TemporaryDirectory(prefix="clipforge_ov_") as td:
        np.save(Path(td) / "audio.npy", audio.astype(np.float32))
        while pending:
            out = Path(td) / "out.jsonl"
            out.unlink(missing_ok=True)
            args = {"audio": str(Path(td) / "audio.npy"), "model_dir": str(model_dir), "device": device,
                    "language": language, "out": str(out), "chunks": pending}
            proc = subprocess.run([sys.executable, str(worker), json.dumps(args)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            done, lang, running = read_worker_output(out.read_text(encoding="utf-8").splitlines()
                                                     if out.exists() else [])
            language = language or lang
            for i in sorted(done):
                results[i] = done[i]
                log(f"          chunk {i + 1}/{total} ({cuts[i + 1] / SR / 60:.1f} min)")
            pending = [c for c in pending if c[0] not in done]
            if proc.returncode == 0:
                break
            if running is None:
                raise RuntimeError(f"OpenVINO worker exit {proc.returncode}: {proc.stderr.strip()[-300:]}")
            bad = next(c for c in pending if c[0] == running)
            crashed.append(bad)
            pending.remove(bad)
            log(f"          chunk {running + 1}/{total} crashed in OpenVINO (exit {proc.returncode}), "
                "will use faster-whisper for it")
    return results, language, crashed


def chunk_words(results: dict[int, list], cuts: dict[int, int]) -> list[tuple[str, float, float, float | None]]:
    """Chunk-relative words -> source-time raw words, in chunk order."""
    raw = []
    for i in sorted(results):
        off = cuts[i] / SR
        raw += [(w[0], off + w[1], off + w[2], w[3] if len(w) > 3 else None) for w in results[i]]
    return raw


def faster_whisper_raw(parts: list[np.ndarray], model: str, compute_type: str = "int8", beam_size: int = 5,
                       vad_filter: bool = True, language: str | None = None) -> tuple[list[list], str | None]:
    """Transcribe audio parts with faster-whisper (CPU), loading the model once. Times are part-relative."""
    from faster_whisper import WhisperModel

    wm = WhisperModel(model, device="cpu", compute_type=compute_type)
    out, lang = [], language
    try:
        for part in parts:
            segments, info = wm.transcribe(part, beam_size=beam_size, vad_filter=vad_filter, language=lang,
                                           word_timestamps=True, task="transcribe")
            out.append([[w.word, w.start, w.end, w.probability] for seg in segments for w in (seg.words or [])])
            lang = lang or info.language
    finally:
        del wm
        gc.collect()
    return out, lang


def run(job, profile: dict, devices: dict, pipeline: dict, log=print) -> dict:
    cfg = profile["transcribe"]
    seg_cfg = pipeline["segments"]
    tr_cfg = pipeline["transcribe"]
    audio = load_wav_16k(job.path("audio.wav"))
    warnings: list[str] = []
    words: list[Word] | None = None
    language = None
    engine, model, device = cfg["engine"], cfg["model"], cfg.get("device", "CPU")

    fw_model = tr_cfg.get("fallback_model", "large-v3-turbo")
    fw_args = dict(compute_type=cfg.get("compute_type", "int8"), beam_size=cfg.get("beam_size", 5),
                   vad_filter=cfg.get("vad_filter", True))
    if engine == "openvino":
        order = [device] + [d for d in devices["stages"]["transcribe"] if d != device]
        for dev in order:
            try:
                results, language, crashed = transcribe_openvino(audio, model, dev, tr_cfg["chunk_minutes"] * 60,
                                                                 tr_cfg["cut_search_s"], log)
            except Exception as e:  # noqa: BLE001 - any engine error means: try the next device
                warnings.append(f"openvino on {dev} failed: {str(e)[:200]}")
                continue
            if crashed:
                fw, language = faster_whisper_raw([audio[a:b] for _, a, b in crashed], fw_model,
                                                  language=language, **fw_args)
                for (i, _, _), part in zip(crashed, fw):
                    results[i] = part
                warnings.append(f"OpenVINO crashed on {len(crashed)} chunk(s), used faster-whisper {fw_model} for them")
            cuts = quiet_cuts(audio, tr_cfg["chunk_minutes"] * 60, tr_cfg["cut_search_s"])
            words = _clean_words(chunk_words(results, dict(enumerate(cuts))))
            device = dev
            break
        if words is None:
            engine, model, device = "faster-whisper", fw_model, "CPU"
            warnings.append(f"falling back to faster-whisper {fw_model} on CPU")

    if words is None:
        fw, language = faster_whisper_raw([audio], model, **fw_args)
        words = _clean_words([tuple(w) for w in fw[0]])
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
