"""M19 parts mode: the whole video (or a range) in parts of about N seconds, in order."""

import pytest

from clipforge import options
from clipforge.config import load_settings
from clipforge.models import Segment
from clipforge.stages import parts

C = load_settings(None, None, use_local=False).pipeline["parts"]


def sentences(total: float, every: float = 7.0, gap: float = 0.4, ask_at: float | None = None) -> list[Segment]:
    out, t, i = [], 0.0, 0
    while t + every <= total:
        text = "Was dann?" if ask_at is not None and abs(t + every - ask_at) < every / 2 else "Ein Satz."
        out.append(Segment(id=i, start=round(t, 2), end=round(t + every - gap, 2), text=text, words=[]))
        t += every
        i += 1
    return out


def test_cuts_at_sentence_ends_near_the_length():
    segs = sentences(300)
    got = parts.split(segs, 0.0, 300.0, 60, C)
    assert got[0][0] == 0.0 and got[-1][1] == 300.0
    ends = {s.end for s in segs}
    starts = {s.start for s in segs}
    for (a, b), (c, _) in zip(got, got[1:]):
        assert b in ends and c in starts and c >= b                    # cut at a sentence end, next one starts
        assert 0.75 * 60 <= b - a <= 1.3 * 60
    assert len(got) == 5


def test_question_wins_near_the_target():
    segs = sentences(200, ask_at=63.0)
    got = parts.split(segs, 0.0, 200.0, 60, C)
    assert got[0][1] == pytest.approx(62.6)                            # the question ends here


def test_no_speech_cuts_in_a_quiet_second_and_lengths_are_equal():
    quiet = [0.5] * 200
    quiet[57] = 0.01
    got = parts.split([], 0.0, 120.0, 60, C, quiet)
    assert got == [(0.0, 57.0), (57.0, 120.0)]
    assert parts.split([], 0.0, 70.0, 60, C) == [(0.0, 70.0)]          # 10 s rest: one part
    assert [b - a for a, b in parts.split([], 0.0, 140.0, 40, C)] == [35.0] * 4      # not 40+40+40+20


def test_range_and_options():
    p = {"parts": {"length_s": 60, "start_s": 30, "end_s": 0}}
    assert parts.span(p, 600) == (30.0, 600.0)
    with pytest.raises(ValueError):
        parts.span({"parts": {"length_s": 60, "start_s": 600}}, 600)
    s = load_settings(None, None, use_local=False)
    options.apply(s, {"parts": "90", "parts_from": "1:30", "parts_to": "10:00"})
    pc = s.pipeline["parts"]
    assert (pc["length_s"], pc["start_s"], pc["end_s"]) == (90.0, 90.0, 600.0)
    assert parts.enabled(s.pipeline) and s.pipeline["series"]["cliffhanger"] == "template"
    assert not parts.enabled(load_settings(None, None, use_local=False).pipeline)
    for bad in ({"parts": 2}, {"parts": 60, "parts_from": "5:00", "parts_to": "1:00"}, {"parts": "abc"}):
        with pytest.raises(ValueError):
            options.apply(load_settings(None, None, use_local=False), bad)
