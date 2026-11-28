"""select_v5: longer stories cut into parts (Part 1/3 ...)."""

import json

from clipforge.config import load_settings
from clipforge.models import LlmSelectionV5, PlannedClip, Story
from clipforge.stages import boundaries, captions, select
from test_units import make_transcript

V5 = select.prompt_text("select_v5")
SERIES = {"max_stories": 2, "story_min_s": 75, "story_max_s": 180}


def answer(stories):
    return json.dumps({"candidates": [{"start_seg": 2, "peak_seg": 3, "end_seg": 5, "title": "Clip", "reason": "R",
                                       "hook": 5, "payoff": 5, "standalone": 5, "emotion": 5, "score": 70}],
                       "stories": stories})


def story(a, b, score=80, title="Story"):
    return {"start_seg": a, "end_seg": b, "title": title, "reason": "R", "score": score}


def test_v5_schema_and_prompt():
    assert select.schema_for(V5) is LlmSelectionV5
    p = select.build_prompt(V5, make_transcript().segments[:5], 3, 20, 60, "en", "German", True, series=SERIES)
    assert "at most 2 longer stories of 75 to 180 seconds" in p


def test_stories_are_fitted_deduplicated_and_numbered():
    tr = make_transcript(80)                      # sentences of about 4 s, 80 sentences
    out: list[Story] = []
    raw = answer([story(1, 12, 80, "A"), story(5, 14, 90, "B"), story(20, 21, 60, "short"), story(30, 999, 99)])
    picked, warnings, _ = select.select(tr, lambda p: raw, 3, 20, 60, V5, "German", 100000, 0, log=lambda *_: None,
                                        block_s=8.0, series=SERIES, stories_out=out)
    assert not warnings and any(c.title == "Clip" for c in picked)
    assert [s.title for s in out] == ["B", "short"]          # A overlaps the better B, invalid id dropped
    assert all(75 <= s.end - s.start <= 180 for s in out)    # "short" was extended to the minimum
    assert [s.id for s in out] == ["story_01", "story_02"]


def test_old_prompts_ignore_stories():
    tr = make_transcript()
    out: list[Story] = []
    select.select(tr, lambda p: answer([story(1, 12)]), 3, 20, 60, select.prompt_text("select_v4"), "German",
                  100000, 0, log=lambda *_: None, block_s=8.0, series=None, stories_out=out)
    assert out == []


def make_story(tr, a, b):
    s = tr.segments
    return Story(id="story_01", start_seg=s[a].id, end_seg=s[b].id, title="t", reason="r", score=80,
                 start=s[a].start, end=s[b].end)


def test_split_parts_at_sentence_borders():
    tr = make_transcript(80)
    st = make_story(tr, 0, 37)                    # about 150 s
    parts = boundaries.split_parts(tr.segments, st, 25, 55)
    assert len(parts) == 3
    starts = {round(s.start, 3) for s in tr.segments}
    ends = {round(s.end, 3) for s in tr.segments}
    assert all(a in starts and b in ends and 25 <= b - a <= 55 for a, b in parts)
    assert parts[0][0] == round(st.start, 3) and parts[-1][1] == round(st.end, 3)
    assert all(p[1] <= q[0] for p, q in zip(parts, parts[1:]))


def test_split_prefers_a_question_near_the_ideal_cut():
    tr = make_transcript(80)
    segs = tr.segments
    st = make_story(tr, 0, 24)                    # about 100 s -> 2 parts, ideal cut near 50 s
    ideal = st.start + (st.end - st.start) / 2
    near = min(segs[:24], key=lambda s: abs(s.end - ideal))
    q = segs[segs.index(near) - 1]                # the sentence end a few seconds earlier
    q.text = q.text.rstrip(".") + "?"
    parts = boundaries.split_parts(segs, st, 25, 55)
    assert parts[0][1] == round(q.end, 3)


def test_part_label_by_language():
    p = load_settings("fast").pipeline
    part = PlannedClip(clip_id="s01p2", candidate_id="story_01", start=0, end=30, title="t", reason="r", score=80,
                       series_id="story_01", part=2, parts=3)
    assert captions.part_label(p, "de", part) == "Teil 2/3"
    assert captions.part_label(p, "xx", part) == "Part 2/3"
    assert captions.part_label(p, "en", part.model_copy(update={"part": None})) is None
    style = captions.load_style("default")
    ass = captions.build_ass([], style, 1080, 1920, 30.0, label="Teil 2/3")
    assert "Style: Part," in ass and "TEIL 2/3" in ass
    assert "Style: Part," not in captions.build_ass([], style, 1080, 1920, 30.0)


class FakeJob:
    def __init__(self, folder, models):
        self.folder, self.models = folder, models

    def path(self, rel):
        return self.folder / rel

    def load_model(self, rel, cls):
        return self.models[rel]


def test_captions_switch_keeps_label_and_srt(tmp_path):
    from clipforge.models import FormatPlan, Keyframe, Reframe

    tr = make_transcript(10)
    clip = PlannedClip(clip_id="s01p1", candidate_id="story_01", start=0, end=30, title="t", reason="r", score=80,
                       series_id="story_01", part=1, parts=2)
    fp = FormatPlan(layout="center", out_w=1080, out_h=1920, crop_w=608, crop_h=1080,
                    keyframes=[Keyframe(t=0, cx=0.5, cy=0.5)])
    job = FakeJob(tmp_path, {"transcript.json": tr, "clips/s01p1/reframe.json": Reframe(formats={"9x16": fp})})
    p = load_settings("fast").pipeline
    for burn in (True, False):
        p["output"]["captions"] = burn
        captions.run(job, clip, p)
        ass = (tmp_path / "clips/s01p1/captions_9x16.ass").read_text(encoding="utf-8")
        words = [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")]
        assert bool(words) == burn and "Style: Part," in ass
        assert (tmp_path / "clips/s01p1/captions.srt").read_text(encoding="utf-8").strip()


def test_story_titles_lose_part_numbers():
    c = select.clean_story_title
    assert c("Teil 1: Prostitution & Moral") == "Prostitution & Moral"
    assert c("The Cleaning Chain Reaction (Part 1)") == "The Cleaning Chain Reaction"
    assert c("Part 2/3 - Robots") == "Robots"
    assert c("Partygeschichte") == "Partygeschichte"
    assert c("Teil 1:") == "Teil 1:"          # nothing left: keep the original


def test_series_switch_picks_the_story_prompt():
    p = load_settings("fast").pipeline
    assert select.active_prompt(p) == p["select"]["prompt"]
    p["series"]["enabled"] = True
    assert select.active_prompt(p) == "select_v5"


def test_every_part_fits_even_with_questions_everywhere():
    tr = make_transcript(80)
    for s in tr.segments[::3]:                    # many questions pull cuts early
        s.text = s.text.rstrip(".") + "?"
    for a in range(0, 40, 3):
        for b in range(a + 18, min(a + 45, 79)):
            st = make_story(tr, a, b)
            if st.end - st.start < 60:
                continue
            parts = boundaries.split_parts(tr.segments, st, 25, 55)
            assert all(q - p <= 55 + 1e-6 for p, q in parts), (a, b, parts)
