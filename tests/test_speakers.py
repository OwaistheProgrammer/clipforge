"""M18 speakers: voices matched to faces, reframe follows the voice."""

import numpy as np
import pytest

from clipforge.config import load_settings
from clipforge.models import Face, FaceSample, SpeakerTurn, Tracks
from clipforge.stages import reframe, speakers

C = load_settings(None, None, use_local=False).pipeline
SPK = C["speakers"]
LAY = {**reframe.DEFAULTS, **C["layout"]}


def talk(pattern: str, t0: float = 10.0, split_right_at: int | None = None, bias_right: float = 0.0) -> Tracks:
    """Two people: left x=0.2, right x=0.8; pattern per sample (5 per second): who talks, 'L', 'R' or '-'.
    split_right_at: the tracker starts a new track for the right person there (same place).
    bias_right: the right mouth always moves this much (wind, scarf)."""
    samples = []
    for k, who in enumerate(pattern):
        rid = 2 if split_right_at is not None and k >= split_right_at else 1
        jitter = (k % 3) * 0.5
        samples.append(FaceSample(t=t0 + k / 5, faces=[
            Face(x=0.15, y=0.3, w=0.1, h=0.2, score=0.9, track_id=0, mouth=(7.0 if who == "L" else 0.5) + jitter),
            Face(x=0.75, y=0.3, w=0.1, h=0.2, score=0.9, track_id=rid,
                 mouth=bias_right + (7.0 if who == "R" else 0.5) + jitter)]))
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=samples)


def turns_of(pattern: str, voices: dict[str, int], t0: float = 10.0) -> list[tuple[float, float, int]]:
    """Runs of the same talker as diarization turns (source time)."""
    out, k = [], 0
    while k < len(pattern):
        j = k
        while j < len(pattern) and pattern[j] == pattern[k]:
            j += 1
        if pattern[k] in voices:
            out.append((t0 + k / 5, t0 + (j - 1) / 5, voices[pattern[k]]))
        k = j
    return out


PAT = "L" * 20 + "R" * 20 + "L" * 15 + "R" * 25


def test_voices_are_matched_to_places_despite_split_tracks_and_bias():
    tr = talk(PAT, split_right_at=50, bias_right=6.0)
    got = speakers.match(turns_of(PAT, {"L": 0, "R": 1}), tr, SPK)
    assert got == {0: pytest.approx(0.2, abs=0.01), 1: pytest.approx(0.8, abs=0.01)}
    # a voice that never lines up with a mouth gets no face
    assert speakers.match([(10.0, 26.0, 5)], tr, SPK) == {}


def test_turn_check_drops_a_turn_where_another_mouth_talks():
    tr = talk(PAT)
    turns = [SpeakerTurn(start=a, end=b, voice=v, face_x=0.2 if v == 0 else 0.8)
             for a, b, v in turns_of(PAT, {"L": 0, "R": 1})]
    turns[1] = turns[1].model_copy(update={"face_x": 0.2})       # the voice model joined R into L's voice here
    out = speakers.check_turns(turns, tr, SPK)
    assert [t.face_x for t in out] == [0.2, None, 0.2, 0.8]


def test_one_person_and_missing_models(tmp_path):
    one = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0,
                 samples=[FaceSample(t=i / 5, faces=[Face(x=0.4, y=0.3, w=0.2, h=0.3, score=0.9, track_id=0, mouth=1)])
                          for i in range(30)])
    assert speakers.plan(one, 0, 6, tmp_path / "a.wav", C).note == "one person"
    p = {**C, "speakers": {**SPK, "seg_model": str(tmp_path / "nope.onnx")}}
    assert speakers.plan(talk(PAT), 10, 26, tmp_path / "a.wav", p).note.startswith("models missing")
    assert speakers.plan(talk(PAT), 10, 26, tmp_path / "a.wav", {**C, "speakers": {"enabled": False}}).note == "off"


def test_reframe_follows_the_voice_where_the_mouth_is_unclear():
    # mouths say nothing (both move the same), the voice knows: L until 4 s, then R
    tr = talk("-" * 40)
    voice = [SpeakerTurn(start=10.0, end=14.0, voice=0, face_x=0.2), SpeakerTurn(start=14.2, end=18.0, voice=1, face_x=0.8)]
    assert reframe.speaker_points(tr, 10.0, LAY) is None                 # mouth only: nobody to follow
    pts = reframe.speaker_points(tr, 10.0, LAY, voice)
    assert pts[0][1] == pytest.approx(0.2) and pts[-1][1] == pytest.approx(0.8)
    assert 3.6 <= next(t for t, x in pts if x > 0.5) <= 4.0             # cuts just before the turn starts
    assert reframe.speaker_points(tr, 10.0, {**LAY, "speaker_voice": False}, voice) is None


