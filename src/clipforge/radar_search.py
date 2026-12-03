"""Keyword search for the trend radar: videos about a word ("roblox", "kinder") from many channels, keyless.

- YouTube: the website's own search endpoint (youtubei/v1/search, no key), once for long videos and once for Shorts,
  sorted by views within [radar] search_period. Exact publish time, length and views per video come from the public
  player endpoint (youtubei/v1/player, metadata only, no download).
- Twitch: VOD search (searchFor) plus, if the word names a category (game), its most watched VODs and clips.
- TikTok and Instagram have no search without an account; they are not asked.

Every result gets a type: video, short (YouTube Short or Twitch clip) or vod (past livestream), and a trend score
0-100 from radar.trend_scores against the other results of the same type (50 = usual views for its age,
75 = 2x, 100 = 4x or more).
"""

from __future__ import annotations

import base64
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import httpx

from . import twitch

YT_SEARCH = "https://www.youtube.com/youtubei/v1/search"
YT_PLAYER = "https://www.youtube.com/youtubei/v1/player"
YT_CLIENT_VERSION = "2.20251201.00.00"
PERIODS = {"hour": 1, "today": 2, "week": 3, "month": 4, "year": 5}
TWITCH_PERIODS = {"hour": "LAST_DAY", "today": "LAST_DAY", "week": "LAST_WEEK", "month": "LAST_MONTH",
                  "year": "ALL_TIME"}
TYPES = ("video", "short", "vod")

TWITCH_SEARCH_Q = ("query($q: String!) { searchFor(userQuery: $q, platform: \"web\", options: {targets: "
                   "[{index: VOD}]}) { videos { edges { item { ... on Video { id title viewCount lengthSeconds "
                   "publishedAt broadcastType previewThumbnailURL(width: 320, height: 180) owner { login displayName } "
                   "} } } } } searchCategories(query: $q, first: 5) { edges { node { name displayName } } } }")
TWITCH_GAME_Q = ("query($name: String!, $first: Int!, $period: ClipsPeriod, $langs: [Language!]) { game(name: $name) { "
                 "displayName videos(first: $first, sort: VIEWS) { edges { node { id title viewCount lengthSeconds "
                 "publishedAt broadcastType previewThumbnailURL(width: 320, height: 180) owner { login displayName } "
                 "} } } clips(first: $first, criteria: {period: $period, sort: VIEWS_DESC, languages: $langs}) { "
                 "edges { node { id url title viewCount durationSeconds createdAt thumbnailURL broadcaster { login "
                 "displayName } } } } } }")


def _varint(n: int) -> bytes:
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def yt_params(sort: str, period: str, kind: str) -> str:
    """The search filter of youtube.com (the 'sp' value): sort by views or date, upload period, video or Short."""
    sort_n = {"relevance": 0, "date": 2, "views": 3}[sort]
    filt = b""
    if period in PERIODS:
        filt += b"\x08" + _varint(PERIODS[period])
    filt += b"\x10" + _varint({"video": 1, "short": 9}[kind])
    raw = (b"\x08" + _varint(sort_n) if sort_n else b"") + b"\x12" + _varint(len(filt)) + filt
    return base64.b64encode(raw).decode()


def _text(o) -> str:
    if not isinstance(o, dict):
        return ""
    if "simpleText" in o:
        return str(o["simpleText"])
    return "".join(str(r.get("text", "")) for r in o.get("runs") or [])


def _walk(o, key: str):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from _walk(x, key)


def _number(text: str) -> int | None:
    """'1.234.567 views', '68,284 Aufrufe' -> int (full numbers only; '1,2 Mio.' -> None)."""
    m = re.search(r"\d[\d.,'   ]*", text or "")
    if not m:
        return None
    raw = m.group(0).strip()
    if re.search(r"\d[.,]\d{1,2}\s*\D", (raw + " " + text[m.end():m.end() + 3])) and not re.fullmatch(
            r"\d{1,3}([.,'   ]\d{3})+", raw):
        return None                       # abbreviated ('1,2 Mio.', '3.4K'): leave to the player details
    digits = re.sub(r"\D", "", raw)
    return int(digits) if digits else None


def _clock(text: str) -> float | None:
    """'29:50' or '1:02:03' -> seconds."""
    if not re.fullmatch(r"\d+(:\d{2}){1,2}", (text or "").strip()):
        return None
    s = 0
    for p in text.strip().split(":"):
        s = s * 60 + int(p)
    return float(s)


_UNITS = {"sec": 1, "sek": 1, "min": 60, "hour": 3600, "stund": 3600, "day": 86400, "tag": 86400,
          "week": 604800, "woche": 604800, "month": 2592000, "monat": 2592000, "year": 31536000, "jahr": 31536000}


