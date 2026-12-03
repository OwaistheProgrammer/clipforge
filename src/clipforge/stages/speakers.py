"""Speakers (M18): who talks when, from the voice, matched to the faces on screen.

Only for clips with two or more people (faces). sherpa-onnx runs pyannote segmentation 3.0 + a WeSpeaker voice
model (both ONNX on the CPU, ~8 s per minute of audio with 8 threads, models from `clipforge models`). The voice
clusters are matched to face tracks by how much each face talks: the face that talks most while a voice talks (and
less while the others talk) is that voice. "Talks" is the active speaker score of stages/asd.py (mouth pictures and
sound, 2026-12-03), else the mouth motion of the face tracks. Reframe then follows the voice instead of guessing
from the mouth alone.

Output clips/<id>/speakers.json: turns in source time with the face track, or an empty list and a note.
Settings: [speakers] in config/pipeline.toml. No models, or off: reframe works as before (mouth motion only).
"""

from __future__ import annotations

import statistics
from pathlib import Path

from ..config import ROOT
from ..models import ProbeInfo, SpeakerTurn, Speakers, Tracks
from . import asd
from .audio import read_wav_range

VERSION = "2"
SEG_MODEL = "models/speakers/pyannote-segmentation-3.0.onnx"
EMB_MODEL = "models/speakers/wespeaker_en_voxceleb_resnet34_LM.onnx"
_ENGINE: dict = {}       # one loaded diarizer per settings (loading takes ~1 s)


def cfg(pipeline: dict) -> dict:
    return pipeline.get("speakers", {})


def _file(c: dict, key: str, default: str) -> Path:
    p = Path(c.get(key, default))
    return p if p.is_absolute() else ROOT / p


def available(pipeline: dict) -> bool:
    c = cfg(pipeline)
    return _file(c, "seg_model", SEG_MODEL).is_file() and _file(c, "emb_model", EMB_MODEL).is_file()


def places(tracks: Tracks, c: dict) -> list[dict]:
    """Places in the picture with a person: reframe.spots (the tracker often splits one person into several
    tracks, a place joins them), seen in at least min_place_share of the frames and not tiny next to the biggest
    place (a crowd in the background is no speaker). Each: cx, ids (track ids there), share."""
    from .reframe import spots
    found = [sp | {"ids": {f.track_id for f in sp["faces"]}, "area": sp["w"] * sp["h"]}
             for sp in spots(tracks, c.get("place_dx", 0.08), 0.25)]
    top = max((sp["area"] for sp in found), default=0.0)
    return [sp for sp in found if sp["share"] >= c.get("min_place_share", 0.2)
            and sp["area"] >= c.get("min_place_area", 0.2) * top]


def _engine(c: dict):
    import sherpa_onnx as so            # only here: the rest of ClipForge works without it

    key = (str(_file(c, "seg_model", SEG_MODEL)), str(_file(c, "emb_model", EMB_MODEL)),
           c.get("threads", 8), c.get("threshold", 0.35), c.get("min_on_s", 0.3), c.get("min_off_s", 0.5))
    if key not in _ENGINE:
        conf = so.OfflineSpeakerDiarizationConfig(
            segmentation=so.OfflineSpeakerSegmentationModelConfig(
                pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=key[0]), num_threads=key[2]),
            embedding=so.SpeakerEmbeddingExtractorConfig(model=key[1], num_threads=key[2]),
            clustering=so.FastClusteringConfig(num_clusters=-1, threshold=key[3]),
            min_duration_on=key[4], min_duration_off=key[5])
        if not conf.validate():
            raise ValueError("speaker models are broken: run uv run clipforge models")
        _ENGINE.clear()
        _ENGINE[key] = so.OfflineSpeakerDiarization(conf)
    return _ENGINE[key]


def diarize(audio, c: dict) -> list[tuple[float, float, int]]:
    """(start, end, voice) in seconds from the start of the audio (16 kHz mono float32)."""
    segs = _engine(c).process(audio).sort_by_start_time()
    return [(round(s.start, 3), round(s.end, 3), int(s.speaker)) for s in segs]


def match(turns: list[tuple[float, float, int]], tracks: Tracks, c: dict) -> dict[int, float]:
    """Voice -> place of its face (centre x). For each voice and place: mean mouth motion while that voice talks
    minus while the other voices talk, divided by the spread of that place's mouth motion (some mouths always
    move: wind, chewing, a bad angle). A voice gets the place with the largest margin (>= min_margin); several
    voices may share a place (the voice model sometimes splits one person). Turns and samples: source time."""
    voices = sorted({v for _, _, v in turns})
    spots_ = places(tracks, c)
    if not voices or len(spots_) < 2:
        return {}

    def voice_at(t: float) -> int | None:
        hit = [(b - a, v) for a, b, v in turns if a <= t <= b]
        return max(hit)[1] if hit else None
    during: dict[tuple[int | None, int], list[float]] = {}
    for s in tracks.samples:
        v = voice_at(s.t)
        for f in s.faces:
            if f.mouth is None:
                continue
            for k, sp in enumerate(spots_):
                if f.track_id in sp["ids"]:
                    during.setdefault((v, k), []).append(f.mouth)
    out = {}
    need = c.get("min_samples", 4)
    for v in voices:
        best, gain = None, c.get("min_margin", 0.5)
        for k, sp in enumerate(spots_):
            mine = during.get((v, k), [])
            rest = [m for (w, j), ms in during.items() if j == k and w is not None and w != v for m in ms]
            every = [m for (w, j), ms in during.items() if j == k for m in ms]
            if len(mine) < need or not rest:
                continue
            g = (statistics.mean(mine) - statistics.mean(rest)) / (statistics.pstdev(every) or 1.0)
            if g >= gain:
                best, gain = round(sp["cx"], 4), g
        if best is not None:
            out[v] = best
    return out



