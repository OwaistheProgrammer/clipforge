"""«Posten»: post text per network, link of the new post, the upload task and its API (no browser, no internet)."""

import threading

import pytest

from clipforge.config import load_settings
from clipforge.posts import Posts
from clipforge.upload import Uploads, clean_tags, compose, instagram_link, tiktok_link


def cfg(tmp_path):
    return load_settings(None, tmp_path).pipeline["upload"]


def test_config_has_the_three_networks(tmp_path):
    t = cfg(tmp_path)["targets"]
    assert {k: v["network"] for k, v in t.items()} == {"shorts": "youtube", "tiktok": "tiktok", "reels": "instagram"}


def test_tags_are_cleaned():
    assert clean_tags("#Roblox  #fun, lol #fun") == ["Roblox", "fun", "lol"]
    assert clean_tags(["#a b", "", "c!"]) == ["ab", "c"]


def test_youtube_title_and_description(tmp_path):
    c = cfg(tmp_path)["targets"]["shorts"]
    t = compose(c, "Er <verliert> alles " + "x" * 200, "Der Text.", ["#Fail", "fun"])
    assert len(t["title"]) <= 100 and "<" not in t["title"]
    assert t["description"] == "Der Text.\n\n#Fail #fun"


def test_tiktok_caption_with_tags_typed_after(tmp_path):
    c = cfg(tmp_path)["targets"]["tiktok"]
    t = compose(c, "Hook!", "Der Text.", "#a #b")
    assert t == {"caption": "Hook!\n\nDer Text.\n\n", "tags": ["a", "b"]}
    assert compose(c, "Hook!", "Hook! und mehr", [])["caption"] == "Hook! und mehr"    # no title twice
    long = compose(c, "", "w " * 3000, ["t"] * 1)
    assert len(long["caption"]) + len(" #t") <= c["caption_max"]


def test_links_from_the_answers():
    answers = [{"user": {"uniqueId": "me"}}, {"single_post_resp_list": [{"item_id": "7451234567890123456"}]}]
    assert tiktok_link(answers) == "https://www.tiktok.com/@me/video/7451234567890123456"
    assert tiktok_link([{"item_id": "123"}]) is None
    assert instagram_link([{"status": "ok", "media": {"code": "DAbc1"}}]) == "https://www.instagram.com/reel/DAbc1/"
    assert instagram_link([{"media": {}}]) is None


class FakeSocial:
    def __init__(self, logged=("youtube", "tiktok", "instagram")):
        self.logged = set(logged)
        self.out = []

    def view(self):
        return {"login_open": None, "platforms": [{"key": k, "name": k.title(), "logged_in": k in self.logged}
                                                  for k in ("tiktok", "instagram", "youtube")]}

    def logged_in(self, k):
        return k in self.logged

    def logged_out(self, k, error):
        self.logged.discard(k)
        self.out.append(k)

    def run(self, fn, headless=True):
        return fn(None)


def uploads(tmp_path, social, driver):
    posts = Posts(tmp_path, fetch=lambda url: {}, log=lambda *a: None)
    up = Uploads(cfg(tmp_path), social, posts.add, labels={"tiktok": "TikTok"}, log=lambda *a: None,
                 drivers={"youtube": driver, "tiktok": driver, "instagram": driver})
    return up, posts


def wait(up):
    up.thread.join(timeout=10)


def test_upload_saves_the_link(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    seen = {}

    def driver(ctx, v, text, c, step, timeout_s, wait_ms):
        seen.update(video=v, text=text)
        step("Video hochladen")
        return "https://www.tiktok.com/@me/video/7451234567890123456"
    up, posts = uploads(tmp_path, FakeSocial(), driver)
    task = up.start("job1", "c00", "cand_00", "tiktok", video, "Hook", "Text", ["#a"])
    wait(up)
    assert task["status"] == "done" and task["url"].endswith("7451234567890123456")
    assert seen["video"] == video and seen["text"]["tags"] == ["a"]
    p = posts.load()[0]
    assert (p["job_id"], p["clip_id"], p["candidate_id"], p["platform"]) == ("job1", "c00", "cand_00", "tiktok")
    assert up.get(task["id"]) is task and up.for_clip("job1", "c00") == [task]


def test_upload_needs_login_file_and_text(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    up, _ = uploads(tmp_path, FakeSocial(logged=()), lambda *a: "")
    with pytest.raises(PermissionError):
        up.start("j", "c", None, "shorts", video, "t", "d", [])
    up, _ = uploads(tmp_path, FakeSocial(), lambda *a: "")
    with pytest.raises(FileNotFoundError):
        up.start("j", "c", None, "shorts", tmp_path / "gone.mp4", "t", "d", [])
    with pytest.raises(ValueError):
        up.start("j", "c", None, "tiktok", video, " ", "", [])
    with pytest.raises(KeyError):
        up.start("j", "c", None, "myspace", video, "t", "d", [])


def test_one_upload_at_a_time_and_errors(tmp_path):
    from clipforge.upload import NotLoggedIn
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    go = threading.Event()

    def slow(*a):
        go.wait(5)
        raise NotLoggedIn("youtube")
    social = FakeSocial()
    up, posts = uploads(tmp_path, social, slow)
    task = up.start("j", "c", None, "shorts", video, "t", "d", [])
    assert up.view()["running"]["id"] == task["id"]
    with pytest.raises(RuntimeError):
        up.start("j", "c", None, "tiktok", video, "t", "d", [])
    go.set()
    wait(up)
    assert task["status"] == "error" and "einloggen" in task["error"] and social.out == ["youtube"]
    assert posts.load() == []


def test_upload_api(tmp_path):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    from test_learn import make_jobs
    make_jobs(tmp_path, n_jobs=1, per_job=2)
    jid = next((tmp_path / "jobs").iterdir()).name
    app = create_app(load_settings(None, tmp_path), start_queue=False)
    c = TestClient(app)
    v = c.get("/api/upload").json()
    assert [t["name"] for t in v["targets"]] == ["shorts", "tiktok", "reels"] and v["running"] is None
    assert not any(t["logged_in"] for t in v["targets"])
    assert c.post(f"/api/jobs/{jid}/clips/c00/upload", json={"target": "myspace"}).status_code == 404
    assert c.post(f"/api/jobs/{jid}/clips/nope/upload", json={"target": "tiktok"}).status_code == 404
    r = c.post(f"/api/jobs/{jid}/clips/c00/upload", json={"target": "tiktok", "title": "t"})
    assert r.status_code == 403 and "einloggen" in r.json()["detail"]        # not logged in: nothing starts
    assert c.get("/api/upload/nope").status_code == 404
