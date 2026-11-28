"""select_v4: peak, rubric and short/medium/long variants."""

import pytest
from pydantic import ValidationError

from clipforge.models import Candidate, Candidates, LlmSelectionV4
from clipforge.stages import boundaries, select
from test_units import make_transcript

V4 = select.prompt_text("select_v4")
VCFG = {"short_s": 25, "long_s": 55, "render": "medium"}


def answer(start, peak, end, score=80, **rub):
    r = {"hook": 8, "payoff": 6, "standalone": 4, "emotion": 2} | rub
    return ('{"candidates": [{"start_seg": %d, "peak_seg": %d, "end_seg": %d, "title": "T", "reason": "R", '
            '"hook": %d, "payoff": %d, "standalone": %d, "emotion": %d, "score": %d}]}'
            % (start, peak, end, r["hook"], r["payoff"], r["standalone"], r["emotion"], score))


def test_v4_prompt_uses_strict_schema():
    assert select.schema_for(V4) is LlmSelectionV4
    assert select.schema_for(select.prompt_text("select_v3")) is not LlmSelectionV4
    with pytest.raises(ValidationError):   # v4 answer without peak is refused
        select.parse_selection('{"candidates": [{"start_seg": 1, "end_seg": 3, "title": "T", "reason": "R", '
                               '"score": 50}]}', LlmSelectionV4)


def test_v4_peak_and_rubric_reach_the_candidate():
    tr = make_transcript()
    picked, warnings, _ = select.select(tr, lambda p: answer(2, 4, 6), 3, 20, 60, V4, "German", 100000, 0,
                                        log=lambda *_: None, block_s=8.0)
    c = next(c for c in picked if c.title == "T")
    assert not warnings and c.hook == 8 and c.emotion == 2
    assert c.start_seg <= c.peak_seg <= c.end_seg


def test_peak_outside_clip_is_dropped():
    tr = make_transcript()
    picked, _, _ = select.select(tr, lambda p: answer(2, 9, 6), 3, 20, 60, V4, "German", 100000, 0,
                                 log=lambda *_: None, block_s=8.0)
    assert next(c for c in picked if c.title == "T").peak_seg is None


def cand(tr, a, b, peak=None, score=80, **rub):
    s = tr.segments
    return Candidate(id="cand_01", start_seg=s[a].id, end_seg=s[b].id, peak_seg=peak, title="t", reason="r",
                     score=score, start=s[a].start, end=s[b].end, **rub)


def test_rubric_mix():
    tr = make_transcript()
    c = cand(tr, 2, 8, score=80, hook=8, payoff=6, standalone=4, emotion=2)   # rubric = 50
    w = {"hook": 1, "payoff": 1, "standalone": 1, "emotion": 1}
    assert boundaries.rubric_score(c, w) == 50
    mixed = boundaries.with_rubric(Candidates(prompt_version="x", model="m", candidates=[c]),
                                   {"rubric_mix": 0.5, "rubric_weights": w}).candidates[0]
    assert mixed.score == 65 and mixed.llm_score == 65
    old = cand(tr, 2, 8, score=80)            # select_v3 moment: no rubric, score unchanged
    assert boundaries.with_rubric(Candidates(prompt_version="x", model="m", candidates=[old]),
                                  {"rubric_mix": 1.0, "rubric_weights": w}).candidates[0].score == 80


def test_variants_keep_end_and_respect_peak_and_neighbours():
    tr = make_transcript()                    # sentences of about 4 s
    segs = tr.segments
    c = cand(tr, 6, 15, peak=segs[11].id)     # about 40 s
    prev = cand(tr, 0, 4)
    v = boundaries.variants(segs, c, [prev, c], VCFG, 20, 60)
    assert v["medium"] == (c.start, c.end)
    assert all(e == c.end for _, e in v.values())
    s_short, s_long = v["short"][0], v["long"][0]
    assert c.start < s_short <= segs[11].start and 20 <= c.end - s_short <= 30
    assert s_long < c.start and s_long >= prev.end   # more context, but not into the previous moment


def test_short_variant_never_starts_after_peak():
    tr = make_transcript()
    segs = tr.segments
    c = cand(tr, 6, 15, peak=segs[7].id)      # peak near the start: short cannot start later than it
    assert boundaries.variants(segs, c, [c], VCFG, 20, 60)["short"][0] <= segs[7].start


def test_long_never_shorter_and_short_never_longer_than_medium():
    tr = make_transcript()
    c = cand(tr, 3, 16, peak=tr.segments[4].id)        # about 58 s, longer than long_s
    v = boundaries.variants(tr.segments, c, [c], VCFG, 20, 60)
    lengths = {k: e - s for k, (s, e) in v.items()}
    assert lengths["short"] <= lengths["medium"] <= lengths["long"]
