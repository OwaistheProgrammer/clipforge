"""M12 cliffhanger: teaser line at the end of each story part except the last."""

import json

import pytest

from clipforge import review
from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import ClipEdit, Plan, PlannedClip, Word
from clipforge.stages import captions, cliffhanger

from test_web import JOB, env  # noqa: F401  (fixture)


def part(k, n=3, sid="story_01", start=None):
    s = start if start is not None else 100.0 + (k - 1) * 40
    return PlannedClip(clip_id=f"s01p{k}", candidate_id=sid, start=s, end=s + 39.9, title="Story", reason="r",
                       score=85, series_id=sid, part=k, parts=n)


@pytest.fixture()
def story_job(env):  # noqa: F811
    c, jd, tmp = env
    plan = Plan.model_validate_json((jd / "plan.json").read_text(encoding="utf-8"))
    plan.clips += [part(1), part(2), part(3)]
    (jd / "plan.json").write_text(plan.model_dump_json(), encoding="utf-8")
    return c, jd, tmp


def test_parts_needing_and_parse():
    plan = Plan(clips=[part(1), part(2), part(3), PlannedClip(clip_id="c01", candidate_id="x", start=0, end=30,
                                                              title="t", reason="r", score=80)])
    pairs = cliffhanger.parts_needing(plan)
    assert [(a.part, b.part) for a, b in pairs] == [(1, 2), (2, 3)]
    raw = json.dumps({"items": [{"id": 1, "text": '  "Was dann kommt, glaubt keiner"  '},
                                {"id": 2, "text": "x" * 30 + " " + "y" * 30}, {"id": 9, "text": "nope"}]})
    got = cliffhanger.parse(raw, 2, 50)
    assert got[1] == "Was dann kommt, glaubt keiner" and got[2].endswith("…") and len(got[2]) <= 51
    assert 9 not in got


def test_run_and_card(story_job):
    _, jd, tmp = story_job
    s = load_settings(None, tmp)
    job = Job(jd)
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        return json.dumps({"items": [{"id": 1, "text": "Gleich kippt alles"}, {"id": 2, "text": "Und dann?"}]})
    res = cliffhanger.run(job, s, llm, log=lambda *_: None)
    assert res["retry"] is False and "Part 1 ends" in prompts[0] and "Part 2 begins" in prompts[0]
    p = s.pipeline
    assert cliffhanger.card(job, p, part(1), "de") == ("Gleich kippt alles", "Teil 2 folgt")
    assert cliffhanger.card(job, p, part(2), "en") == ("Und dann?", "Part 3 coming up")
    assert cliffhanger.card(job, p, part(3), "de") is None                       # last part: no card
    own = review.clip_settings(p, ClipEdit(cliff_text="Mein Text"))
    assert cliffhanger.card(job, own, part(1), "de") == ("Mein Text", "Teil 2 folgt")
    assert cliffhanger.card(job, review.clip_settings(p, ClipEdit(cliff_text="")), part(1), "de") is None
    off = {**p, "series": {**p["series"], "cliffhanger": "off"}}
    assert cliffhanger.card(job, off, part(1), "de") is None
    # LLM answer unusable: cards keep the next-part label, the stage asks again next run
    res = cliffhanger.run(job, s, lambda _: "kein json", log=lambda *_: None)
    assert res["retry"] and cliffhanger.card(job, p, part(1), "de") == ("Gleich kippt alles", "Teil 2 folgt")  # kept
    # a partial answer counts as done (no new wording on every run), the old line fills the gap
    res = cliffhanger.run(job, s, lambda _: json.dumps({"items": [{"id": 2, "text": "Neu"}]}), log=lambda *_: None)
    assert res["retry"] is False and res["warnings"]
    assert cliffhanger.card(job, p, part(1), "de")[0] == "Gleich kippt alles" and cliffhanger.card(job, p, part(2), "de")[0] == "Neu"
    # the person rejected part 3: part 2 promises nothing
    from clipforge.models import ClipReview, Review
    review.save(job, Review(clips={"s01p3": ClipReview(candidate_id="story_01", ai_start=part(3).start,
                                                       ai_end=part(3).end, review="rejected")}))
    assert cliffhanger.card(job, p, part(2), "de") is None and cliffhanger.card(job, p, part(1), "de")


def test_card_in_ass_and_reserved():
    style = captions.load_style("default")
    words = [Word(w=f"wort{i}", start=i * 0.4, end=i * 0.4 + 0.3) for i in range(20)]
    ass = captions.build_ass(words, style, 1080, 1920, 8.0, None, "de", "Teil 1/3", None, set(), None, None,
                             ("Gleich kippt alles", "Teil 2 folgt"), 2.5)
    line = next(x for x in ass.splitlines() if x.startswith("Dialogue: 2,") and ",Cliff," in x)
    assert line.startswith("Dialogue: 2,0:00:05.50,0:00:08.00,Cliff") and "TEIL 2 FOLGT" in line
    assert "Style: Cliff," in ass
    top = captions.top_layout(style, 1080, 1920, 8.0, "Teil 1/3", None, None, ("Gleich kippt alles", "x"), 2.5)
    assert top["cliff_top"] > top["label_top"] and any(r[0] == 5.5 for r in top["reserved"])
    # without a card: exactly as before
    assert captions.build_ass(words, style, 1080, 1920, 8.0) == captions.build_ass(words, style, 1080, 1920, 8.0,
                                                                                   cliff=None)
    assert "Cliff" not in captions.build_ass(words, style, 1080, 1920, 8.0)


