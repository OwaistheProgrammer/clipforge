"""M17 self-learning: posted clips' numbers, suggestions from decisions, apply/reset via config/local.toml."""

import pytest

from clipforge import learn
from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import Candidate, Candidates, ClipEdit, ClipReview, Review, SourceRef
from clipforge.posts import Posts, views_at

DAY = 86400.0


def make_jobs(data_dir, n_jobs=4, per_job=10):
    """Liked clips have strong signals but a middling LLM score, the others the opposite."""
    for j in range(n_jobs):
        job = Job.create(data_dir / "jobs", SourceRef(kind="file", value=f"v{j}.mp4"), "fast")
        cands, clips = [], {}
        for k in range(per_job):
            liked = k % 2 == 0
            llm, sig = (62, 50) if liked else (78, 10)      # at weight 0.4 both end at 70: no separation
            score = int(min(100, llm + 0.4 * (sig - 30)))
            cid = f"cand_{k:02d}"
            cands.append(Candidate(id=cid, start_seg=0, end_seg=1, title="t", reason="r", score=score,
                                   start=k * 60, end=k * 60 + 40, llm_score=llm, signal_score=sig))
            trim = {"start": k * 60.0, "end": k * 60 + 28.0} if k < 3 else {}
            clips[f"c{k:02d}"] = ClipReview(candidate_id=cid, ai_start=k * 60, ai_end=k * 60 + 40,
                                            review="accepted" if liked else "rejected", **trim,
                                            edit=ClipEdit(layout="split") if k < 2 else ClipEdit())
        job.save_model("moments.json", Candidates(prompt_version="t", model="t", candidates=cands))
        job.save_model("review.json", Review(clips=clips))


def test_suggestions_from_decisions(tmp_path):
    make_jobs(tmp_path)
    p = load_settings("fast", tmp_path, use_local=False).pipeline
    v = learn.suggest(tmp_path, p)
    assert v["info"]["labels"] == 40 and v["info"]["jobs"] == 4 and v["info"]["trims"] == 12
    by = {s["key"]: s for s in v["suggestions"]}
    assert by["signals.weight"]["proposed"] > p["signals"]["weight"]
    assert by["signals.weight"]["metric"]["auc_new"] > by["signals.weight"]["metric"]["auc_now"]
    assert by["variants.render"]["proposed"] == "short"                  # 28 of 40 s = 70 %
    assert by["output.layout"]["proposed"] == "split"                    # 8 editor picks, all split
    assert "output.style" not in by


def test_too_little_data_gives_no_score_suggestions(tmp_path):
    make_jobs(tmp_path, n_jobs=2, per_job=6)
    v = learn.suggest(tmp_path, load_settings("fast", tmp_path, use_local=False).pipeline)
    assert not {"signals.weight", "clips.render_min_score"} & {s["key"] for s in v["suggestions"]}


def test_apply_and_reset_change_the_settings(tmp_path):
    make_jobs(tmp_path)
    shared = load_settings("fast", tmp_path, use_local=False).pipeline
    v = learn.suggest(tmp_path, shared)
    learn.apply(v["suggestions"], ["output.layout", "signals.weight"])
    p = load_settings("fast", tmp_path).pipeline
    assert p["output"]["layout"] == "split" and p["signals"]["weight"] != shared["signals"]["weight"]
    assert load_settings("fast", tmp_path, use_local=False).pipeline["output"]["layout"] == shared["output"]["layout"]
    with pytest.raises(ValueError):
        learn.apply(v["suggestions"], ["does.not_exist"])
    learn.reset(["output.layout"])
    p = load_settings("fast", tmp_path).pipeline
    assert p["output"]["layout"] == shared["output"]["layout"] and p["signals"]["weight"] != shared["signals"]["weight"]
    learn.reset()
    assert load_settings("fast", tmp_path).pipeline["signals"]["weight"] == shared["signals"]["weight"]


