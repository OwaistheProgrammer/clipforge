"""M10 review decisions: review.json on top of the plan, word corrections, run options, locked clips."""

import pytest

from clipforge import options, review
from clipforge.config import load_settings
from clipforge.models import (ClipReview, Critique, PlannedClip, QcCheck, QcTech, Review, Segment, Transcript, Word)
from clipforge.stages import quality


def clip(cid="c01", cand="cand_01", start=10.0, end=40.0, **kw):
    return PlannedClip(clip_id=cid, candidate_id=cand, start=start, end=end, title="AI title", reason="r", score=80,
                       **kw)


def test_apply_accept_reject_times_title():
    rev = Review(clips={"c01": ClipReview(candidate_id="cand_01", review="accepted"),
                        "c02": ClipReview(candidate_id="cand_02", review="rejected"),
                        "c03": ClipReview(candidate_id="cand_03", start=12.0, end=38.0, title="Mine")})
    out = review.apply([clip(), clip("c02", "cand_02"), clip("c03", "cand_03"), clip("c04", "cand_04")], rev)
    by = {c.clip_id: c for c in out}
    assert by["c01"].status == "accepted" and (by["c01"].start, by["c01"].end) == (10.0, 40.0)
    assert by["c02"].status == "rejected"
    assert by["c03"].status == "edited" and (by["c03"].start, by["c03"].end, by["c03"].title) == (12.0, 38.0, "Mine")
    assert by["c04"].status == "proposed"
    assert review.locked(by["c03"]) and not review.locked(by["c01"])


def test_apply_ignores_decision_for_other_moment():
    """A new plan gave c01 to another moment: the old decision must not count."""
    rev = Review(clips={"c01": ClipReview(candidate_id="cand_09", review="rejected", start=1.0, end=30.0)})
    out = review.apply([clip()], rev)
    assert out[0].status == "proposed" and out[0].start == 10.0


def test_apply_adds_moment_once():
    rev = Review(clips={"u_cand_05": ClipReview(candidate_id="cand_05", added=True, review="accepted",
                                                start=100.0, end=130.0, title="Added", score=60)})
    out = review.apply([clip()], rev)
    added = [c for c in out if c.clip_id == "u_cand_05"]
    assert len(added) == 1 and added[0].origin == "user" and review.locked(added[0])
    # the AI made a clip of the same moment later: no second clip
    out = review.apply([clip(), clip("c02", "cand_05")], rev)
    assert [c.clip_id for c in out] == ["c01", "c02"]


def test_word_corrections():
    tr = Transcript(model="m", engine="e", device="CPU", segments=[Segment(id=0, start=0, end=2, text="a b c", words=[
        Word(w="Lowen", start=0.0, end=0.5), Word(w="ähm", start=0.5, end=0.9), Word(w="jagen", start=1.0, end=1.4)])])
    rev = Review(words={review.wkey(0.0): "Löwen", review.wkey(0.5): ""})
    words = [w.w for w in review.corrected(tr, rev).segments[0].words]
    assert words == ["Löwen", "jagen"]
    assert review.edits_in(rev, 0.2, 2.0) == {review.wkey(0.5): ""}
    assert review.words_key(rev, 5, 9) == "" and review.words_key(rev, 0, 2)


def test_quality_never_moves_edited_clip():
    c = clip(status="edited")
    crit = Critique(verdict="fix", start=5.0, end=35.0, issues=["start earlier"])
    status, new, _ = quality.decide(c, QcTech(clip_id="c01", fmt="9x16", start=10, end=40, checks=[]), crit,
                                    1, 2, 20, 60, move_times=True)
    assert new is None and status == "needs_review"
    failed = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=12.0)
    status, new, _ = quality.decide(c, QcTech(clip_id="c01", fmt="9x16", start=10, end=40, checks=[failed]),
                                    Critique(verdict="ok"), 1, 2, 20, 60)
    assert new is None and status == "needs_review"


def test_options_clean_and_apply():
    o = options.clean({"captions": "off", "formats": "9x16, 1x1", "style": None, "bogus": 1, "layout": ""})
    assert o == {"captions": False, "formats": ["9x16", "1x1"]}
    s = options.apply(load_settings(None), {"formats": ["1x1"], "hook": False, "clips": 3})
    assert s.pipeline["output"]["formats"] == ["1x1"] and s.pipeline["output"]["hook"] is False
    assert s.pipeline["clips"]["render_max"] == 3
    with pytest.raises(ValueError):
        options.apply(load_settings(None), {"formats": ["7x7"]})


def test_decision_only_for_same_plan_times():
    """The plan was made again: c01 is the same moment id but other times -> the old decision is ignored."""
    rev = Review(clips={"c01": ClipReview(candidate_id="cand_01", ai_start=10.0, ai_end=40.0, review="rejected")})
    assert review.apply([clip()], rev)[0].status == "rejected"
    assert review.apply([clip(start=50.0, end=80.0)], rev)[0].status == "proposed"


def test_title_alone_does_not_lock():
    rev = Review(clips={"c01": ClipReview(candidate_id="cand_01", title="New name")})
    c = review.apply([clip()], rev)[0]
    assert c.title == "New name" and c.status == "proposed" and not review.locked(c)


def test_edits_in_uses_word_overlap():
    words = [Word(w="long", start=9.0, end=10.5), Word(w="x", start=20.0, end=20.4)]
    rev = Review(words={review.wkey(9.0): "LONG"})
    assert review.edits_in(rev, 10.0, 40.0) == {}                  # by start only: outside
    assert review.edits_in(rev, 10.0, 40.0, words) == {review.wkey(9.0): "LONG"}   # the captions show it


def test_options_check_choices():
    for bad in ({"layout": "foo"}, {"style": "../x"}, {"mode": "c"}, {"profile": "turbo"}, {"clips": "3"}):
        with pytest.raises(ValueError):
            options.check(options.clean(bad))
    options.check(options.clean({"layout": "blur", "style": "pop", "mode": "b"}))


def test_quality_keeps_fix_of_clip_not_checked(tmp_path):
    """A rejected clip is not checked in this run: its earlier fix must stay in qc/fixes.json."""
    from clipforge.models import ClipFix, QcFixes

    class J:
        def path(self, n):
            return tmp_path / n

        def save_model(self, n, m):
            (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / n).write_text(m.model_dump_json(), encoding="utf-8")

        def load_model(self, n, cls):
            return cls.model_validate_json((tmp_path / n).read_text(encoding="utf-8"))

    job = J()
    job.save_model(quality.FIXES, QcFixes(fixes={"c02": ClipFix(clip_id="c02", orig_start=1, orig_end=31, start=2,
                                                                end=31, round=1, why="x")}))

    class S:
        pipeline = {"qc": {}, "critic": {}, "clips": {"min_s": 20, "max_s": 60}}
    ok = QcTech(clip_id="c01", fmt="9x16", start=10, end=40, checks=[])
    quality.run_rounds(job, S(), [clip()], lambda c: None, lambda c: ok, lambda n, items: {},
                       lambda c, k, ch: None, log=lambda *_: None)
    assert "c02" in quality.load_fixes(job).fixes
