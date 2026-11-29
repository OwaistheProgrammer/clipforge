"""M14 task queue: order, cancel, pause, restart, quick previews first; server endpoints."""

import json
import time

import pytest

from clipforge.web.queue import Queue

from test_web import JOB, env  # noqa: F401  (fixture)


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_order_move_and_quick_first(tmp_path):
    q = Queue(tmp_path / "q.json", start=False)
    a = q.add("run", {"source": "a"})
    b = q.add("run", {"source": "b"})
    c = q.add("render", {"job_id": "j"}, job_id="j")
    p = q.add("plate", {"job_id": "j", "clip_id": "c01"}, job_id="j", clip_id="c01")
    assert q.order == [p["task_id"], a["task_id"], b["task_id"], c["task_id"]]
    q.move(c["task_id"], "up")
    assert q.order[2] == c["task_id"]
    q.move(b["task_id"], "top")
    assert q.order[0] == b["task_id"]
    with pytest.raises(ValueError):
        q.move(b["task_id"], "sideways")
    assert q.pending("run", spec={"source": "a"})["task_id"] == a["task_id"] and q.pending("run", spec={"source": "z"}) is None
    q.cancel(a["task_id"])
    assert a["state"] == "cancelled" and a["task_id"] not in q.order
    with pytest.raises(ValueError):
        q.cancel(a["task_id"])
    listing = q.listing()
    assert [t["task_id"] for t in listing["tasks"][:3]] == q.order and listing["tasks"][0]["position"] == 1


def test_runs_one_after_the_other_and_cancel(tmp_path):
    seen = []

    def slow(spec, log):
        seen.append(spec["source"])
        for i in range(200):
            log(f"  [run]   step{i} ...")      # a cancel stops at the next log line
            time.sleep(0.01)

    def fast(spec, log):
        seen.append(spec["source"])
        log("ok")

    q = Queue(tmp_path / "q.json", {"run": slow, "render": fast})
    t1 = q.add("run", {"source": "a"})
    t2 = q.add("render", {"source": "b"}, job_id="j")
    assert wait_for(lambda: t1["state"] == "running")
    assert q.busy_job("j") is False                    # queued only: edits still allowed
    q.cancel(t1["task_id"])
    assert wait_for(lambda: t1["state"] == "cancelled") and t1["log"][-1] == "Abgebrochen."
    assert wait_for(lambda: t2["state"] == "done") and seen == ["a", "b"]


def test_pause_and_failure(tmp_path):
    def boom(spec, log):
        raise RuntimeError("kaputt")
    q = Queue(tmp_path / "q.json", {"run": boom})
    q.set_paused(True)
    t = q.add("run", {"source": "a"})
    time.sleep(0.2)
    assert t["state"] == "queued"
    q.set_paused(False)
    assert wait_for(lambda: t["state"] == "failed") and "kaputt" in t["error"]
    again = q.retry(t["task_id"])
    assert again["task_id"] != t["task_id"] and again["spec"] == t["spec"]
    assert wait_for(lambda: again["state"] == "failed")
    q.set_paused(True)
    third = q.retry(again["task_id"])
    assert q.retry(t["task_id"])["task_id"] == third["task_id"]         # waits already: not twice
    q.cancel(third["task_id"])
    with pytest.raises(ValueError):
        q.retry(q.add("run", {"source": "b"})["task_id"])                # only finished, not ok tasks
    q.remove(t["task_id"])
    assert t["task_id"] not in q.items


def test_restart_keeps_queue_and_resumes_running(tmp_path):
    f = tmp_path / "q.json"
    q = Queue(f, start=False)
    a = q.add("run", {"source": "a"})
    b = q.add("run", {"source": "b"})
    q.set_paused(True)
    # the server stopped while a was running
    a["state"] = "running"
    q.order.remove(a["task_id"])
    q._save()
    q2 = Queue(f, start=False)
    assert q2.paused and q2.order == [a["task_id"], b["task_id"]]
    assert q2.items[a["task_id"]]["state"] == "queued" and q2.items[a["task_id"]]["note"]
    c = q2.add("run", {"source": "c"})
    assert int(c["task_id"][1:]) > int(b["task_id"][1:])          # ids never repeat
    f.write_text("{kaputt", encoding="utf-8")
    assert Queue(f, start=False).items == {}                     # a broken file: start empty ...
    assert (tmp_path / "q.json.bad").read_text(encoding="utf-8") == "{kaputt"   # ... and keep it for a look
    f.write_text(json.dumps({"tasks": [{"task_id": "t1", "state": "queued"}, {"oops": 1}, "x"]}), encoding="utf-8")
    assert Queue(f, start=False).order == ["t1"]                 # damaged entries are skipped


