"""M16 trend radar: channel links, trend score, one pass with fake YouTube/Twitch (no internet), daily limit."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from clipforge import radar
from clipforge.radar import Radar, parse_channel, trend_scores

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc).timestamp()
CFG = {**radar.DEFAULTS}


def iso(hours_ago: float) -> str:
    return datetime.fromtimestamp(NOW - hours_ago * 3600, timezone.utc).isoformat()


def test_parse_channel():
    assert parse_channel("@MrBeast") == {"platform": "youtube", "key": "@MrBeast", "url": "https://www.youtube.com/@MrBeast"}
    assert parse_channel("https://www.youtube.com/@MrBeast/videos")["key"] == "@MrBeast"
    c = parse_channel("youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA")
    assert c["channel_id"] == "UCX6OQ3DkcsbYNE6H8uQQuVA"
    assert parse_channel("https://www.twitch.tv/xQc") == {"platform": "twitch", "key": "xqc",
                                                          "url": "https://www.twitch.tv/xqc"}
    assert parse_channel("twitch:Ibai")["key"] == "ibai"
    for bad in ("https://www.twitch.tv/videos/123", "hello world", "https://example.com/@x"):
        with pytest.raises(ValueError):
            parse_channel(bad)


def vids(*rows):
    return [{"id": f"v{i}", "views": v, "published": NOW - age * 3600, "short": short}
            for i, (v, age, short) in enumerate(rows)]


def test_trend_score_compares_with_same_age():
    old = [(100_000, 200, False)] * 5
    s = trend_scores(vids(*old, (50_000, 18, False), (12_000, 18, False), (900_000, 1, True)), NOW, CFG)
    # at 18 h a usual video has half of its views (sqrt(18/72)) -> 50k is 1x, 12k is far below
    assert s["v5"] == pytest.approx(50, abs=1) and s["v6"] < 10
    assert "v7" not in s                                   # shorts are skipped
    s2 = trend_scores(vids(*old, (200_000, 18, False)), NOW, CFG)
    assert s2["v5"] == pytest.approx(100, abs=1)           # 4x the usual
    assert trend_scores(vids((10, 5, False), (10, 50, False)), NOW, CFG)["v0"] is None   # too little history


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom"><title>Test Channel</title>{entries}</feed>"""
ENTRY = """<entry><yt:videoId>{id}</yt:videoId><title>{title}</title>
<link rel="alternate" href="https://www.youtube.com/{kind}{id}"/><published>{pub}</published>
<media:group><media:community><media:statistics views="{views}"/></media:community></media:group></entry>"""


def fake_net(request: httpx.Request) -> httpx.Response:
    if request.url.host == "www.youtube.com":
        rows = [("old1", 100_000, 200), ("old2", 90_000, 300), ("old3", 110_000, 400), ("old4", 95_000, 500),
                ("hot1", 300_000, 20), ("meh1", 20_000, 20), ("sh1", 5_000_000, 3)]
        entries = "".join(ENTRY.format(id=i, title=f"Video {i}", kind="shorts/" if i.startswith("sh") else "watch?v=",
                                       pub=iso(age), views=v) for i, v, age in rows)
        return httpx.Response(200, text=RSS.format(entries=entries))
    edges = [{"node": {"id": str(100 + k), "title": t, "viewCount": v, "lengthSeconds": 7200, "publishedAt": iso(age)}}
             for k, (t, v, age) in enumerate([("stream a", 5000, 300), ("stream b", 6000, 200), ("stream c", 5500, 400),
                                              ("GIANT stream", 40_000, 30), ("stream d", 2000, 10)])]
    return httpx.Response(200, json={"data": {"user": {"displayName": "Streamer", "videos": {"edges": edges}}}})


def make_radar(tmp_path, cfg=None, add_task=None):
    queued = []

    def add(url, opts):
        queued.append(url)
        return f"t{len(queued)}"

    lookup = lambda url: {"channel_id": "UC" + "x" * 22, "name": "Test Channel",     # noqa: E731
                          "durations": {"hot1": 900, "meh1": 600}}
    r = Radar(tmp_path, add_task or add, {**CFG, **(cfg or {})}, log=lambda *a: None, lookup=lookup,
              client_factory=lambda: httpx.Client(transport=httpx.MockTransport(fake_net)))
    return r, queued


def test_one_pass_finds_and_queues_hits(tmp_path, monkeypatch):
    monkeypatch.setattr(radar.time, "time", lambda: NOW + 120)   # 'today' of the view = the fake day
    r, queued = make_radar(tmp_path)
    r.add_channels(["@test", "twitch.tv/streamer"])
    found = r.check(now=NOW)
    keys = {h["key"]: h for h in found}
    assert set(keys) == {"youtube:hot1", "twitch:v103"}
    assert keys["youtube:hot1"]["duration"] == 900 and keys["twitch:v103"]["duration"] == 7200
    assert sorted(queued) == ["https://www.twitch.tv/videos/103", "https://www.youtube.com/watch?v=hot1"]
    assert all(h["status"] == "queued" for h in found)
    assert r.check(now=NOW + 60) == []                       # seen: not queued twice
    v = r.view()
    assert v["queued_today"] == 2 and [c["name"] for c in v["channels"]] == ["Test Channel", "Streamer"]
    saved = json.loads((tmp_path / "radar.json").read_text(encoding="utf-8"))
    assert saved["seen"]["youtube:old1"] == "old" and "youtube:meh1" not in saved["seen"]   # young: look again


