"""Helpers of the ranker study (eval/ranker.py)."""

import sys

import numpy as np

from clipforge.config import ROOT

sys.path.insert(0, str(ROOT / "eval"))
import ranker  # noqa: E402


def test_labels_top_windows_get_highest_relevance():
    y = np.arange(100, dtype=float)
    lab = ranker.labels(y)
    assert lab[-1] == 4 and lab[0] == 0 and (np.diff(lab) >= 0).all()
    assert (lab == 4).sum() == 3


def test_pick_keeps_windows_apart():
    starts = np.arange(0, 400, 5, dtype=float)
    score = -np.abs(starts - 100)              # best around 100 s
    spans = ranker.pick(starts, score)
    assert spans[0] == (100.0, 140.0) and len(spans) == ranker.K
    s = sorted(a for a, _ in spans)
    assert all(b - a >= ranker.W for a, b in zip(s, s[1:]))


def test_window_texts_and_cheap_features():
    segs = [{"start": 0.0, "end": 9.0, "words": [{"w": "Hello", "start": 1.0, "end": 1.5},
                                                  {"w": " why?", "start": 50.0, "end": 50.5}]}]
    starts = np.array([0.0, 45.0])
    assert ranker.window_texts(segs, starts) == ["Hello", "why?"]
    X, names = ranker.cheap_features({"laugh": [0.0] * 100}, segs, 100, starts)
    assert X.shape == (2, len(names)) and X[1, names.index("qmark_max")] == 1


def test_series_from_saved_model():
    import pytest

    from clipforge import ranker as core

    model = ROOT / "models" / "ranker" / "cheap_v1.txt"
    if not model.exists():
        pytest.skip("ranker model not trained")
    n = 600
    laugh = [0.0] * n
    for i in range(300, 330):
        laugh[i] = 0.9
    segs = [{"start": float(t), "end": t + 4.0, "words": [{"w": "word", "start": float(t), "end": t + 0.5}]}
            for t in range(0, n, 5)]
    s = core.series({"laugh": laugh}, segs, n, model, 30)
    assert len(s) == n and 0 <= min(s) and max(s) <= 1 and max(s) > 0.9
    assert core.series({}, segs, 50, model, 30) == []          # too short