def test_worker_survives_and_one_server_per_folder(tmp_path):
    from clipforge.web.queue import QueueLocked

    def leave(spec, log):
        raise SystemExit(3)
    q = Queue(tmp_path / "q.json", {"run": leave, "render": lambda spec, log: log("ok")})
    t1, t2 = q.add("run", {"source": "a"}), q.add("render", {"job_id": "j"}, job_id="j")
    assert wait_for(lambda: t2["state"] == "done") and t1["state"] == "failed" and "SystemExit" in t1["error"]
    with pytest.raises(QueueLocked):
        Queue(tmp_path / "q.json")                              # a second server on the same data folder
    # the same video with other options is a new task, the same options wait once
    q.set_paused(True)
    a = q.add("run", {"source": "v", "options": {"variant": "short"}})
    assert q.pending("run", spec={"source": "v", "options": {"variant": "long"}}) is None
    assert q.pending("run", spec={"source": "v", "options": {"variant": "short"}}) is a


def test_task_starts_only_between_edits(tmp_path):
    import threading
    edit_lock = threading.Lock()
    q = Queue(tmp_path / "q.json", {"render": lambda spec, log: None}, start_lock=edit_lock)
    with edit_lock:                                              # an edit is being written
        t = q.add("render", {"job_id": "j"}, job_id="j")
        time.sleep(0.2)
        assert t["state"] == "queued"
    assert wait_for(lambda: t["state"] == "done")


def test_server_queue_endpoints(env, tmp_path):  # noqa: F811
    c, jd, tmp = env
    assert c.post("/api/queue/pause", json={"paused": True}).json()["paused"] is True
    v1, v2 = tmp / "a.mp4", tmp / "b.mp4"
    v1.write_bytes(b"0")
    v2.write_bytes(b"0")
    r = c.post("/api/jobs", json={"source": f"{v1}\n{v2}\n{v1}"}).json()
    assert len(r["task_ids"]) == 2 and r["already_queued"] == []
    again = c.post("/api/jobs", json={"sources": [str(v2)]}).json()
    assert again["task_ids"] == [] and again["already_queued"] == [r["task_ids"][1]]
    assert c.post("/api/jobs", json={"sources": [str(v1), str(tmp / "nope.mp4")]}).status_code == 422
    rid = c.post(f"/api/jobs/{JOB}/render").json()["task_id"]
    assert c.post(f"/api/jobs/{JOB}/render").json()["task_id"] == rid     # the same render waits once
    assert c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "accepted"}).status_code == 200  # queued: edits ok
    q = c.get("/api/queue").json()
    assert q["paused"] and [t["task_id"] for t in q["tasks"]] == [*r["task_ids"], rid]
    assert c.post(f"/api/tasks/{rid}/move", json={"to": "top"}).json()["tasks"][0]["task_id"] == rid
    assert c.post(f"/api/tasks/{rid}/cancel").json()["state"] == "cancelled"
    assert c.post(f"/api/tasks/{rid}/cancel").status_code == 409
    assert c.post("/api/tasks/t999/cancel").status_code == 404
    back = c.post(f"/api/tasks/{rid}/retry").json()
    assert back["state"] == "queued" and back["job_title"] and back["task_id"] != rid
    one = c.get(f"/api/tasks/{back['task_id']}").json()
    assert one["paused"] is True and one["job_title"] == back["job_title"]
    # a task runs on the job: render and preview wait behind it (no 409)
    c.app.state.store.tasks.items[r["task_ids"][0]].update(state="running", job_id=JOB)
    assert c.post(f"/api/jobs/{JOB}/render").json()["task_id"] == back["task_id"]
    assert c.post(f"/api/jobs/{JOB}/clips/c01/plate").status_code == 200
    assert c.patch(f"/api/jobs/{JOB}/clips/c01", json={"review": "accepted"}).status_code == 409  # running: no edits
    c.app.state.store.tasks.items[r["task_ids"][0]].update(state="queued")
    assert c.post("/api/queue/clear").json()["removed"] == 1
    saved = json.loads((tmp / "queue.json").read_text(encoding="utf-8"))
    assert saved["paused"] and saved["order"][1:3] == r["task_ids"] and "spec" in saved["tasks"][0]