def test_unmatched_voice_and_silence_keep_the_crop():
    # R's mouth moves while an unknown voice talks (e.g. someone off screen): the crop stays on L
    tr = talk("L" * 15 + "R" * 15)
    voice = [SpeakerTurn(start=10.0, end=12.8, voice=0, face_x=0.2), SpeakerTurn(start=13.0, end=16.0, voice=2),
             SpeakerTurn(start=1.0, end=2.0, voice=1, face_x=0.8)]
    pts = reframe.speaker_points(tr, 10.0, LAY, voice)
    assert pts is None or all(x < 0.5 for _, x in pts)
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=LAY, clip_start=10.0, clip_end=16.0,
                      voice=voice)
    assert all(k.cx < 0.5 for k in fp.keyframes)


def test_auto_takes_a_speaker_crop_instead_of_blur():
    three = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=[
        FaceSample(t=i / 5, faces=[Face(x=x, y=0.3, w=0.1, h=0.2, score=0.9, track_id=k) for k, x in enumerate((0.1, 0.45, 0.8))])
        for i in range(50)])
    assert reframe.choose_layout("auto", three, 1920, 1080, 1080, 1920, LAY) == "blur"
    assert reframe.choose_layout("auto", three, 1920, 1080, 1080, 1920, LAY, voiced=0.6) == "crop"
    voice = [SpeakerTurn(start=0.0, end=6.0, voice=0, face_x=0.15)]
    fp = reframe.plan(three, 1920, 1080, 1080, 1920, layout="auto", layout_cfg=LAY, clip_start=0.0, clip_end=10.0,
                      voice=voice)
    assert fp.layout == "face_center"
    assert reframe.voiced_share(voice, 0.0, 10.0) == pytest.approx(0.6)


@pytest.mark.skipif(not speakers.available(C), reason="speaker models not downloaded (clipforge models)")
def test_diarize_runs_on_audio():
    rng = np.random.default_rng(0)
    audio = (0.05 * rng.standard_normal(16000 * 6)).astype(np.float32)   # 6 s of noise: no crash, few or no turns
    turns = speakers.diarize(audio, SPK)
    assert all(0 <= a <= b <= 6.5 for a, b, _ in turns)


def test_close_people_get_a_cut_not_a_pan():
    # two people only 0.2 apart: with known voices the crop cuts within one sample
    rows = []
    for k in range(40):
        rows.append(FaceSample(t=k / 5, faces=[Face(x=0.3, y=0.3, w=0.1, h=0.2, score=0.9, track_id=0, mouth=1.0),
                                              Face(x=0.5, y=0.3, w=0.1, h=0.2, score=0.9, track_id=1, mouth=1.0)]))
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=rows)
    voice = [SpeakerTurn(start=0.0, end=3.8, voice=0, face_x=0.35), SpeakerTurn(start=4.0, end=8.0, voice=1, face_x=0.55)]
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=LAY, clip_start=0.0, clip_end=8.0,
                      voice=voice)
    xs = [(k.t, k.cx) for k in fp.keyframes]
    left = max(t for t, x in xs if x < 0.4)
    right = min(t for t, x in xs if x > 0.5)
    assert right - left <= 0.25 and 3.6 <= right <= 4.0


def test_mouth_motion_ignores_small_shifts_but_sees_change():
    from clipforge.stages.track import mouth_motion
    rng = np.random.default_rng(1)
    prev = (rng.random((120, 160)) * 255).astype(np.uint8)
    box = (60, 60, 100, 80)
    shifted = np.roll(prev, (2, 3), axis=(0, 1))                    # head/camera moved a little, mouth still
    talking = prev.copy()
    talking[66:76, 70:90] = 255 - talking[66:76, 70:90]             # the mouth opens
    assert mouth_motion(shifted, prev, box) < 1.0
    assert mouth_motion(talking, prev, box) > 20.0


def test_joined_voice_gets_the_clearly_talking_face_per_turn():
    pat = "L" * 20 + "R" * 20
    tr = talk(pat)
    turns = [SpeakerTurn(start=10.0, end=13.8, voice=0), SpeakerTurn(start=14.0, end=17.8, voice=0)]
    out = speakers.check_turns(turns, tr, SPK)
    assert [t.face_x for t in out] == [pytest.approx(0.2, abs=0.01), pytest.approx(0.8, abs=0.01)]


def test_big_head_move_is_no_talking():
    from clipforge.stages.track import mouth_motion
    rng = np.random.default_rng(2)
    prev = (rng.random((160, 200)) * 255).astype(np.uint8)
    box = (60, 60, 100, 80)
    moved = np.roll(prev, (0, 25), axis=1)                          # head turned 25 px, mouth still
    assert mouth_motion(moved, prev, box) > 20.0                     # around the old place only: looks like talking
    assert mouth_motion(moved, prev, box, box=(85, 60, 125, 80)) < 1.0


@pytest.mark.skipif(not speakers.available(C), reason="speaker models not downloaded (clipforge models)")
def test_diarization_error_does_not_stop_the_clip(tmp_path):
    out = speakers.plan(talk(PAT), 10, 26, tmp_path / "missing.wav", C)
    assert out.turns == [] and out.note.startswith("failed")
