"""M8: quality rounds (decide, fixes, needs_review) with fake check/critic functions."""


from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import ClipScore, Critique, PlannedClip, QcCheck, QcFixes, QcTech, SourceRef
from clipforge.stages import quality


def clip(cid="c01", start=10.0, end=40.0):
    return PlannedClip(clip_id=cid, candidate_id="cand_01", start=start, end=end, title="T", reason="r", score=80)


def tech(c, *checks):
    return QcTech(clip_id=c.clip_id, fmt="9x16", start=c.start, end=c.end,
                  checks=list(checks) or [QcCheck(name="length", passed=True)])


def test_decide_pass_fix_review():
    c = clip()
    ok = Critique(verdict="ok")
    assert quality.decide(c, tech(c), ok, 1, 2, 20, 60)[0] == "pass"
    st, new, _ = quality.decide(c, tech(c), Critique(verdict="fix", start=12.0, end=45.0, issues=["x"]), 1, 2, 20, 60)
    assert st == "fix" and new == (12.0, 45.0)
    assert quality.decide(c, tech(c), Critique(verdict="reject"), 1, 2, 20, 60)[0] == "needs_review"
    sil = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=11.5)
    st, new, why = quality.decide(c, tech(c, sil), ok, 1, 2, 20, 60)
    assert st == "fix" and new == (11.5, 40.0) and "silence" in why
    assert quality.decide(c, tech(c, sil), ok, 3, 2, 20, 60)[0] == "needs_review"     # no rounds left
    loud = QcCheck(name="loudness", passed=False, value=-30.0)
    assert quality.decide(c, tech(c, loud), ok, 1, 2, 20, 60)[0] == "needs_review"    # times cannot fix it


def test_tech_fix_keeps_the_length_limits():
    c = clip(start=10.0, end=31.0)
    trim = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=13.0)       # would leave 18 s
    assert quality.tech_fix(c, [trim], 20, 60) is None


def test_rounds_render_again_and_stop(tmp_path):
    settings = load_settings("fast")
    settings.pipeline["critic"]["move_times"] = True
    job = Job.create(tmp_path, SourceRef(kind="file", value=str(tmp_path / "v.mp4")), "fast")
    a, b = clip("c01"), clip("c02", 100.0, 130.0)
    rendered, critic_calls = [], []

    def check_clip(c):   # c02 always has a silence the critic does not fix
        if c.clip_id == "c02":
            return tech(c, QcCheck(name="silence", passed=False, fix="trim_end", fix_s=c.end - 1.0))
        return tech(c)

    def critic_round(n, items):
        critic_calls.append((n, [c.clip_id for c, _ in items]))
        out = {}
        for c, _ in items:
            if c.clip_id == "c01" and n == 1:
                out["c01"] = Critique(verdict="fix", start=8.0, end=38.0, issues=["starts too late"],
                                      parts={"hook": 6})
            else:
                out[c.clip_id] = Critique(verdict="ok", parts={"hook": 8})
        return out

    def score_clip(c, crit, checks):
        return ClipScore(total=crit.parts.get("hook", 0) * 10, weights_version="w1", parts=dict(crit.parts))

    res = quality.run_rounds(job, settings, [a, b], rendered.append, check_clip, critic_round, score_clip,
                             log=lambda *_: None)
    assert res["c01"].status == "pass" and (res["c01"].start, res["c01"].end) == (8.0, 38.0)
    assert res["c01"].score.total == 80 and len(res["c01"].rounds) == 2
    assert res["c02"].status == "needs_review" and len(res["c02"].rounds) == 3     # 2 fixes, then stop
    assert critic_calls[0] == (1, ["c01", "c02"]) and critic_calls[1] == (2, ["c01", "c02"])
    assert critic_calls[2] == (3, ["c02"])
    fixes = job.load_model(quality.FIXES, QcFixes)
    eff = quality.apply_fixes([a, b], fixes)
    assert (eff[0].start, eff[0].end) == (8.0, 38.0) and eff[1].end == 128.0
    assert [c.clip_id for c in rendered] == ["c01", "c02", "c02"]
    assert job.path("clips/c02/qc.json").exists()
    assert any("silence" in i for i in quality.issues_of(res["c02"]))


def test_old_fix_is_dropped_when_the_plan_changes():
    from clipforge.models import ClipFix
    fixes = QcFixes(fixes={"c01": ClipFix(clip_id="c01", orig_start=10.0, orig_end=40.0, start=8.0, end=38.0,
                                          round=1, why="x")})
    assert quality.apply_fixes([clip()], fixes)[0].start == 8.0
    assert quality.apply_fixes([clip(start=200.0, end=230.0)], fixes)[0].start == 200.0   # other moment now


def test_finished_clip_is_reused(tmp_path):
    settings = load_settings("fast")
    job = Job.create(tmp_path, SourceRef(kind="file", value=str(tmp_path / "v.mp4")), "fast")
    calls = []

    def critic_round(n, items):
        calls.append(n)
        return {c.clip_id: Critique(verdict="ok") for c, _ in items}

    args = (job, settings, [clip()], lambda c: None, lambda c: tech(c), critic_round,
            lambda c, cr, ch: ClipScore(total=50, weights_version="w1", parts={}))
    quality.run_rounds(*args, log=lambda *_: None, done_key=lambda c: "k1")
    quality.run_rounds(*args, log=lambda *_: None, done_key=lambda c: "k1")
    assert calls == [1]                                          # second run: nothing checked again
    quality.run_rounds(*args, log=lambda *_: None, done_key=lambda c: "k2")
    assert calls == [1, 1]                                       # settings changed: checked again


def test_series_parts_are_not_moved():
    c = clip().model_copy(update={"series_id": "s01", "part": 1, "parts": 2})
    st, new, _ = quality.decide(c, tech(c), Critique(verdict="fix", start=8.0, end=45.0, issues=["x"]), 1, 2, 20, 60)
    assert st == "needs_review" and new is None
    assert quality.decide(c, tech(c), Critique(verdict="ok"), 1, 2, 20, 60)[0] == "pass"


def test_trim_never_cuts_a_word_and_extend_wins():
    from clipforge.models import Word
    ws = [Word(w="hallo", start=11.3, end=11.8)]
    c = clip()
    trim = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=11.5)
    assert quality.tech_fix(c, [trim], 20, 60, ws) == (11.3, 40.0)
    ext = QcCheck(name="start_mid_word", passed=False, fix="extend_start", fix_s=9.2)
    assert quality.tech_fix(c, [ext, trim], 20, 60, ws) == (9.2, 40.0)


def test_critic_without_move_times_only_judges():
    c = clip()
    fix = Critique(verdict="fix", start=12.0, end=45.0, issues=["x"])
    assert quality.decide(c, tech(c), fix, 1, 2, 20, 60, move_times=False)[0] == "pass"
    sil = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=11.5)
    assert quality.decide(c, tech(c, sil), fix, 1, 2, 20, 60, move_times=False)[1] == (11.5, 40.0)
