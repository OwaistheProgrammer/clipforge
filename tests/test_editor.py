"""M13 editor: per-clip settings, live captions, crop position, templates."""

import re

import pytest

from clipforge import review
from clipforge.config import load_settings
from clipforge.models import (ClipEdit, ClipReview, FormatPlan, Keyframe, PlannedClip, Reframe, Review, Tracks)
from clipforge.stages import captions, reframe

from test_web import JOB, env  # noqa: F401  (fixture)


def test_clean_edit_and_overrides():
    e = review.clean_edit({"style": "pop", "layout": "crop", "crop_x": 0.25, "hook": False,
                           "style_overrides": {"font_size": 120, "highlight": "#ff00aa", "uppercase": True}},
                          ["default", "pop"])
    assert e.style == "pop" and e.crop_x == 0.25 and e.hook is False
    assert e.style_overrides == {"font_size": 120, "highlight": "#FF00AA", "uppercase": True}
    for bad in ({"style": "nope"}, {"layout": "zoom"}, {"crop_x": 1.5}, {"crop_x": True},
                {"style_overrides": {"font_size": 999}}, {"style_overrides": {"primary": "red"}},
                {"style_overrides": {"font": "Comic"}}, {"style_overrides": {"outline": "5"}},
                {"hook": "false"}, {"style_overrides": {"uppercase": 1}}, {"style_overrides": [1]},
                {"style_overrides": {"font_size": float("inf")}}, {"crop_x": float("nan")}, [1]):
        with pytest.raises(ValueError):
            review.clean_edit(bad, ["default", "pop"])
    assert review.clean_edit({}, ["default"]) == ClipEdit()
    assert review.clean_edit({"layout": "blur", "crop_x": 0.3}, []).crop_x is None     # no crop, no position
    assert review.clean_edit({"crop_x": 0.3}, []).crop_x == 0.3                        # auto may crop
    a = ClipEdit(style_overrides={"font_size": 90, "outline": 3})
    b = ClipEdit(style_overrides={"outline": 3, "font_size": 90})
    assert review.edit_key(a) == review.edit_key(b)


def test_clip_settings_same_dict_without_edit():
    p = load_settings(None).pipeline
    assert review.clip_settings(p, None) is p and review.clip_settings(p, ClipEdit()) is p
    assert review.edit_key(None) == "" and review.edit_key(ClipEdit()) == ""
    cp = review.clip_settings(p, ClipEdit(style="pop", layout="blur", crop_x=0.3, hook=False,
                                          style_overrides={"font_size": 90}))
    assert cp is not p and cp["output"]["style"] == "pop" and cp["output"]["layout"] == "blur"
    assert cp["layout"]["manual_cx"] == 0.3 and cp["output"]["hook"] is False
    assert "manual_cx" not in p["layout"] and "style_overrides" not in p["output"]      # run settings untouched
    assert len(review.edit_key(ClipEdit(hook=False))) == 12


def test_style_for_overrides():
    p = load_settings(None).pipeline
    cp = review.clip_settings(p, ClipEdit(style_overrides={"font_size": 150, "keywords_color": "#123456"}))
    s = captions.style_for(cp)
    assert s["font_size"] == 150 and s["keywords"]["color"] == "#123456"
    assert captions.style_for(p)["font_size"] == captions.load_style(p["output"]["style"])["font_size"]


def test_review_apply_attaches_edit():
    clips = [PlannedClip(clip_id="c01", candidate_id="a", start=0, end=30, title="t", reason="r", score=80)]
    rev = Review(clips={"c01": ClipReview(candidate_id="a", ai_start=0, ai_end=30,
                                          edit=ClipEdit(style="pop"))})
    out = review.apply(clips, rev)
    assert out[0].edit == ClipEdit(style="pop") and "edit" not in out[0].model_dump()
    assert review.apply(clips, Review())[0].edit is None


def test_manual_crop_position():
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=None, samples=[])
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg={**load_settings(None).pipeline["layout"],
                                                                            "manual_cx": 0.2})
    half = fp.crop_w / 1920 / 2
    assert len(fp.keyframes) == 1 and abs(fp.keyframes[0].cx - max(0.2, half)) < 1e-3
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop",
                      layout_cfg={**load_settings(None).pipeline["layout"], "manual_cx": 0.99})
    assert abs(fp.keyframes[0].cx - (1 - half)) < 1e-3       # stays inside the picture


def _fake_reframe(jd, cid):
    fp = FormatPlan(layout="center", out_w=1080, out_h=1920, crop_w=608, crop_h=1080,
                    keyframes=[Keyframe(t=0, cx=0.5, cy=0.5)], caption_center_y=0.68)
    (jd / f"clips/{cid}/reframe.json").write_text(Reframe(formats={"9x16": fp}).model_dump_json(), encoding="utf-8")


def _default_marginv(ass: str) -> int:
    return int(re.search(r"^Style: Default,.*$", ass, re.M).group(0).split(",")[-2])


