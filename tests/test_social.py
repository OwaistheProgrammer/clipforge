"""TikTok/Instagram login state and the parsers of their search answers (no browser, no internet)."""

from clipforge.config import load_settings
from clipforge.social import Social, instagram_items, tiktok_items


def social(tmp_path):
    return Social(tmp_path, load_settings(None, tmp_path).pipeline.get("social"), log=lambda *a: None)


def test_tiktok_answer():
    answer = {"data": [{"type": 1, "item": {
        "id": "7400", "desc": "roblox fail #roblox", "createTime": 1764600000,
        "author": {"uniqueId": "kid1", "nickname": "Kid One"}, "stats": {"playCount": 52000},
        "video": {"duration": 21, "cover": "https://p16/x.jpg"}}}, {"type": 4, "user": {"x": 1}}]}
    got = tiktok_items([answer, answer])
    assert len(got) == 1
    v = got[0]
    assert v["url"] == "https://www.tiktok.com/@kid1/video/7400" and v["views"] == 52000 and v["type"] == "short"
    assert v["channel"] == "Kid One" and v["duration"] == 21 and v["published"] == 1764600000


def test_instagram_answer():
    reel = {"code": "ABC", "taken_at": 1764600000, "media_type": 2, "play_count": 9000, "video_duration": 14.5,
            "user": {"username": "gamer", "full_name": "Gamer"}, "caption": {"text": "roblox!"},
            "image_versions2": {"candidates": [{"url": "https://cdn/x.jpg"}]}}
    photo = {"code": "PIC", "taken_at": 1764600000, "media_type": 1, "user": {"username": "a"}}
    got = instagram_items([{"media_grid": {"sections": [{"layout_content": {"medias": [{"media": reel},
                                                                                        {"media": photo}]}}]}}])
    assert [v["id"] for v in got] == ["ABC"]
    assert got[0]["url"] == "https://www.instagram.com/reel/ABC/" and got[0]["views"] == 9000
    assert got[0]["title"] == "roblox!" and got[0]["channel_url"] == "https://www.instagram.com/gamer/"


def test_not_logged_in_searches_nothing(tmp_path):
    s = social(tmp_path)
    assert [p["key"] for p in s.view()["platforms"]] == ["tiktok", "instagram", "youtube"]
    assert [p["search"] for p in s.view()["platforms"]] == [True, True, False]     # YouTube: login for posting only
    assert not any(p["logged_in"] for p in s.view()["platforms"])
    assert s.search("roblox", ["tiktok", "instagram", "youtube"]) == ([], {})     # no browser started


def test_social_api(tmp_path):
    from fastapi.testclient import TestClient

    from clipforge.web.server import create_app
    c = TestClient(create_app(load_settings(None, tmp_path), start_queue=False))
    assert c.get("/api/social").json()["platforms"][0]["key"] == "tiktok"
    assert c.post("/api/social/myspace/login").status_code == 404
    assert c.get("/api/radar").json()["social"]["login_open"] is None


class FakePage:
    def __init__(self):
        self.closed = False

    def is_closed(self):
        return self.closed

    def wait_for_timeout(self, ms):
        pass


class FakeCtx:
    def __init__(self, pages, cookies=()):
        self.pages = pages
        self._cookies = list(cookies)

    def cookies(self):
        return self._cookies


def test_login_window_closed_with_a_popup_left_open_ends_the_wait(tmp_path):
    s = social(tmp_path)
    plat = s.cfg["platforms"]["tiktok"]
    main, popup = FakePage(), FakePage()
    main.closed = True                                   # user closed the login window, Google popup still open
    assert s._wait_login(FakeCtx([popup]), main, plat) is False
    ok = FakeCtx([FakePage()], [{"name": "sessionid", "domain": ".tiktok.com", "value": "x"}])
    assert s._wait_login(ok, ok.pages[0], plat) is True
    s.cancel.set()                                       # «Abbrechen»
    assert s._wait_login(FakeCtx([FakePage()]), FakePage(), plat) is False
