"""Active speaker detection (stages/asd.py) and its use in the speakers stage."""

import numpy as np
import pytest

from clipforge.config import load_settings
from clipforge.models import Face, FaceSample, Tracks
from clipforge.stages import asd, speakers

from test_speakers import PAT, talk, turns_of

C = load_settings(None, None, use_local=False).pipeline


def test_mouth_picture_is_the_lower_face():
    gray = np.zeros((360, 640), np.uint8)
    gray[200:240, 300:340] = 255                       # bottom half of a face box at (290, 160, 60, 80)
    pic = asd.mouth_picture(gray, (290.0, 160.0, 60.0, 80.0))
    assert pic.shape == (112, 112) and pic.mean() > 100
    assert asd.mouth_picture(gray, (10.0, 10.0, 2.0, 2.0)) is None          # too small: no picture


def test_runs_split_at_cuts_and_gaps_and_keep_only_given_tracks():
    f = lambda tid: Face(x=0.4, y=0.3, w=0.1, h=0.2, score=0.9, track_id=tid)
    ts = [0.0, 0.2, 0.4, 0.6, 1.6, 1.8, 2.0, 2.2]      # gap of 1 s after 0.6
    samples = [FaceSample(t=t, faces=[f(0), f(7)], cut=(t == 2.0)) for t in ts]
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=samples)
    runs = asd._runs(tr, {"max_gap_s": 0.5}, only={0})
    assert [[i for i, _ in r] for r in runs] == [[0, 1, 2, 3], [4, 5], [6, 7]]


def test_asd_scores_decide_the_voice_place_over_mouth_motion(monkeypatch, tmp_path):
    # the mouths say: the left person always talks (a moving mouth while laughing); the talk scores say who
    # really talks. The voices must go to the places of the talk scores.
    tr = talk("L" * len(PAT))
    real = {(i, j): (1.5 if (j == 0) == (who == "L") else -1.5) for i, who in enumerate(PAT) for j in (0, 1)}
    monkeypatch.setattr(asd, "available", lambda p: True)
    monkeypatch.setattr(asd, "talk_scores", lambda *a, **k: real)
    monkeypatch.setattr(speakers, "available", lambda p: True)
    monkeypatch.setattr(speakers, "read_wav_range", lambda *a: np.zeros(16000, np.float32))
    pad = C["speakers"]["pad_s"]
    monkeypatch.setattr(speakers, "diarize", lambda audio, c: [(a - 10 + pad, b - 10 + pad, v)
                                                               for a, b, v in turns_of(PAT, {"L": 0, "R": 1})])
    got = speakers.plan(tr, 10, 26, tmp_path / "a.wav", C, video=(tmp_path / "v.mp4", 0.0, 1920, 1080))
    assert {t.voice: t.face_x for t in got.turns} == {0: pytest.approx(0.2, abs=0.01), 1: pytest.approx(0.8, abs=0.01)}
    # the scores failing is no error: the mouth motion decides as before (here: no clear voice place)
    monkeypatch.setattr(asd, "talk_scores", lambda *a, **k: 1 / 0)
    got = speakers.plan(tr, 10, 26, tmp_path / "a.wav", C, video=(tmp_path / "v.mp4", 0.0, 1920, 1080))
    assert got.turns and all(t.face_x != pytest.approx(0.8, abs=0.01) for t in got.turns)


@pytest.mark.skipif(not asd.available(C), reason="ASD models not downloaded (clipforge models)")
def test_models_score_every_frame():
    rng = np.random.default_rng(0)
    frames = (rng.random((40, 112, 112)) * 255).astype(np.float32)          # 1.6 s of pictures
    feats = asd.mfcc((0.1 * rng.standard_normal(16000 * 2)).astype(np.float32))
    sc = asd.score_run(asd._sessions(asd.cfg(C)), frames, feats, [1.0, 2.0])
    assert sc.shape == (40,) and np.isfinite(sc).all()