def test_daily_limit_length_and_words(tmp_path):
    r, queued = make_radar(tmp_path, {"max_per_day": 1, "exclude_words": ["giant"]})
    r.add_channels(["@test", "twitch:streamer"])
    found = {h["key"]: h for h in r.check(now=NOW)}
    assert found["twitch:v103"]["status"] == "skipped" and "ausgeschlossen" in found["twitch:v103"]["note"]
    assert queued == ["https://www.youtube.com/watch?v=hot1"]
    r2, q2 = make_radar(tmp_path / "b", {"max_per_day": 1, "max_duration_s": 3600})
    r2.add_channels(["twitch:streamer", "@test"])
    f2 = {h["key"]: h for h in r2.check(now=NOW)}
    assert f2["twitch:v103"]["note"] == "zu lang" and q2 == ["https://www.youtube.com/watch?v=hot1"]


def test_without_auto_queue_hits_wait_for_a_click(tmp_path):
    r, queued = make_radar(tmp_path, {"auto_queue": False})
    r.add_channels(["@test"])
    (hit,) = r.check(now=NOW)
    assert hit["status"] == "new" and queued == []
    assert r.queue_hit(hit["key"])["status"] == "queued" and queued == [hit["url"]]


def test_channel_error_is_shown_and_others_go_on(tmp_path):
    def broken(request):
        if request.url.host == "gql.twitch.tv":
            return httpx.Response(200, json={"data": {"user": None}})
        return fake_net(request)
    r, _ = make_radar(tmp_path)
    r.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(broken))
    r.add_channels(["@test", "twitch:gone"])
    assert [h["key"] for h in r.check(now=NOW)] == ["youtube:hot1"]
    assert "nicht gefunden" in r.view()["channels"][1]["error"]


def test_llm_categories_parse():
    from clipforge.radar_llm import build_prompt, parse
    assert parse('{"items": [{"id": 1, "category": "Gaming"}, {"id": 3, "category": "cooking"}]}', 3,
                 ["gaming", "comedy"]) == ["gaming", "other", "other"]
    assert "1. a" in build_prompt("{categories}\n{titles}", ["a", "b"], ["gaming"])


def test_radar_api(tmp_path):
    from fastapi.testclient import TestClient

    from clipforge.config import load_settings
    from clipforge.web.server import create_app
    c = TestClient(create_app(load_settings(None, tmp_path), start_queue=False))
    assert c.get("/api/radar").json()["channels"] == []
    v = c.post("/api/radar", json={"add": ["youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA", "twitch.tv/xqc"]}).json()
    assert [x["platform"] for x in v["channels"]] == ["youtube", "twitch"]
    assert c.post("/api/radar", json={"add": ["hello"]}).status_code == 422
    v = c.post("/api/radar", json={"remove": ["twitch.tv/xqc"], "enabled": False}).json()
    assert len(v["channels"]) == 1 and v["enabled"] is False
    assert c.post("/api/radar/queue", json={"key": "nope"}).status_code == 404
    assert c.get("/api/radar/videos", params={"channel": "@nobody"}).status_code == 404
    assert c.post("/api/radar/videos/queue", json={"url": "nope"}).status_code == 422


def test_all_videos_of_a_channel(tmp_path):
    calls = []

    def page(url, tab, n, size):
        calls.append((url, tab, n))
        return {"name": "Chan", "more": n == 0,
                "videos": [{"id": f"y{n}_{i}", "title": f"Video {i}", "url": f"https://www.youtube.com/watch?v=y{n}_{i}",
                            "duration": 600, "views": 1000, "published": None, "thumb": None, "short": False,
                            "live": False} for i in range(3)]}

    def tw(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        n = body["variables"]["first"]
        edges = [{"node": {"id": str(100 - i), "title": f"VOD {i}", "viewCount": 5, "lengthSeconds": 3600,
                           "publishedAt": iso(i), "previewThumbnailURL": "x.jpg"}} for i in range(min(n, 4))]
        return httpx.Response(200, json={"data": {"user": {"displayName": "Tw", "videos": {
            "edges": edges, "pageInfo": {"hasNextPage": n < 4}}}}})
    queued = []
    r = Radar(tmp_path, lambda url, o: queued.append((url, o)) or "t1", CFG, log=lambda *a: None, page_lookup=page,
              client_factory=lambda: httpx.Client(transport=httpx.MockTransport(tw)))
    r.add_channels(["youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA", "twitch.tv/xqc"])
    d = r.load()
    d["hits"] = [{"key": "youtube:y0_1", "score": 88, "status": "queued"}]
    r.save(d)
    got = r.channel_videos("UCX6OQ3DkcsbYNE6H8uQQuVA")
    assert [v["id"] for v in got["videos"]] == ["y0_0", "y0_1", "y0_2"] and got["more"]
    assert got["videos"][1]["score"] == 88 and got["videos"][0]["score"] is None
    r.channel_videos("UCX6OQ3DkcsbYNE6H8uQQuVA")                       # cached
    r.channel_videos("UCX6OQ3DkcsbYNE6H8uQQuVA", page=1)
    assert [c[2] for c in calls] == [0, 1] and calls[0][1] == "videos"
    r.cfg["list_page"] = 2
    t = r.channel_videos("xqc", page=1)
    assert [v["id"] for v in t["videos"]] == ["v98", "v97"] and t["channel"]["name"] == "Tw"
    assert t["tabs"] == ["videos", "highlights", "uploads"]
    with pytest.raises(ValueError):
        r.channel_videos("xqc", tab="shorts")
    with pytest.raises(KeyError):
        r.channel_videos("@nobody")
    assert r.queue_url("https://www.twitch.tv/videos/98") == "t1" and queued[0][0].endswith("/98")


def test_channels_show_all_new_videos(tmp_path):
    r, _ = make_radar(tmp_path)
    r.add_channels(["@test"])
    r.check(now=NOW)
    new = r.view()["new_videos"]
    assert {v["id"] for v in new} >= {"hot1", "meh1"} and new[0]["id"] == "hot1"