def test_editor_state_live_ass_and_save(env):  # noqa: F811
    c, jd, tmp = env
    _fake_reframe(jd, "c01")
    st = c.get(f"/api/jobs/{JOB}/clips/c01/editor").json()
    assert st["edit"]["style"] is None and st["format"] == "9x16" and st["width"] == 1080
    assert st["plate"] is None and st["plate_fresh"] is False and st["ass"].startswith("[Script Info]")
    assert st["style"]["name"] == "default" and "styles" in st and "crop" in st["layouts"]
    base = _default_marginv(st["ass"])
    live = c.post(f"/api/jobs/{JOB}/clips/c01/ass",
                  json={"edit": {"style_overrides": {"position_y": 0.3, "font_size": 150}}}).json()
    assert _default_marginv(live["ass"]) != base and ",150," in live["ass"]
    assert st["caption_y"] == 0.68 and st["caption_y_default"] == 0.68 and st["resolved_layout"] == "crop"
    assert live["caption_y"] == 0.3 and live["caption_y_default"] == 0.68
    assert c.get(f"/api/jobs/{JOB}/clips/c01/editor").json()["edit"]["style_overrides"] == {}   # nothing stored
    assert c.post(f"/api/jobs/{JOB}/clips/c01/ass", json={"edit": {"layout": "x"}}).status_code == 422
    r = c.put(f"/api/jobs/{JOB}/clips/c01/edit", json={"style": "pop", "crop_x": 0.4})
    assert r.status_code == 200 and r.json()["edit"]["style"] == "pop" and r.json()["style"]["name"] == "pop"
    clip = next(x for x in c.get(f"/api/jobs/{JOB}").json()["clips"] if x["clip_id"] == "c01")
    assert clip["rendered"] is False and clip["edited"] is True     # needs a render now
    assert '"kind": "edit"' in (tmp / "corrections.jsonl").read_text(encoding="utf-8")
    r = c.put(f"/api/jobs/{JOB}/clips/c01/edit", json={})           # reset: as the run says
    clip = next(x for x in c.get(f"/api/jobs/{JOB}").json()["clips"] if x["clip_id"] == "c01")
    assert r.json()["edit"]["style"] is None and clip["rendered"] is True
    assert c.get(f"/api/jobs/{JOB}/clips/c09/editor").status_code == 404


def test_templates(env):  # noqa: F811
    c, _, tmp = env
    assert c.get("/api/templates").json() == []
    t = c.post("/api/templates", json={"name": "Mein Stil!", "edit": {"style": "pop", "crop_x": 0.2,
                                                                     "style_overrides": {"font_size": 120}}}).json()
    assert t["id"] == "mein-stil" and "crop_x" not in t["edit"] and t["edit"]["style"] == "pop"
    assert (tmp / "templates" / "mein-stil.json").exists()
    assert [x["name"] for x in c.get("/api/templates").json()] == ["Mein Stil!"]
    assert c.post("/api/templates", json={"name": "  ", "edit": {}}).status_code == 422
    assert c.post("/api/templates", json={"name": "x", "edit": {"style_overrides": {"font_size": 1}}}).status_code == 422
    assert c.delete("/api/templates/mein-stil").status_code == 200
    assert c.delete("/api/templates/mein-stil").status_code == 404
    assert c.delete("/api/templates/..%5Cx").status_code in (404, 422)   # path tricks end as a plain slug


def test_vendor_files_served(env):  # noqa: F811
    c, _, _ = env
    r = c.get("/vendor/jassub/jassub-worker.wasm")
    assert r.status_code == 200 and r.headers["content-type"] == "application/wasm"
    assert c.get("/vendor/jassub/jassub.es.js").headers["content-type"].startswith("text/javascript")


def test_reset_rejected_and_stale_save(env):  # noqa: F811
    c, jd, _ = env
    _fake_reframe(jd, "c02")
    c.put(f"/api/jobs/{JOB}/clips/c02/edit", json={"style": "pop"})
    c.patch(f"/api/jobs/{JOB}/clips/c02", json={"review": "rejected"})
    st = c.get(f"/api/jobs/{JOB}/clips/c02/editor").json()          # a rejected clip still opens
    assert st["edit"]["style"] == "pop" and st["base"]["candidate_id"] == "cand_02"
    r = c.put(f"/api/jobs/{JOB}/clips/c02/edit", json={"style": "clean", "base": {**st["base"], "start": 1.0}})
    assert r.status_code == 409                                          # opened for other times
    assert c.put(f"/api/jobs/{JOB}/clips/c02/edit", json={"style": "clean", "base": st["base"]}).status_code == 200
    c.patch(f"/api/jobs/{JOB}/clips/c02", json={"reset": True})          # «KI-Version» also drops the look
    assert c.get(f"/api/jobs/{JOB}/clips/c02/editor").json()["edit"]["style"] is None


def test_manual_crop_only_first_format_and_crop():
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=None, samples=[])
    cfg = {**load_settings(None).pipeline["layout"], "manual_cx": 0.2}
    assert reframe.plan(tr, 1920, 1080, 1080, 1920, layout="blur", layout_cfg=cfg).keyframes[0].cx == 0.5
