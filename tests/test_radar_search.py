"""Radar keyword search: YouTube search + player and Twitch search with fake answers (no internet)."""

import base64
import json
from datetime import datetime, timezone

import httpx

from clipforge import radar, radar_search
from clipforge.radar import Radar, filter_results, score_results

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc).timestamp()
CFG = {**radar.DEFAULTS, "search_pages": 1}


def iso(hours_ago: float) -> str:
    return datetime.fromtimestamp(NOW - hours_ago * 3600, timezone.utc).isoformat()


# id, channel, views, age h, length s, live content
YT = {"a1": ("Chan A", 400_000, 10, 900, False), "a2": ("Chan A", 50_000, 20, 700, False),
      "a3": ("Chan A", 60_000, 30, 800, False), "a4": ("Chan A", 70_000, 40, 600, False),
      "b1": ("Chan B", 40_000, 12, 1200, False), "c1": ("Chan C", 45_000, 15, 5400, True),
      "old": ("Chan D", 9_000_000, 900, 600, False), "s1": ("Shorty", 2_000_000, 5, 30, False),
      "s2": ("Shorty2", 100_000, 6, 40, False), "s3": ("Shorty3", 90_000, 8, 20, False),
      "s4": ("Shorty4", 80_000, 9, 25, False)}


def video_renderer(vid):
    ch, views, age, length, _ = YT[vid]
    return {"videoRenderer": {"videoId": vid, "title": {"runs": [{"text": f"Roblox {vid}"}]},
                              "publishedTimeText": {"simpleText": f"{int(age)} hours ago"},
                              "lengthText": {"simpleText": f"{length // 60}:{length % 60:02d}"},
                              "viewCountText": {"simpleText": f"{views:,} views"},
                              "ownerText": {"runs": [{"text": ch, "navigationEndpoint": {"browseEndpoint": {
                                  "browseId": "UC" + ch[-1] * 22, "canonicalBaseUrl": f"/@{ch[-1]}"}}}]}}}


def short_lockup(vid):
    return {"shortsLockupViewModel": {"accessibilityText": f"Short {vid} #roblox, 1,2 Mio. views, play Short",
                                      "onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": vid}}}}}


def fake_net(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "gql.twitch.tv" in str(request.url):
        if "searchFor" in body["query"]:
            return httpx.Response(200, json={"data": {"searchFor": {"videos": {"edges": [
                {"item": {"id": "77", "title": "roblox stream", "viewCount": 3000, "lengthSeconds": 7200,
                          "publishedAt": iso(20), "broadcastType": "ARCHIVE", "owner": {"login": "tw1",
                                                                                         "displayName": "Tw1"}}}]}},
                "searchCategories": {"edges": [{"node": {"name": "ROBLOX"}}]}}})
        assert body["variables"]["name"] == "ROBLOX" and body["variables"]["period"] == "LAST_WEEK"
        return httpx.Response(200, json={"data": {"game": {"videos": {"edges": []}, "clips": {"edges": [
            {"node": {"id": "5", "url": "https://www.twitch.tv/tw2/clip/Abc", "title": "funny", "viewCount": 900,
                      "durationSeconds": 30, "createdAt": iso(3), "broadcaster": {"login": "tw2"}}}]}}}})
    if request.url.path.endswith("/search"):
        kind = base64.b64decode(body["params"])[-1]           # 1 = videos, 9 = Shorts
        items = ([video_renderer(v) for v in YT if not v.startswith("s")] if kind == 1
                 else [short_lockup(v) for v in YT if v.startswith("s")])
        return httpx.Response(200, json={"contents": {"list": items}})
    vid = body["videoId"]
    ch, views, age, length, live = YT[vid]
    return httpx.Response(200, json={
        "videoDetails": {"videoId": vid, "title": f"Short title {vid}", "lengthSeconds": str(length),
                         "viewCount": str(views), "author": ch, "channelId": "UC" + "z" * 22, "isLiveContent": live},
        "microformat": {"playerMicroformatRenderer": {"publishDate": iso(age)}}})


def client():
    return httpx.Client(transport=httpx.MockTransport(fake_net))


def test_yt_params_match_youtube():
    assert radar_search.yt_params("views", "week", "video") == "CAMSBAgDEAE="
    assert radar_search.yt_params("relevance", "week", "short") == "EgQIAxAJ"
    assert radar_search._number("68,284 views") == 68284 and radar_search._number("1.234.567 Aufrufe") == 1234567
    assert radar_search._number("1,2 Mio. Aufrufe") is None
    assert radar_search._ago_s("vor 10 Stunden") == 36000 and radar_search._clock("1:02:03") == 3723


def test_search_all_platforms_scored_and_filtered():
    with client() as c:
        res, errors = radar_search.search(c, "roblox", ["youtube", "twitch"], CFG, NOW, log=lambda *a: None)
    assert errors == {}
    by = {f"{v['platform']}:{v['id']}": v for v in res}
    assert by["youtube:c1"]["type"] == "vod" and by["youtube:s1"]["type"] == "short"
    assert by["youtube:s1"]["channel"] == "Shorty" and by["youtube:s1"]["views"] == 2_000_000
    assert by["youtube:s1"]["title"] == "Short title s1" and by["twitch:c5"]["type"] == "short"
    scored = score_results(res, NOW, CFG)
    s = {f"{v['platform']}:{v['id']}": v for v in scored}
    assert s["youtube:a1"]["score"] > 75 > s["youtube:a2"]["score"]
    assert s["youtube:s1"]["score"] == 100 and s["twitch:v77"]["score"] is None     # one Twitch VOD: no history
    out = filter_results(scored, ["video"], None, None, 168, 2)
    ids = [v["id"] for v in out]
    assert "old" not in ids and ids[0] == "a1" and sum(1 for i in ids if i.startswith("a")) == 2   # 2 per channel
    assert [v["id"] for v in filter_results(scored, [], 60, 1000, 168, 0)] and all(
        60 <= v["duration"] <= 1000 for v in filter_results(scored, [], 60, 1000, 168, 0))


def test_radar_search_and_saved_keyword(tmp_path):
    queued = []
    r = Radar(tmp_path, lambda url, o: queued.append(url) or f"t{len(queued)}", CFG, log=lambda *a: None,
              client_factory=client)
    got = r.search("  roblox ", ["short"])
    assert got["q"] == "roblox" and got["results"][0]["id"] == "s1" and not got["saved"]
    assert {v["type"] for v in got["results"]} == {"short"}
    r.add_keywords([{"q": "roblox", "types": ["video"], "min_s": 240}])
    found = r.check(now=NOW)
    assert [h["id"] for h in found] == ["a1"] and found[0]["keyword"] == "roblox"
    assert queued == ["https://www.youtube.com/watch?v=a1"]
    assert r.check(now=NOW + 60) == []                         # seen: not twice
    v = r.view()
    assert v["keywords"][0]["q"] == "roblox" and r.search("roblox")["saved"]
    # a search result queued by hand shows up as a hit
    s1 = next(x for x in r.search("roblox", ["short"])["results"] if x["id"] == "s1")
    r.queue_url(s1["url"], s1)
    assert next(h for h in r.view()["hits"] if h["key"] == "youtube:s1")["status"] == "queued"
    assert r.remove_keywords(["Roblox"])["keywords"] == []