def _ago_s(text: str) -> float | None:
    """'10 hours ago', 'vor 10 Stunden', 'Streamed 2 days ago' -> seconds (rough; only used without player data)."""
    m = re.search(r"(\d+)\s*([A-Za-zÄÖÜäöü]+)", text or "")
    if not m:
        return None
    unit = m.group(2).lower()
    for k, v in _UNITS.items():
        if unit.startswith(k):
            return int(m.group(1)) * v
    return None


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


# --- YouTube ------------------------------------------------------------------------------------------------------
def _yt_context(cfg: dict) -> dict:
    return {"client": {"clientName": "WEB", "clientVersion": YT_CLIENT_VERSION,
                       "hl": cfg.get("search_lang") or "en", "gl": cfg.get("search_region") or "US"}}


def youtube_search(client: httpx.Client, query: str, kind: str, cfg: dict, now: float) -> list[dict]:
    """Search results of one kind (video or short), up to [radar] search_results, without player details yet."""
    body = {"context": _yt_context(cfg), "query": query,
            "params": yt_params(cfg.get("search_sort", "views"), cfg.get("search_period", "week"), kind)}
    out: list[dict] = []
    seen = set()
    for _ in range(max(1, int(cfg.get("search_pages", 2)))):
        r = client.post(YT_SEARCH, params={"prettyPrint": "false"}, json=body)
        r.raise_for_status()
        d = r.json()
        for v in _walk(d, "videoRenderer"):
            vid = v.get("videoId")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            badges = " ".join(str(b) for b in v.get("badges") or [])
            live_now = "LIVE_NOW" in badges or any("LIVE" == (o.get("thumbnailOverlayTimeStatusRenderer") or {})
                                                   .get("style") for o in v.get("thumbnailOverlays") or [])
            owner = (v.get("ownerText") or {}).get("runs") or [{}]
            browse = ((owner[0].get("navigationEndpoint") or {}).get("browseEndpoint") or {})
            when = _text(v.get("publishedTimeText"))
            ago = _ago_s(when)
            out.append({"platform": "youtube", "id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
                        "title": _text(v.get("title")), "channel": owner[0].get("text") or "",
                        "channel_url": ("https://www.youtube.com" + browse["canonicalBaseUrl"])
                        if browse.get("canonicalBaseUrl") else None,
                        "channel_id": browse.get("browseId"),
                        "views": _number(_text(v.get("viewCountText"))),
                        "duration": _clock(_text(v.get("lengthText"))),
                        "published": now - ago if ago is not None else None,
                        "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                        "type": "vod" if re.match(r"(?i)(streamed|live übertragen|gestreamt)", when) else "video",
                        "live": live_now})
        for s in _walk(d, "shortsLockupViewModel"):
            ep = ((s.get("onTap") or {}).get("innertubeCommand") or {}).get("reelWatchEndpoint") or {}
            vid = ep.get("videoId")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            acc = str(s.get("accessibilityText") or "")
            title = acc.rsplit(",", 2)[0] if acc.count(",") >= 2 else acc
            out.append({"platform": "youtube", "id": vid, "url": f"https://www.youtube.com/shorts/{vid}",
                        "title": title, "channel": "", "channel_url": None, "channel_id": None, "views": None,
                        "duration": None, "published": None,
                        "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", "type": "short", "live": False})
        if len(out) >= int(cfg.get("search_results", 40)):
            break
        tokens = [c.get("token") for c in _walk(d, "continuationCommand") if c.get("token")]
        if not tokens:
            break
        body = {"context": _yt_context(cfg), "continuation": tokens[0]}
    return out[: int(cfg.get("search_results", 40))]


def youtube_details(client: httpx.Client, v: dict, cfg: dict) -> None:
    """Exact publish time, views, length, channel and live state of one video (player endpoint, metadata only)."""
    r = client.post(YT_PLAYER, params={"prettyPrint": "false"}, json={"context": _yt_context(cfg), "videoId": v["id"]})
    r.raise_for_status()
    d = r.json()
    vd = d.get("videoDetails") or {}
    mf = (d.get("microformat") or {}).get("playerMicroformatRenderer") or {}
    if vd.get("viewCount"):
        v["views"] = int(vd["viewCount"])
    if vd.get("lengthSeconds") and vd["lengthSeconds"] != "0":
        v["duration"] = float(vd["lengthSeconds"])
    when = mf.get("publishDate") or mf.get("uploadDate")
    if when and "T" in when:
        v["published"] = _epoch(when)
    elif when:
        v["published"] = v["published"] or _epoch(when + "T12:00:00+00:00")
    if vd.get("author"):
        v["channel"] = vd["author"]
    if vd.get("channelId"):
        v["channel_id"] = vd["channelId"]
        v["channel_url"] = v["channel_url"] or f"https://www.youtube.com/channel/{vd['channelId']}"
    if vd.get("isLive") or (mf.get("liveBroadcastDetails") or {}).get("isLiveNow"):
        v["live"] = True
    elif vd.get("isLiveContent") and v["type"] == "video":
        v["type"] = "vod"
    if v["type"] == "short" and vd.get("title"):
        v["title"] = vd["title"]


