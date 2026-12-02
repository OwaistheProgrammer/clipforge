"""Signals: per-second hints where the interesting moments are.

  heat - YouTube "most replayed" (0-1), only for YouTube sources with a heatmap
  laugh, applause, shout, music - sound events from YAMNet (Google, 521 classes, 4 MB), 0-1
  ranker - trained model (src/clipforge/ranker.py) on sound events and transcript, 0-1

The select stage shows them to the LLM as marks on the transcript blocks (HOT / WARM)
and mixes them into the score. All weights live in config/pipeline.toml [signals].
"""

from __future__ import annotations

import math
import statistics
import zipfile
from pathlib import Path

import numpy as np

from ..config import ROOT
from ..models import HeatPoint, ProbeInfo, Segment, Signals, SourceInfo

VERSION = "5"


def heat_per_second(heat: list[HeatPoint], duration_s: float, ignore_first_s: float) -> list[float]:
    """Heatmap points -> one value per second. The first seconds (everyone watches the start)
    get the median so they do not look like a highlight."""
    n = max(1, math.ceil(duration_s))
    out = [0.0] * n
    for h in heat:
        for i in range(max(0, int(h.start)), min(n, math.ceil(h.end))):
            out[i] = h.value
    if heat:
        med = statistics.median(out)
        for i in range(min(n, int(ignore_first_s))):
            out[i] = min(out[i], med)
    return out


def mean_in(series: list[float], start: float, end: float, step_s: float = 1.0) -> float:
    a, b = int(start / step_s), max(int(start / step_s) + 1, math.ceil(end / step_s))
    part = series[a:b]
    return sum(part) / len(part) if part else 0.0


def block_marks(blocks: list[Segment], series: list[float], hot_share: float, warm_share: float) -> dict[int, str]:
    """Block id -> "HOT" / "WARM" for the blocks with the highest mean signal."""
    if not series or not blocks or max(series) <= 0:
        return {}
    ranked = sorted(blocks, key=lambda b: mean_in(series, b.start, b.end), reverse=True)
    n_hot = max(1, round(len(blocks) * hot_share))
    n_warm = max(n_hot, round(len(blocks) * warm_share))
    return {b.id: ("HOT" if i < n_hot else "WARM") for i, b in enumerate(ranked[:n_warm])}


def window_best(series: list[float], window_s: int) -> float:
    if len(series) <= window_s:
        return sum(series) / max(1, len(series))
    s = sum(series[:window_s])
    best = s
    for i in range(window_s, len(series)):
        s += series[i] - series[i - window_s]
        best = max(best, s)
    return best / window_s


def signal_score(series: list[float], start: float, end: float, window_s: int = 40) -> int:
    """0-100: 0 = typical (median) part of the video, 100 = as good as the best window."""
    if not series or max(series) <= 0:
        return 0
    med = statistics.median(series)
    top = window_best(series, window_s)
    if top <= med:
        return 0
    v = (mean_in(series, start, end) - med) / (top - med)
    return int(round(100 * min(1.0, max(0.0, v))))


def peaks(series: list[float], window_s: int, n: int) -> list[tuple[float, float]]:
    """Top n non-overlapping windows of window_s seconds by mean signal."""
    if not series or max(series) <= 0:
        return []
    sums = [0.0]
    for v in series:
        sums.append(sums[-1] + v)
    w = min(window_s, len(series))
    scores = [(sums[i + w] - sums[i]) / w for i in range(len(series) - w + 1)]
    out: list[tuple[float, float]] = []
    taken = [False] * len(scores)
    for _ in range(n):
        best = max((i for i in range(len(scores)) if not taken[i]), key=lambda i: scores[i], default=None)
        if best is None:
            break
        out.append((float(best), float(best + w)))
        for i in range(max(0, best - w + 1), min(len(scores), best + w)):
            taken[i] = True
    return out


def combined(series: dict[str, list[float]], weights: dict[str, float]) -> list[float]:
    """Weighted sum of the signals, each scaled so its 99th percentile is 1. Empty when nothing counts."""
    used = {k: v for k, v in series.items() if weights.get(k, 0) > 0 and v and max(v) > 0}
    if not used:
        return []
    n = max(len(v) for v in used.values())
    out = [0.0] * n
    for k, v in used.items():
        top = sorted(v)[min(len(v) - 1, int(len(v) * 0.99))] or max(v)
        for i, x in enumerate(v):
            out[i] += weights[k] * min(1.0, x / top)
    return out


