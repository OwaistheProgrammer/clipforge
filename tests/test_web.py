"""M10 review UI server: API on a small synthetic job (no video rendering)."""

from pathlib import Path
import os
import json

import pytest
from fastapi.testclient import TestClient

from clipforge.config import load_settings
from clipforge.models import (Candidate, Candidates, ClipResult, Manifest, Plan, PlannedClip, ProbeInfo, Results,
                              Segment, SourceInfo, SourceRef, Transcript, Word)
from clipforge.web.server import create_app

JOB = "20261129-120000-abcdef"


def words_from(t0: float, n: int) -> list[Word]:
    return [Word(w=f"w{i}", start=t0 + i * 0.5, end=t0 + i * 0.5 + 0.4) for i in range(n)]


@pytest.fixture()
def env(tmp_path):
    jd = tmp_path / "jobs" / JOB
    jd.mkdir(parents=True)
    src = tmp_path / "video.mp4"
    src.write_bytes(b"0" * 5000)

    def save(name, m):
        (jd / name).parent.mkdir(parents=True, exist_ok=True)
        (jd / name).write_text(m.model_dump_json(), encoding="utf-8")
    save("manifest.json", Manifest(job_id=JOB, created_at="2026-11-29T12:00:00+01:00",
                                   source=SourceRef(kind="file", value=str(src)), profile="balanced"))
    save("source.json", SourceInfo(path=str(src), original=str(src), title="Test video"))
    save("probe.json", ProbeInfo(duration_s=300, width=1920, height=1080, fps=30, has_audio=True))
    segs = [Segment(id=i, start=i * 10.0, end=i * 10.0 + 9.9, text="x", words=words_from(i * 10.0, 20))
            for i in range(30)]
    save("transcript.json", Transcript(language="de", model="m", engine="e", device="CPU", segments=segs))
    cands = [Candidate(id="cand_01", start_seg=1, end_seg=4, title="One", reason="r", score=90, start=10, end=49.9),
             Candidate(id="cand_02", start_seg=10, end_seg=13, title="Two", reason="r", score=75, start=100,
                       end=139.9),
             Candidate(id="cand_03", start_seg=20, end_seg=23, title="Three", reason="r", score=50, start=200,
                       end=239.9, variants={"medium": (200.0, 239.9)})]
    save("moments.json", Candidates(prompt_version="v", model="m", candidates=cands))
    plan = [PlannedClip(clip_id="c01", candidate_id="cand_01", start=10, end=49.9, title="One", reason="r", score=90),
            PlannedClip(clip_id="c02", candidate_id="cand_02", start=100, end=139.9, title="Two", reason="r",
                        score=75)]
    save("plan.json", Plan(clips=plan))
    for c in plan:
        (jd / f"clips/{c.clip_id}").mkdir(parents=True)
        (jd / f"clips/{c.clip_id}/clip_9x16.mp4").write_bytes(b"1" * 3000)
    save("results.json", Results(job_id=JOB, source=str(src), language="de", profile="balanced", moments=3, clips=[
        ClipResult(clip_id=c.clip_id, title=c.title, reason=c.reason, score=c.score, start=c.start, end=c.end,
                   duration_s=c.end - c.start, video=f"export/{c.clip_id}.mp4", srt="x.srt", layout="crop")
        for c in plan]))
    settings = load_settings(None, tmp_path)
    settings.pipeline.setdefault("qc", {})["enabled"] = True
    return TestClient(create_app(settings)), jd, tmp_path


def test_list_and_job(env):
    c, jd, _ = env
    jobs = c.get("/api/jobs").json()
    assert len(jobs) == 1 and jobs[0]["title"] == "Test video" and jobs[0]["clips"] == 2 and jobs[0]["pending"] == 2
    j = c.get(f"/api/jobs/{JOB}").json()
    assert [x["clip_id"] for x in j["clips"]] == ["c01", "c02"]
    assert j["dirty"] is False and all(x["rendered"] for x in j["clips"])
    assert [m["id"] for m in j["moments"]] == ["cand_03"]
    assert j["clips"][0]["video"].startswith(f"/media/{JOB}/clips/c01/clip_9x16.mp4?v=")
    assert c.get("/api/jobs/nope").status_code == 404