# --- Twitch -------------------------------------------------------------------------------------------------------
def _thumb(url: str | None) -> str | None:
    return None if not url or "404_processing" in url else url


def twitch_search(client: httpx.Client, query: str, cfg: dict) -> list[dict]:
    """VODs that match the word, plus the most watched VODs and clips of a category with that name."""
    d = twitch._post(client, {"query": TWITCH_SEARCH_Q, "variables": {"q": query}})
    data = d.get("data") or {}
    sf = data.get("searchFor") or {}
    out: list[dict] = []

    def vod(n: dict) -> dict:
        o = n.get("owner") or {}
        return {"platform": "twitch", "id": f"v{n['id']}", "url": f"https://www.twitch.tv/videos/{n['id']}",
                "title": n.get("title") or "", "channel": o.get("displayName") or o.get("login") or "",
                "channel_url": f"https://www.twitch.tv/{o['login']}" if o.get("login") else None, "channel_id": None,
                "views": int(n.get("viewCount") or 0), "duration": float(n.get("lengthSeconds") or 0),
                "published": _epoch(n["publishedAt"]) if n.get("publishedAt") else None,
                "thumb": _thumb(n.get("previewThumbnailURL")),
                "type": "vod" if (n.get("broadcastType") or "ARCHIVE") == "ARCHIVE" else "video", "live": False}

    for e in (sf.get("videos") or {}).get("edges") or []:
        if (e.get("item") or {}).get("id"):
            out.append(vod(e["item"]))
    q = re.sub(r"\W", "", query.lower())
    game = next((g["node"] for g in (data.get("searchCategories") or {}).get("edges") or []
                 if g.get("node") and q and q == re.sub(r"\W", "", (g["node"].get("name") or "").lower())), None)
    if game:
        langs = [x.upper() for x in cfg.get("search_twitch_languages") or []]
        g = twitch._post(client, {"query": TWITCH_GAME_Q, "variables": {
            "name": game["name"], "first": min(50, int(cfg.get("search_results", 40))),
            "period": TWITCH_PERIODS.get(cfg.get("search_period", "week"), "LAST_WEEK"), "langs": langs or None}})
        gd = (g.get("data") or {}).get("game") or {}
        for e in (gd.get("videos") or {}).get("edges") or []:
            out.append(vod(e["node"]))
        for e in (gd.get("clips") or {}).get("edges") or []:
            n = e["node"]
            b = n.get("broadcaster") or {}
            out.append({"platform": "twitch", "id": f"c{n['id']}", "url": n.get("url") or "",
                        "title": n.get("title") or "", "channel": b.get("displayName") or b.get("login") or "",
                        "channel_url": f"https://www.twitch.tv/{b['login']}" if b.get("login") else None,
                        "channel_id": None, "views": int(n.get("viewCount") or 0),
                        "duration": float(n.get("durationSeconds") or 0),
                        "published": _epoch(n["createdAt"]) if n.get("createdAt") else None,
                        "thumb": n.get("thumbnailURL"), "type": "short", "live": False})
    return [v for v in out if v["url"]]


# --- both ---------------------------------------------------------------------------------------------------------
def search(client: httpx.Client, query: str, platforms: list[str], cfg: dict, now: float,
           log=print) -> tuple[list[dict], dict[str, str]]:
    """All results of all platforms (not yet scored or filtered) and the error text per platform that failed."""
    results: list[dict] = []
    errors: dict[str, str] = {}
    if "youtube" in platforms:
        try:
            yt = youtube_search(client, query, "video", cfg, now) + youtube_search(client, query, "short", cfg, now)
            todo = yt[: int(cfg.get("search_details", 60))]

            def one(v):
                try:
                    youtube_details(client, v, cfg)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    log(f"radar search: details of {v['id']}: {e}")
            with ThreadPoolExecutor(max_workers=8) as ex:
                list(ex.map(one, todo))
            results += yt
        except (httpx.HTTPError, ValueError, KeyError) as e:
            errors["youtube"] = str(e)[:160]
    if "twitch" in platforms:
        try:
            results += twitch_search(client, query, cfg)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            errors["twitch"] = str(e)[:160]
    uniq: dict[str, dict] = {}
    for v in results:
        uniq.setdefault(f"{v['platform']}:{v['id']}", v)
    return list(uniq.values()), errors
