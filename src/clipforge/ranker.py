"""Trained moment ranker: LightGBM on simple per-window features (sound events, words, pauses, ...).

Trained with eval/ranker.py on YouTube "most replayed" heatmaps of 150 videos (not the golden set).
Gives a per-second series (0-1) that the signals stage stores as "ranker".
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

W, STEP = 40, 5                       # window length and step (seconds), same as in training
EVENTS = ("laugh", "applause", "shout", "music")


def roll(x: np.ndarray, w: int) -> np.ndarray:
    """Centred moving mean."""
    k = np.ones(w) / w
    return np.convolve(np.pad(x, (w // 2, w - 1 - w // 2), mode="edge"), k, mode="valid")


def window_starts(n_sec: int, ignore_first_s: float) -> np.ndarray:
    return np.arange(ignore_first_s, max(ignore_first_s + 1, n_sec - W), STEP).astype(np.float32)


def cheap_features(sig: dict, segments: list[dict], n: int, starts: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Feature matrix (windows x features). sig: per-second sound events, segments: transcript as dicts."""
    f = {}
    for k in EVENTS:
        a = np.zeros(n)
        v = np.array(sig.get(k, []), float)[:n]
        a[:len(v)] = v
        f[k] = a
    words, cover, qm, ex, conf, cconf, sst = (np.zeros(n) for _ in range(7))
    for s in segments:
        sst[min(n - 1, int(s["start"]))] += 1
        for w in s.get("words") or []:
            i = min(n - 1, max(0, int(w["start"])))
            t = w["w"].strip()
            words[i] += 1
            qm[i] += t.endswith(("?", "？"))
            ex[i] += t.endswith(("!", "！"))
            if w.get("p") is not None:
                conf[i] += w["p"]
                cconf[i] += 1
            for sec in range(int(w["start"]), min(n, int(w["end"]) + 1)):
                cover[sec] += max(0.0, min(w["end"], sec + 1) - max(w["start"], sec))
    f["words"], f["pause"], f["qmark"], f["excl"], f["sent_start"] = words, 1 - np.clip(cover, 0, 1), qm, ex, sst
    f["lowconf"] = np.where(cconf > 0, 1 - conf / np.maximum(cconf, 1), 0.0)
    X, names = [], []
    mid = np.minimum(n - 1, (starts + W // 2).astype(int))
    for k, arr in f.items():
        m40, m120, m10 = roll(arr, W), roll(arr, 120), roll(arr, 10)
        X += [m40[mid], m40[mid] - m120[mid], m10[np.minimum(n - 1, (starts + W).astype(int))],
              np.array([arr[int(s):int(s) + W].max() for s in starts])]
        names += [k, f"{k}_rel", f"{k}_after", f"{k}_max"]
    seg_st = np.array([s["start"] for s in segments]) if segments else np.array([0.0])
    X.append(np.array([np.abs(seg_st - s).min() for s in starts]))
    pos = (starts + W / 2) / n
    X += [pos, pos ** 2]
    names += ["dist_sent", "pos", "pos2"]
    return np.stack(X, 1).astype(np.float32), names


def znorm(X: np.ndarray) -> np.ndarray:
    """Per-video normalisation (the model ranks windows inside one video)."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    return (X - mu) / sd


def series(sig: dict, segments: list[dict], duration_s: float, model_path: Path,
           ignore_first_s: float) -> list[float]:
    """Per-second ranker score 0-1: squared rank of the window centred on that second (peaks stand out,
    a typical second is about 0.25). Empty if the audio is too short."""
    import lightgbm as lgb

    n = int(duration_s)
    starts = window_starts(n, ignore_first_s)
    if n < W + ignore_first_s or len(starts) < 3:
        return []
    X, _ = cheap_features(sig, segments, n, starts)
    score = lgb.Booster(model_file=str(model_path)).predict(znorm(X))
    rank = np.argsort(np.argsort(score)) / max(1, len(score) - 1)
    out = np.zeros(n)
    half = STEP // 2
    for s, r in zip(starts.astype(int), rank):
        c = s + W // 2
        out[max(0, c - half):c + STEP - half] = r ** 2
    return [round(float(x), 4) for x in out]