def test_accept_reject_and_dirty(env):
    c, jd, tmp = env
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "accepted"}).json()
    assert r["review"] == "accepted" and r["rendered"]
    assert c.get(f"/api/jobs/{JOB}").json()["dirty"] is False      # accepting needs no render
    c.patch(f"/api/jobs/{JOB}/clips/c02", json={"review": "rejected"})
    j = c.get(f"/api/jobs/{JOB}").json()
    assert j["dirty"] is True                                        # still in the export folder
    assert c.get("/api/jobs").json()[0]["pending"] == 0
    log = [json.loads(x) for x in (tmp / "corrections.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["after"]["review"] for e in log] == ["accepted", "rejected"] and log[0]["ai"]["start"] == 10
    assert c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "bogus"}).status_code == 422


def test_trim_snaps_and_limits(env):
    c, jd, _ = env
    # 12.2 lies inside word w4 (12.0-12.4): the start moves to 12.0; 45.1 inside w10 of seg 4 (45.0-45.4) -> 45.4
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"start": 12.2, "end": 45.1}).json()
    assert (r["start"], r["end"]) == (12.0, 45.4) and r["edited"] and not r["rendered"]
    assert (r["ai_start"], r["ai_end"]) == (10, 49.9)
    assert c.get(f"/api/jobs/{JOB}").json()["dirty"] is True
    bad = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"start": 12.0, "end": 20.0})
    assert bad.status_code == 422 and "erlaubt" in bad.json()["detail"]
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"reset": True}).json()
    assert (r["start"], r["end"], r["rendered"]) == (10, 49.9, True)
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"title": "  Better  "}).json()
    assert r["title"] == "Better" and not r["rendered"]


def test_words_edit_and_undo(env):
    c, jd, tmp = env
    assert c.post(f"/api/jobs/{JOB}/words", json={"edits": [{"start": 10.5, "w": "Hallo"}]}).json()["changed"] == 1
    w = c.get(f"/api/jobs/{JOB}/words", params={"start": 10, "end": 11}).json()
    assert w["words"][1] == {"start": 10.5, "end": 10.9, "w": "Hallo", "orig": "w1"} and w["sentences"] == [10.0]
    j = c.get(f"/api/jobs/{JOB}").json()
    assert not j["clips"][0]["rendered"] and j["clips"][1]["rendered"]     # only the clip with the word
    c.post(f"/api/jobs/{JOB}/words", json={"edits": [{"start": 10.5, "w": "w1"}]})   # back to the original
    assert c.get(f"/api/jobs/{JOB}").json()["dirty"] is False
    assert c.post(f"/api/jobs/{JOB}/words", json={"edits": [{"start": 10.77, "w": "x"}]}).status_code == 404


def test_add_moment(env):
    c, jd, _ = env
    r = c.post(f"/api/jobs/{JOB}/moments/cand_03").json()
    assert r["clip_id"] == "u_cand_03" and r["origin"] == "user" and r["review"] == "accepted" and not r["rendered"]
    assert 199 <= r["start"] <= 200 and 239.9 <= r["end"] <= 241
    j = c.get(f"/api/jobs/{JOB}").json()
    assert j["moments"] == [] and j["dirty"] is True
    assert c.post(f"/api/jobs/{JOB}/moments/cand_01").status_code == 409
    assert c.patch(f"/api/jobs/{JOB}/clips/u_cand_03", json={"review": "rejected"}).json()["review"] == "rejected"


def test_media_and_preview(env):
    c, jd, _ = env
    r = c.get(f"/media/{JOB}/clips/c01/clip_9x16.mp4", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.content) == 10
    assert c.get(f"/media/{JOB}/../../video.mp4").status_code == 404
    assert c.get(f"/media/{JOB}/%2e%2e/%2e%2e/video.mp4").status_code == 404
    p = c.get(f"/api/jobs/{JOB}/preview", params={"start": 20, "end": 40}).json()
    assert p["offset"] == 0 and c.get(p["url"]).status_code == 200


def test_new_job_validation(env):
    c, _, _ = env
    assert c.post("/api/jobs", json={"source": ""}).status_code == 422
    assert c.post("/api/jobs", json={"source": "C:/does/not/exist.mp4"}).status_code == 422
    assert c.post("/api/jobs", json={"source": "https://youtu.be/x", "options": {"formats": ["7x7"]}}).status_code == 422
    bad = {"parts": 60, "parts_from": "5:00", "parts_to": "1:00"}
    assert c.post("/api/jobs", json={"source": "https://youtu.be/x", "options": bad}).status_code == 422
    assert 30 in c.get("/api/options").json()["parts_choices"]