def yamnet_labels(model_path: Path) -> list[str]:
    """The class names are stored inside the .tflite file (it is also a zip)."""
    with zipfile.ZipFile(model_path) as z:
        return z.read("yamnet_label_list.txt").decode("utf-8").splitlines()


def audio_events(audio: np.ndarray, model_path: Path, groups: dict[str, list[str]], sr: int = 16000) -> dict[str, list[float]]:
    """YAMNet (OpenVINO, CPU) every 0.5 s on 0.975 s windows -> per second: max probability per group."""
    import openvino as ov

    labels = yamnet_labels(model_path)
    idx = {name: [labels.index(c) for c in classes if c in labels] for name, classes in groups.items()}
    model = ov.Core().compile_model(str(model_path), "CPU")
    win, hop = 15600, sr // 2
    n_s = max(1, math.ceil(len(audio) / sr))
    out = {name: [0.0] * n_s for name in groups}
    padded = np.concatenate([audio.astype(np.float32), np.zeros(win, dtype=np.float32)])
    for start in range(0, len(audio), hop):
        probs = next(iter(model([padded[start:start + win]]).values())).ravel()
        for second in {start // sr, min(n_s - 1, (start + win // 2) // sr)}:
            for name, ids in idx.items():
                if ids:
                    out[name][second] = max(out[name][second], float(probs[ids].max()))
    return {k: [round(v, 3) for v in vals] for k, vals in out.items()}


def reaction_series(audio: np.ndarray, sr: int = 16000, ahead_s: int = 2, before_s: int = 16,
                    peak: float = 3.0) -> list[float]:
    """Sudden loud reactions (ported from AutoClip, no ML): per second, loudness of the next ahead_s seconds
    against the median of the before_s seconds before. 0 = normal, 1 = at least `peak` times louder."""
    n = len(audio) // sr
    if n < 2:
        return []
    rms = np.sqrt(np.mean(audio[: n * sr].astype(np.float32).reshape(n, sr) ** 2, axis=1))
    out = []
    for t in range(n):
        before = rms[max(0, t - before_s):t]
        base = float(np.median(before)) if len(before) else float(rms[t])
        score = float(np.mean(rms[t:t + ahead_s])) / (0.003 + base)
        out.append(round(min(1.0, max(0.0, (score - 1.0) / (peak - 1.0))), 3))
    return out


def motion_series(video: Path, duration_s: float, fps: float = 2.0, width: int = 64, height: int = 36) -> list[float]:
    """M21: how much the picture changes per second (mean grey difference of frames 1/fps apart, tiny picture).
    Game action (explosions, chases, fast turns) is lots of change; menus and lobbies little. Scene cuts are one
    spike each. Decodes the whole video once at a low fps (about 1-2 min per hour of 1080p)."""
    from .. import tools

    out = [0.0] * max(1, int(math.ceil(duration_s)))
    prev = None
    for t, frame in tools.read_frames(video, 0.0, duration_s + 1.0, fps, width, height):
        g = frame.mean(axis=2)
        if prev is not None:
            i = int(t)
            if 0 <= i < len(out):
                out[i] = max(out[i], float(np.abs(g - prev).mean()))
        prev = g
    return [round(v, 3) for v in out]


def twitch_signals(job, pipeline: dict, duration_s: float, log=print) -> tuple[dict[str, list[float]], list[str]]:
    """M15: chat spikes and viewer clips of a Twitch VOD. The raw data is kept in twitch.json (no second fetch)."""
    import json

    import httpx

    from .. import twitch
    from ..models import SourceInfo

    tc = pipeline.get("twitch", {})
    if not tc.get("enabled", True) or not job.path("source.json").exists():
        return {}, []
    src = job.load_model("source.json", SourceInfo)
    vid = twitch.vod_id(src.url or src.original, src.video_id if "twitch" in (src.original or "") else None)
    if not vid:
        return {}, []
    raw_key = {"vod": vid, "step": tc.get("chat_step_s", 20), "chat": tc.get("chat", True), "clips": tc.get("clips", True)}
    cache = job.path("twitch.json")
    raw = None
    if cache.exists():
        try:
            raw = json.loads(cache.read_text(encoding="utf-8"))
            raw = raw if raw.get("key") == raw_key else None
        except ValueError:
            raw = None
    warnings = []
    if raw is None:
        raw = {"key": raw_key, "rates": [], "clips": []}
        with httpx.Client(timeout=tc.get("timeout_s", 20)) as client:
            if tc.get("chat", True):
                log(f"          Twitch chat of VOD {vid} (every {raw_key['step']} s)")
                raw["rates"] = twitch.chat_rates(vid, duration_s, raw_key["step"], tc.get("workers", 6), client=client)
                expected = max(1, int(duration_s // raw_key["step"]))
                if len(raw["rates"]) < expected * 0.5:
                    warnings.append(f"Twitch chat: only {len(raw['rates'])} of {expected} samples loaded")
            if tc.get("clips", True):
                try:
                    raw["clips"] = twitch.vod_clips(vid, tc.get("clip_pages", 20), client=client)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    warnings.append(f"Twitch clips not loaded: {str(e)[:120]}")
        if raw["rates"] or raw["clips"]:
            cache.write_text(json.dumps(raw), encoding="utf-8")
    out = {}
    if raw["rates"]:
        out["chat"] = twitch.chat_series([tuple(r) for r in raw["rates"]], duration_s, tc.get("chat_delay_s", 6.0),
                                         tc.get("baseline_s", 1800.0), tc.get("chat_peak", 3.0))
        skip = min(int(tc.get("chat_ignore_first_s", 0)), len(out["chat"]))   # stream start: everyone says hi
        out["chat"][:skip] = [0.0] * skip
    if raw["clips"]:
        out["clips"] = twitch.clip_series(raw["clips"], duration_s)
    if not out:
        warnings.append("Twitch: no chat and no clips found for this VOD")
    return out, warnings


def run(job, pipeline: dict, log=print) -> dict:
    cfg = pipeline["signals"]
    probe = job.load_model("probe.json", ProbeInfo)
    series: dict[str, list[float]] = {}
    warnings: list[str] = []
    if cfg["use_heatmap"] and probe.heatmap:
        series["heat"] = heat_per_second(probe.heatmap, probe.duration_s, cfg["heat_ignore_first_s"])
    tw, tw_warn = twitch_signals(job, pipeline, probe.duration_s, log)
    series.update(tw)
    warnings += tw_warn
    if cfg.get("audio_events"):
        model_path = ROOT / cfg["event_model"]
        if model_path.exists():
            from .audio import load_wav_16k

            wav = load_wav_16k(job.path("audio.wav"))
            series.update(audio_events(wav, model_path, cfg["event_classes"]))
        else:
            warnings.append(f"sound event model missing ({model_path}), laughter/applause not detected")
    if cfg.get("reaction", True):     # loud reactions (shouting, cheering, sudden noise)
        from .audio import load_wav_16k

        series["reaction"] = reaction_series(load_wav_16k(job.path("audio.wav")), peak=cfg.get("reaction_peak", 3.0))
    if cfg.get("motion"):             # M21 gameplay: action in the picture (needs the full video: not in mode b)
        src = job.load_model("source.json", SourceInfo)
        if src.mode != "b" and probe.has_video:
            series["motion"] = motion_series(Path(src.path), probe.duration_s, cfg.get("motion_fps", 2))
        else:
            warnings.append("no motion signal: only the sound was downloaded (mode b)")
    model = ROOT / cfg["ranker_model"] if cfg.get("ranker_model") else None
    if model and model.exists() and job.path("transcript.json").exists():
        import json

        from .. import ranker

        segs = json.loads(job.path("transcript.json").read_text(encoding="utf-8"))["segments"]
        r = ranker.series(series, segs, probe.duration_s, model, cfg["ranker_ignore_first_s"])
        if r:
            series["ranker"] = r
    elif model and cfg.get("weights", {}).get("ranker", 0) > 0:      # only worth a warning when it counts
        warnings.append(f"ranker model missing ({model}), train it with eval/ranker.py train --save")
    job.save_model("signals.json", Signals(series=series))
    return {"outputs": ["signals.json"], "device": "CPU", "warnings": warnings}
