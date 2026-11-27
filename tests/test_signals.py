"""Signals (heatmap) and how select uses them."""

from clipforge.models import Candidate, HeatPoint, Segment, Word
from clipforge.stages import select, signals

CFG = {"weight": 0.4, "neutral": 30, "fill_peaks": 1, "fill_llm_score": 60, "hot_share": 0.1, "warm_share": 0.25}


def segs_every(step: float, total: float) -> list[Segment]:
    out, t, i = [], 0.0, 0
    while t < total:
        out.append(Segment(id=i, start=t, end=t + step - 0.2, text=f"sentence {i}.",
                           words=[Word(w=f"w{i}", start=t, end=t + 0.5)]))
        t += step
        i += 1
    return out


def test_heat_per_second_flattens_the_start():
    heat = [HeatPoint(start=0, end=10, value=1.0), HeatPoint(start=10, end=100, value=0.2)]
    s = signals.heat_per_second(heat, 100, ignore_first_s=10)
    assert len(s) == 100 and s[0] == 0.2 and s[50] == 0.2


def test_block_marks_hot_and_warm():
    blocks = segs_every(10, 200)              # 20 blocks
    series = [0.1] * 200
    series[100:110] = [1.0] * 10              # block 10 is the peak
    series[50:60] = [0.5] * 10
    marks = signals.block_marks(blocks, series, 0.05, 0.10)
    assert marks[10] == "HOT" and marks[5] == "WARM" and len(marks) == 2


def test_signal_score_range():
    series = [0.1] * 300
    series[100:140] = [1.0] * 40
    assert signals.signal_score(series, 100, 140) == 100
    assert signals.signal_score(series, 200, 240) == 0


def test_peaks_do_not_overlap():
    series = [0.0] * 300
    series[50:90] = [1.0] * 40
    series[200:240] = [0.8] * 40
    p = signals.peaks(series, 40, 3)
    assert p[0] == (50.0, 90.0) and p[1] == (200.0, 240.0)


def test_apply_signals_mixes_score_and_fills_missed_peak():
    segs = segs_every(5, 300)
    series = [0.1] * 300
    series[200:240] = [1.0] * 40              # peak the LLM missed
    llm_pick = Candidate(id="", start_seg=2, end_seg=7, title="t", reason="r", score=80, start=10, end=39.8,
                         llm_score=80)
    out, added = select.apply_signals([llm_pick], segs, series, CFG, 20, 60)
    assert added == 1
    first = next(c for c in out if c.llm_score == 80)
    assert first.signal_score == 0 and first.score == 68   # 80 + 0.4 * (0 - 30)
    filled = next(c for c in out if c.llm_score is None)
    assert filled.start <= 200 and filled.end >= 220 and filled.score >= 70


def test_heatmap_wins_over_laughter_and_laughter_counts_without_heatmap():
    from clipforge.models import Candidates, Signals, Transcript
    from clipforge.stages import boundaries

    segs = segs_every(5, 300)
    tr = Transcript(language="en", model="test", engine="test", device="CPU", segments=segs)
    pick = Candidate(id="cand_01", start_seg=2, end_seg=7, title="t", reason="r", score=80, start=10, end=39.8,
                     llm_score=80)
    cands = Candidates(prompt_version="test", model="test", candidates=[pick])
    laugh, heat = [0.0] * 300, [0.1] * 300
    laugh[100:140] = [1.0] * 40
    heat[200:240] = [1.0] * 40
    weights = {"heat": 1.0, "laugh": 1.0}
    pipe = {"signals": {**CFG, "weight_no_heat": 1.2, "events_with_heat": False, "weights": weights},
            "clips": {"min_s": 20, "max_s": 60}}
    with_heat, _ = boundaries.scored_moments(cands, tr, Signals(series={"heat": heat, "laugh": laugh}), pipe)
    added = [c for c in with_heat.candidates if c.llm_score is None]
    assert added and all(c.start >= 150 for c in added)          # filled at the heat peak, not the laugh
    no_heat, _ = boundaries.scored_moments(cands, tr, Signals(series={"laugh": laugh}), pipe)
    first = next(c for c in no_heat.candidates if c.llm_score == 80)
    assert first.score == 44                                       # 80 + 1.2 * (0 - 30)
    assert any(c.llm_score is None and c.start <= 100 <= c.end for c in no_heat.candidates)


def test_marks_appear_in_prompt_lines():
    segs = segs_every(8, 24)
    text = select.format_transcript(segs, compact=True, marks={1: "HOT"})
    assert "[1] (8s) HOT sentence 1." in text and "[0] (8s) sentence 0." in text


def test_audio_events_on_silence_are_low():
    import numpy as np
    import pytest

    from clipforge.config import ROOT

    model = ROOT / "models" / "audio" / "yamnet.tflite"
    if not model.exists():
        pytest.skip("YAMNet model missing")
    ev = signals.audio_events(np.zeros(16000 * 5, dtype=np.float32), model,
                              {"laugh": ["Laughter"], "applause": ["Applause"]})
    assert len(ev["laugh"]) == 5 and max(ev["laugh"]) < 0.1 and max(ev["applause"]) < 0.1