def test_edits_refused_while_rendering(env):
    c, jd, _ = env
    store = c.app.state.store
    store.tasks.set_paused(True)
    t = store.tasks.add("render", {"job_id": JOB}, job_id=JOB)
    store.tasks.order.remove(t["task_id"])
    t["state"] = "running"
    assert c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "accepted"}).status_code == 409
    assert c.post(f"/api/jobs/{JOB}/words", json={"edits": []}).status_code == 409
    nxt = c.post(f"/api/jobs/{JOB}/render").json()           # M14: waits behind the running one
    assert nxt["queued"] and nxt["task_id"] != t["task_id"]
    t["state"] = "done"
    assert c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "accepted"}).status_code == 200


def test_partial_trim_keeps_quality_fix(env):
    """QC moved the start of c01 to 12.0: changing only the end keeps that start."""
    from clipforge.models import ClipFix, QcFixes

    c, jd, _ = env
    (jd / "qc").mkdir()
    (jd / "qc/fixes.json").write_text(QcFixes(fixes={"c01": ClipFix(
        clip_id="c01", orig_start=10, orig_end=49.9, start=12.0, end=49.9, round=1, why="x")}).model_dump_json(),
        encoding="utf-8")
    r = c.get(f"/api/jobs/{JOB}").json()["clips"][0]
    assert (r["start"], r["ai_start"]) == (12.0, 12.0)
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"end": 45.4}).json()
    assert (r["start"], r["end"]) == (12.0, 45.4)
    r = c.patch(f"/api/jobs/{JOB}/clips/c01", json={"start": 12.0, "end": 49.9}).json()   # back to what the AI shows
    assert not r["edited"] and (r["start"], r["end"]) == (12.0, 49.9)


def test_foreign_host_refused(env):
    c, _, _ = env
    assert c.get("/api/jobs", headers={"host": "evil.example"}).status_code == 400
    assert c.get(f"/api/jobs/..").status_code in (404, 400)