def check_turns(turns: list[SpeakerTurn], tracks: Tracks, c: dict) -> list[SpeakerTurn]:
    """Per turn: does the matched face's mouth really move more than the others' (each against its own usual
    motion)? Cuts bring new people to the same place and the voice model can join two people's voices, so a
    voice's place is only trusted where the mouths agree. A turn without a trusted place gets the face whose
    mouth clearly moves most in it (pick_*), else face_x = None (the crop stays)."""
    spots_ = places(tracks, c)
    series: dict[int, list[tuple[float, float]]] = {}
    for s in tracks.samples:
        for f in s.faces:
            if f.mouth is None:
                continue
            for k, sp in enumerate(spots_):
                if f.track_id in sp["ids"]:
                    series.setdefault(k, []).append((s.t, f.mouth))
    usual = {k: (statistics.median(m for _, m in v), statistics.pstdev([m for _, m in v]) or 1.0)
             for k, v in series.items() if len(v) >= 2}
    need = c.get("turn_min_samples", 2)
    out = []
    for t in turns:
        z = {}
        for k, (med, sd) in usual.items():
            ms = [m for tt, m in series[k] if t.start <= tt <= t.end]
            if len(ms) >= need:
                z[k] = (statistics.median(ms) - med) / sd       # median: single spikes (a head turn) are no speech
        mine = [k for k in z if abs(spots_[k]["cx"] - (t.face_x or -9)) < 1e-3]
        if t.face_x is not None and mine and any(z[j] > z[mine[0]] + c.get("turn_margin", 0.0) for j in z if j != mine[0]):
            t = t.model_copy(update={"face_x": None})
        if t.face_x is None and len(z) >= 2 and t.end - t.start >= c.get("pick_min_s", 1.0):
            # no (trusted) place for this voice, e.g. two similar voices joined: one mouth clearly moves most
            best, second = sorted(z.values(), reverse=True)[:2]
            if best >= c.get("pick_min_z", 0.3) and best - second >= c.get("pick_margin", 0.5):
                k = max(z, key=z.get)
                t = t.model_copy(update={"face_x": round(spots_[k]["cx"], 4)})
        out.append(t)
    return out


def with_talk(tracks: Tracks, scores: dict[tuple[int, int], float]) -> Tracks:
    """A copy of tracks whose mouth values are the active speaker scores (None where a face has none), so match()
    and check_turns() work on them unchanged (both compare a face only with its own usual values)."""
    out = tracks.model_copy(deep=True)
    for i, s in enumerate(out.samples):
        for j, f in enumerate(s.faces):
            f.mouth = scores.get((i, j))
    return out


def plan(tracks: Tracks, clip_start: float, clip_end: float, audio_path: Path, pipeline: dict,
         video: tuple | None = None) -> Speakers:
    """video: (file, offset, width, height) of the source for the active speaker scores (None: mouth motion)."""
    c = cfg(pipeline)
    if not c.get("enabled", True):
        return Speakers(note="off")
    if len(places(tracks, c)) < 2:
        return Speakers(note="one person")
    if not available(pipeline):
        return Speakers(note="models missing (uv run clipforge models)")
    pad = c.get("pad_s", 2.0)                          # a little context helps the voice model at the edges
    a = max(0.0, clip_start - pad)
    try:
        audio = read_wav_range(audio_path, a, clip_end + pad - a)
        found = diarize(audio, c)
    except Exception as e:      # noqa: BLE001  optional helper: without it reframe uses the mouths
        return Speakers(note=f"failed: {type(e).__name__}: {str(e)[:150]}")
    raw = [(round(s + a, 3), round(e + a, 3), v) for s, e, v in found]
    raw = [(max(s, clip_start), min(e, clip_end), v) for s, e, v in raw if e > clip_start and s < clip_end]
    if video and asd.available(pipeline):
        try:
            only = set().union(*(p["ids"] for p in places(tracks, c)))
            scores = asd.talk_scores(video[0], video[1], clip_start, clip_end, video[2], video[3], tracks, audio, a,
                                     pipeline, only)
            if scores:
                tracks = with_talk(tracks, scores)
        except Exception:     # noqa: BLE001  optional: without the scores the mouth motion decides as before
            pass
    faces = match(raw, tracks, c)
    turns = check_turns([SpeakerTurn(start=s, end=e, voice=v, face_x=faces.get(v)) for s, e, v in raw], tracks, c)
    return Speakers(turns=turns, voices=len({v for *_, v in raw}),
                    note=None if faces else "no voice matches a face")


def run(job, clip, pipeline: dict) -> dict:
    from .. import sources
    tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
    out = f"clips/{clip.clip_id}/speakers.json"
    video = None
    if asd.available(pipeline):
        probe = job.load_model("probe.json", ProbeInfo)
        path, offset = sources.source_for(job, clip.start, clip.end)
        video = (path, offset, probe.width, probe.height)
    job.save_model(out, plan(tracks, clip.start, clip.end, job.path("audio.wav"), pipeline, video))
    return {"outputs": [out]}