def test_posts_fetch_on_checkpoint_days(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        if "instagram" in url:
            raise ValueError("login required")
        return {"views": 1000 * len(calls), "likes": 10, "comments": 1}
    ps = Posts(tmp_path, {"stats_days": [1, 3, 7]}, fetch=fetch, log=lambda *a: None)
    a = ps.add("job1", "c01", "https://www.youtube.com/shorts/abcdefghijk", "cand_01")
    b = ps.add("job1", "c02", "https://www.instagram.com/reel/XYZ/", "cand_02")
    assert ps.add("job1", "c01", "https://www.youtube.com/shorts/abcdefghijk")["id"] == a["id"]   # same again: kept
    with pytest.raises(ValueError):
        ps.add("job1", "c03", "https://www.youtube.com/shorts/abcdefghijk")      # link of another clip
    with pytest.raises(ValueError):
        ps.add("job1", "c03", "not a link")
    t0 = a["added"]
    assert ps.refresh(now=t0 + 3600) == 0 and calls == []                        # nothing due yet
    assert ps.refresh(now=t0 + 1.1 * DAY) == 1                                   # day 1: youtube ok, instagram error
    assert ps.refresh(now=t0 + 1.2 * DAY) == 0                                   # day 1 done for youtube
    got = {p["id"]: p for p in ps.load()}
    assert got[a["id"]]["stats"][0]["mark"] == 1 and "login" in got[b["id"]]["error"]
    ps.set_stats(b["id"], 5000, 200, now=t0 + 2 * DAY)                          # typed in by hand
    ps.refresh(now=t0 + 7.5 * DAY)                                               # day 3 and 7 at once: one fetch
    got = {p["id"]: p for p in ps.load()}
    assert [s["mark"] for s in got[a["id"]]["stats"]] == [1, 7]
    n = len(calls)
    assert ps.refresh(now=t0 + 7.6 * DAY) == 0 and calls[n:] == [b["url"]]  # day 3 counted too: no refetch
    assert views_at(got[b["id"]]) == 5000 and got[b["id"]]["error"] is not None
    ps.remove(a["id"])
    assert [p["id"] for p in ps.load()] == [b["id"]]


def test_views_count_more_than_decisions(tmp_path):
    make_jobs(tmp_path, n_jobs=1, per_job=4)
    jid = next((tmp_path / "jobs").iterdir()).name
    ps = Posts(tmp_path, fetch=lambda url: {}, log=lambda *a: None)
    for k, views in enumerate([100, 200, 9000, 8000]):          # the rejected clip c01 got few views, c02 many
        p = ps.add(jid, f"c{k:02d}", f"https://www.tiktok.com/@me/video/{k}")
        ps.set_stats(p["id"], views)
    lab = {r["clip"]: y for r, y in learn.labelled(learn.collect(tmp_path)["rows"])}
    assert lab == {"c00": 0, "c01": 0, "c02": 1, "c03": 1}


def test_posts_and_learn_api(tmp_path):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    from test_web import JOB, env  # noqa: F401
    make_jobs(tmp_path)
    jid = sorted(x.name for x in (tmp_path / "jobs").iterdir())[0]
    c = TestClient(create_app(load_settings(None, tmp_path), start_queue=False))
    r = c.post("/api/posts", json={"job_id": jid, "clip_id": "c00", "url": "https://www.youtube.com/shorts/abc"})
    assert r.status_code == 200 and r.json()["platform"] == "youtube"
    pid = r.json()["id"]
    assert c.post("/api/posts", json={"job_id": jid, "clip_id": "nope", "url": "https://youtu.be/x"}).status_code == 404
    assert c.post(f"/api/posts/{pid}/stats", json={"views": "abc"}).status_code == 422
    assert c.post(f"/api/posts/{pid}/stats", json={"views": 1234, "likes": 5}).json()["stats"][0]["views"] == 1234
    assert len(c.get(f"/api/posts?job={jid}").json()["posts"]) == 1
    v = c.get("/api/learn").json()
    keys = [s["key"] for s in v["suggestions"]]
    assert "output.layout" in keys and v["applied"] == {}
    v = c.post("/api/learn/apply", json={"keys": ["output.layout"]}).json()
    assert v["applied"]["output.layout"]["value"] == "split"
    assert next(s for s in v["suggestions"] if s["key"] == "output.layout")["is_applied"] is True
    assert c.post("/api/learn/reset", json={}).json()["applied"] == {}
    assert c.delete(f"/api/posts/{pid}").json() == {"ok": True}


def test_personal_pipeline_values(tmp_path, monkeypatch):
    local = tmp_path / "local.toml"
    local.write_text('[pipeline]\n"clips.render_max" = 40\n"clips.render_min_score" = 0\n"nope.x" = 1\n', encoding="utf-8")
    monkeypatch.setenv("CLIPFORGE_LOCAL_CONFIG", str(local))
    p = load_settings("fast", tmp_path).pipeline
    assert p["clips"]["render_max"] == 40 and p["clips"]["render_min_score"] == 0 and "nope" not in p
    assert load_settings("fast", tmp_path, use_local=False).pipeline["clips"]["render_max"] == 10