def test_upload_dropped_file(env):
    c, _, tmp = env
    body = b"x" * 3000
    r = c.post("/api/upload?name=My%20Clip!.MP4&size=3000", content=body,
               headers={"content-type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] == "My Clip.mp4" and not d["existing"]
    assert Path(d["path"]).read_bytes() == body and Path(d["path"]).parent.name == "uploads"
    again = c.post("/api/upload?name=My%20Clip!.MP4&size=3000", content=body).json()
    assert again["existing"] and again["path"] == d["path"]              # same file: no second copy
    other = c.post("/api/upload?name=My%20Clip!.MP4&size=10", content=b"y" * 10).json()
    assert other["name"] == "My Clip (2).mp4"                          # same name, other file: both kept
    r = c.post("/api/jobs", json={"source": d["path"]})
    assert r.status_code == 200 and r.json()["task_ids"]
    assert not list((Path(d["path"]).parent).glob("*.part"))


def test_upload_refused(env):
    c, _, _ = env
    assert c.post("/api/upload?name=evil.exe", content=b"x").status_code == 415
    assert c.post("/api/upload?name=a.mp4&size=5", content=b"abc").status_code == 400      # cut off
    assert c.post("/api/upload?name=a.mp4", content=b"x",
                  headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/upload?name=..%2F..%2Fa.mp4", content=b"x").json()["name"] == "a.mp4"


def test_export_copy_to_storage(env):
    from clipforge.jobs import Job
    from clipforge.stages import export
    c, jd, tmp = env
    job = Job(jd)
    (jd / "export").mkdir(exist_ok=True)
    (jd / "export" / "01_clip.mp4").write_bytes(b"1")
    drive = tmp / "drive"
    assert export.copy_out(job, {"storage": {"copy_to": ""}}) is None
    assert export.copy_out(job, {"storage": {"copy_to": str(drive)}}, log=lambda *a: None) is None   # missing folder
    drive.mkdir()
    dest = export.copy_out(job, {"storage": {"copy_to": str(drive)}}, log=lambda *a: None)
    assert (dest / "01_clip.mp4").exists() and dest.parent == drive
    (jd / "export" / "01_clip.mp4").unlink()
    (jd / "export" / "02_new.mp4").write_bytes(b"2")
    dest2 = export.copy_out(job, {"storage": {"copy_to": str(drive)}}, log=lambda *a: None)
    assert [p.name for p in drive.iterdir()] == [dest2.name] and sorted(x.name for x in dest2.iterdir()) == ["02_new.mp4"]


def test_storage_button(env):
    c, jd, tmp = env
    app_settings = c.app.state.store.settings
    assert c.get(f"/api/jobs/{JOB}").json()["storage"]["configured"] is False
    assert c.post(f"/api/jobs/{JOB}/storage").status_code == 409                  # no folder set
    drive = tmp / "drive"
    app_settings.pipeline.setdefault("storage", {}).update(copy_to=str(drive), state_cache_s=0)
    r = c.post(f"/api/jobs/{JOB}/storage")
    assert r.status_code == 409 and "Google Drive" in r.json()["detail"]           # folder missing
    drive.mkdir()
    st = c.get(f"/api/jobs/{JOB}").json()["storage"]
    assert st["ready"] is True and st["folder"] is None
    (jd / "export").mkdir(exist_ok=True)
    (jd / "export" / "01_clip.mp4").write_bytes(b"1")
    st = c.post(f"/api/jobs/{JOB}/storage").json()
    assert st["folder"] and (Path(st["folder"]) / "01_clip.mp4").exists() and st["copied_at"]


def test_kit_zip_made_on_download(env):
    import io
    import zipfile

    c, jd, tmp = env
    kit = jd / "export" / "posting" / "tiktok"
    kit.mkdir(parents=True)
    (kit / "01_one.mp4").write_bytes(b"v" * 10)
    (kit / "01_one.txt").write_text("text")
    res = Results.model_validate_json((jd / "results.json").read_text(encoding="utf-8"))
    (jd / "results.json").write_text(res.model_copy(update={"kits": {"tiktok": "export/posting/tiktok"}})
                                     .model_dump_json(), encoding="utf-8")
    url = c.get(f"/api/jobs/{JOB}").json()["kits"]["tiktok"]
    assert url.startswith(f"/api/jobs/{JOB}/kits/tiktok.zip")
    r = c.get(url)
    assert r.status_code == 200
    assert sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == ["01_one.mp4", "01_one.txt"]
    assert not list(tmp.glob("*.zip"))                       # the ZIP is not kept
    assert c.get(f"/api/jobs/{JOB}/kits/reels.zip").status_code == 404


def test_clips_played_from_storage_after_clean(env, tmp_path):
    import io
    import zipfile

    from clipforge import storage
    from clipforge.jobs import Job

    c, jd, tmp = env
    kit = jd / "export" / "posting" / "tiktok"
    kit.mkdir(parents=True)
    (jd / "export" / "01_one.mp4").write_bytes(b"v" * 10)
    os.link(jd / "export" / "01_one.mp4", kit / "01_one.mp4")
    (kit / "01_one.txt").write_text("text")
    drive = tmp_path / "drive" / "x"
    drive.mkdir(parents=True)
    (drive / "01_one.mp4").write_bytes(b"v" * 10)
    res = Results.model_validate_json((jd / "results.json").read_text(encoding="utf-8"))
    (jd / "results.json").write_text(res.model_copy(update={"kits": {"tiktok": "export/posting/tiktok"}})
                                     .model_dump_json(), encoding="utf-8")
    storage.clean_clips(Job(jd), drive)
    assert not (jd / "export" / "01_one.mp4").exists()
    r = c.get(f"/media/{JOB}/export/01_one.mp4")
    assert r.status_code == 200 and r.content == b"v" * 10          # served from the storage copy
    z = c.get(c.get(f"/api/jobs/{JOB}").json()["kits"]["tiktok"])
    assert sorted(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == ["01_one.mp4", "01_one.txt"]


def test_storage_usage_page(env):
    c, jd, tmp = env
    r = c.get("/api/storage/usage?fresh=true").json()
    assert {"data", "models", "program"} <= {l["id"] for l in r["locations"]} and r["disks"]
    assert c.post("/api/storage/open", json={"path": "C:/Windows"}).status_code == 404   # only measured folders


def test_shutdown_button(env):
    c, jd, tmp = env
    assert c.post("/api/shutdown", json={}).status_code == 501            # TestClient: not started by serve()
    stopped = []
    c.app.state.stop = lambda: stopped.append(1)
    r = c.post("/api/shutdown", json={}).json()
    assert r["ok"] and r["start"] == "uv run clipforge ui" and r["folder"] in r["start_anywhere"]
    import time
    time.sleep(0.8)
    assert stopped == [1]