def test_clean_edit_cliff_text():
    assert review.clean_edit({"cliff_text": "  Und   dann? "}, []).cliff_text == "Und dann?"
    assert review.clean_edit({"cliff_text": ""}, []).cliff_text == ""
    for bad in ({"cliff_text": 5}, {"cliff_text": "x" * 81}):
        with pytest.raises(ValueError):
            review.clean_edit(bad, [])


def test_editor_state_cliff(story_job):
    c, jd, _ = story_job
    from test_editor import _fake_reframe
    for cid in ("s01p1", "s01p3"):
        (jd / f"clips/{cid}").mkdir(parents=True, exist_ok=True)
        _fake_reframe(jd, cid)
    st = c.get(f"/api/jobs/{JOB}/clips/s01p1/editor").json()
    assert st["cliff"]["next"] == "Teil 2 folgt" and st["cliff"]["auto"] == "" and ",Cliff," in st["ass"]
    assert c.get(f"/api/jobs/{JOB}/clips/s01p3/editor").json()["cliff"] is None
    live = c.post(f"/api/jobs/{JOB}/clips/s01p1/ass", json={"edit": {"cliff_text": "Was jetzt?"}}).json()
    assert "Was jetzt?".upper() in live["ass"]
    assert ",Cliff," not in c.post(f"/api/jobs/{JOB}/clips/s01p1/ass", json={"edit": {"cliff_text": ""}}).json()["ass"]


def test_card_short_clip_and_hook():
    style = captions.load_style("default")
    cliff = ("Gleich kippt alles", "Teil 2 folgt")
    top = captions.top_layout(style, 1080, 1920, 6.0, None, "Ein Titel", None, cliff, 2.5)
    assert top["cliff_start"] >= top["hook_end"] + 0.25                          # after the hook, not on top
    assert captions.top_layout(style, 1080, 1920, 3.5, None, "Ein Titel", None, cliff, 2.5)["cliff"] is None


def test_cjk_wrap_and_shorten():
    t = "これは次のパートで何が起こるのかを見たくなるとても長い日本語の予告テキストです本当に"
    lines = captions.wrap_text(captions.shorten(t, 60), 22)
    from clipforge.text import width
    assert all(width(x) <= 22 for x in lines) and len(lines) > 1
    assert width(captions.shorten(t, 60)) <= 61
    assert captions.shorten("kurz", 60) == "kurz"
    assert cliffhanger.chars_for("ja", 50) == 25 and cliffhanger.chars_for("de", 50) == 50


def test_card_font_per_line():
    style = captions.load_style("default")
    style["script_fonts"] = {"arabic": "Noto Sans Arabic"}
    ass = captions.build_ass([], style, 1080, 1920, 8.0, None, "ar", None, None, set(), None, None,
                             ("مرحبا بكم", "Part 2 coming up"), 2.5)
    line = next(x for x in ass.splitlines() if ",Cliff," in x)
    assert r"\fnNoto Sans Arabic" in line and r"\fnAnton" in line


def test_own_texts_in_the_video(story_job):
    """Editor: every text in the video can be changed or switched off (label, hook, end card, progress bar)."""
    c, jd, tmp = story_job
    from test_editor import _fake_reframe
    (jd / "clips/s01p1").mkdir(parents=True, exist_ok=True)
    _fake_reframe(jd, "s01p1")
    job = Job(jd)
    p = load_settings(None, tmp).pipeline
    own = review.clip_settings(p, ClipEdit(label_text="Folge 1", cliff_next="Morgen geht's weiter",
                                           cliff_text="Und dann?", progress_bar=True))
    assert captions.part_label(own, "de", part(1)) == "Folge 1"
    assert captions.part_label(review.clip_settings(p, ClipEdit(label_text="")), "de", part(1)) is None
    assert cliffhanger.card(job, own, part(1), "de") == ("Und dann?", "Morgen geht's weiter")
    assert own["captions"]["progress_bar"] is True
    no_next = review.clip_settings(p, ClipEdit(cliff_text="Und dann?", cliff_next=""))
    ass = captions.build_ass([], captions.load_style("default"), 1080, 1920, 8.0, cliff=cliffhanger.card(
        job, no_next, part(1), "de"))
    line = next(x for x in ass.splitlines() if ",Cliff," in x)
    assert "UND DANN?" in line and "TEIL" not in line                       # the second line is gone
    st = c.get(f"/api/jobs/{JOB}/clips/s01p1/editor").json()
    assert st["texts"]["label"] == "Teil 1/3" and st["texts"]["hook"] and st["texts"]["progress_bar"] is False
    live = c.post(f"/api/jobs/{JOB}/clips/s01p1/ass",
                  json={"edit": {"label_text": "Folge 1", "hook_text": "Mein Hook", "hook": True}}).json()["ass"]
    assert "FOLGE 1" in live and "Mein Hook".upper() in live.upper()
    assert ",Part," not in c.post(f"/api/jobs/{JOB}/clips/s01p1/ass",
                                  json={"edit": {"label_text": ""}}).json()["ass"]
    with pytest.raises(ValueError):
        review.clean_edit({"hook_text": "x" * 81}, [])
    with pytest.raises(ValueError):
        review.clean_edit({"progress_bar": "ja"}, [])
