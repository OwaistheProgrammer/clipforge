"""Trend radar (M16): watch YouTube and Twitch channels, find new videos that run much better than usual, queue them.

No account or key needed:
- YouTube: the channel's public RSS feed (15 newest videos with publish time and exact views). The channel id of an
  @handle is looked up once with yt-dlp (no download).
- Twitch: the channel's newest VODs (views, length, publish time) from the public web GraphQL endpoint (see twitch.py).

Trend score 0-100: a video's views against what this channel usually has at the same age.
50 = normal, 75 = 2x, 100 = 4x or more. Hits (score >= [radar] min_score, young enough, length fits) are queued on the
review page by itself (at most max_per_day). Kept in <data>/radar.json: channels, seen videos, recent hits.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx

from . import twitch

DEFAULTS = {"enabled": True, "interval_min": 30, "min_score": 75, "max_age_h": 72, "max_per_day": 0,
            "auto_queue": True, "min_duration_s": 240, "max_duration_s": 4 * 3600, "mature_h": 72.0,
            "growth": 0.5, "min_history": 3, "skip_shorts": True, "keep_hits": 200, "timeout_s": 20,
            "categories": False, "category_list": [], "wanted_categories": [], "prompt": "radar_v1",
            "include_words": [], "exclude_words": [], "list_page": 30, "list_cache_min": 10}

YT_FEED = "https://www.youtube.com/feeds/videos.xml"
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}
TWITCH_VIDEOS_Q = ("query($login: String!) { user(login: $login) { displayName videos(first: 20, type: ARCHIVE, "
                   "sort: TIME) { edges { node { id title viewCount lengthSeconds publishedAt } } } } }")


# --- channels -----------------------------------------------------------------------------------------------------
def parse_channel(text: str) -> dict:
    """'@name', a YouTube channel link, 'twitch:name' or a twitch.tv/<name> link -> {platform, key, url}."""
    t = text.strip().strip('"')
    if t.lower().startswith("twitch:"):
        name = t.split(":", 1)[1].strip().lower()
        if re.fullmatch(r"\w{2,30}", name):
            return {"platform": "twitch", "key": name, "url": f"https://www.twitch.tv/{name}"}
    if re.fullmatch(r"@[\w.\-]{2,100}", t):
        return {"platform": "youtube", "key": t, "url": f"https://www.youtube.com/{t}"}
    if re.fullmatch(r"UC[\w-]{22}", t):
        return {"platform": "youtube", "key": t, "url": f"https://www.youtube.com/channel/{t}", "channel_id": t}
    u = urlparse(t if "://" in t else "https://" + t)
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    if host == "twitch.tv" or host.endswith(".twitch.tv"):
        if parts and re.fullmatch(r"\w{2,30}", parts[0]) and parts[0].lower() not in ("videos", "directory"):
            name = parts[0].lower()
            return {"platform": "twitch", "key": name, "url": f"https://www.twitch.tv/{name}"}
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com") and parts:
        if parts[0].startswith("@"):
            return {"platform": "youtube", "key": parts[0], "url": f"https://www.youtube.com/{parts[0]}"}
        if parts[0] == "channel" and len(parts) > 1 and re.fullmatch(r"UC[\w-]{22}", parts[1]):
            return {"platform": "youtube", "key": parts[1], "url": f"https://www.youtube.com/channel/{parts[1]}",
                    "channel_id": parts[1]}
        if parts[0] in ("c", "user") and len(parts) > 1:
            return {"platform": "youtube", "key": f"{parts[0]}/{parts[1]}",
                    "url": f"https://www.youtube.com/{parts[0]}/{parts[1]}"}
    raise ValueError(f"Kein YouTube- oder Twitch-Kanal erkannt: {text} (Beispiele: @MrBeast, twitch.tv/xqc)")


def youtube_channel(url: str) -> dict:
    """Channel id, name and video lengths of a YouTube channel (yt-dlp, no download)."""
    import yt_dlp

    opts = {"extract_flat": "in_playlist", "playlistend": 30, "quiet": True, "skip_download": True,
            "no_warnings": True}
    with yt_dlp.YoutubeDL(opts) as y:
        d = y.extract_info(url.rstrip("/") + "/videos", download=False)
    return {"channel_id": d.get("channel_id"), "name": d.get("channel") or d.get("uploader"),
            "durations": {e["id"]: e.get("duration") for e in d.get("entries") or [] if e.get("id")}}


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def youtube_videos(client: httpx.Client, channel_id: str) -> tuple[str, list[dict]]:
    """(channel name, newest videos) from the RSS feed. First the channel's 'long videos only' playlist (UULF...),
    so Shorts don't crowd out the history; the full feed if that one is missing."""
    r = client.get(YT_FEED, params={"playlist_id": "UULF" + channel_id[2:]})
    if r.status_code != 200 or b"<entry>" not in r.content:
        r = client.get(YT_FEED, params={"channel_id": channel_id})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    name = root.findtext("a:author/a:name", "", NS) or root.findtext("a:title", "", NS)
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", "", NS)
        link = (e.find("a:link", NS).get("href") if e.find("a:link", NS) is not None else "") or ""
        stats = e.find("media:group/media:community/media:statistics", NS)
        out.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": e.findtext("a:title", "", NS),
                    "published": _epoch(e.findtext("a:published", "", NS)),
                    "views": int(stats.get("views", 0)) if stats is not None else 0,
                    "short": "/shorts/" in link, "duration": None})
    return name, out


def twitch_videos(client: httpx.Client, login: str) -> tuple[str, list[dict]]:
    d = twitch._post(client, {"query": TWITCH_VIDEOS_Q, "variables": {"login": login}})
    user = (d.get("data") or {}).get("user")
    if not user:
        raise ValueError(f"Twitch-Kanal nicht gefunden: {login}")
    out = []
    for e in (user.get("videos") or {}).get("edges") or []:
        n = e["node"]
        out.append({"id": f"v{n['id']}", "url": f"https://www.twitch.tv/videos/{n['id']}", "title": n.get("title") or "",
                    "published": _epoch(n["publishedAt"]), "views": int(n.get("viewCount") or 0), "short": False,
                    "duration": float(n.get("lengthSeconds") or 0)})
    return user.get("displayName") or login, out



TWITCH_PAGE_Q = ("query($login: String!, $first: Int!, $type: BroadcastType) { user(login: $login) { "
                 "displayName videos(first: $first, type: $type, sort: TIME) { edges { node { "
                 "id title viewCount lengthSeconds publishedAt previewThumbnailURL(width: 320, height: 180) } } "
                 "pageInfo { hasNextPage } } } }")
YT_TABS = {"videos": "videos", "shorts": "shorts", "streams": "streams"}
TWITCH_TABS = {"videos": "ARCHIVE", "highlights": "HIGHLIGHT", "uploads": "UPLOAD"}


def youtube_page(url: str, tab: str, page: int, size: int) -> dict:
    """One page of all videos of a YouTube channel tab (newest first, yt-dlp flat list, no download)."""
    import yt_dlp

    a = page * size + 1
    opts = {"extract_flat": "in_playlist", "playliststart": a, "playlistend": a + size, "quiet": True,
            "skip_download": True, "no_warnings": True}
    with yt_dlp.YoutubeDL(opts) as y:
        d = y.extract_info(url.rstrip("/") + "/" + YT_TABS[tab], download=False)
    entries = [e for e in d.get("entries") or [] if e.get("id")]
    out = []
    for e in entries[:size]:
        short = tab == "shorts" or "/shorts/" in str(e.get("url") or "")
        link = f"https://www.youtube.com/shorts/{e['id']}" if short else f"https://www.youtube.com/watch?v={e['id']}"
        out.append({"id": e["id"], "title": e.get("title") or "", "url": link,
                    "duration": e.get("duration"), "views": e.get("view_count"),
                    "published": e.get("timestamp") or e.get("release_timestamp"),
                    "thumb": f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg", "short": short,
                    "live": e.get("live_status") == "is_live"})
    return {"name": d.get("channel") or d.get("uploader"), "videos": out, "more": len(entries) > size}


def twitch_page(client: httpx.Client, login: str, tab: str, page: int, size: int) -> dict:
    """One page of a Twitch channel's videos. The public endpoint ignores the paging cursor, so the first
    (page + 1) * size videos are asked for (at most 100; Twitch keeps VODs only for weeks anyway)."""
    want = min(100, (page + 1) * size)
    d = twitch._post(client, {"query": TWITCH_PAGE_Q, "variables": {"login": login, "first": want,
                                                                     "type": TWITCH_TABS[tab]}})
    user = (d.get("data") or {}).get("user")
    if not user:
        raise ValueError(f"Twitch-Kanal nicht gefunden: {login}")
    vids = user.get("videos") or {}
    edges = (vids.get("edges") or [])[page * size:(page + 1) * size]
    out = [{"id": f"v{n['id']}", "title": n.get("title") or "", "url": f"https://www.twitch.tv/videos/{n['id']}",
            "duration": float(n.get("lengthSeconds") or 0), "views": int(n.get("viewCount") or 0),
            "published": _epoch(n["publishedAt"]) if n.get("publishedAt") else None,
            "thumb": None if "404_processing" in str(n.get("previewThumbnailURL")) else n.get("previewThumbnailURL"),
            "short": False, "live": False}
           for n in (e["node"] for e in edges)]
    more = want < 100 and bool((vids.get("pageInfo") or {}).get("hasNextPage"))
    return {"name": user.get("displayName") or login, "videos": out, "more": more}


# --- score --------------------------------------------------------------------------------------------------------
def age_factor(age_h: float, mature_h: float, growth: float) -> float:
    """Share of its final views a video usually has at this age (rough curve, 1 when mature)."""
    return min(1.0, max(age_h, 0.5) / mature_h) ** growth


def trend_scores(videos: list[dict], now: float, cfg: dict) -> dict[str, float | None]:
    """Score 0-100 per video id: its views against the channel's usual views at the same age (others only)."""
    adj = {}
    for v in videos:
        if v.get("short") and cfg["skip_shorts"]:
            continue
        age = (now - v["published"]) / 3600
        adj[v["id"]] = (v["views"], age, v["views"] / age_factor(age, cfg["mature_h"], cfg["growth"]))
    out: dict[str, float | None] = {}
    for vid, (views, age, _) in adj.items():
        others = [a for k, (_, _, a) in adj.items() if k != vid and a > 0]
        if len(others) < cfg["min_history"]:
            out[vid] = None
            continue
        usual = statistics.median(others) * age_factor(age, cfg["mature_h"], cfg["growth"])
        ratio = views / max(usual, 1.0)
        out[vid] = round(min(100.0, max(0.0, 50 + 25 * math.log2(max(ratio, 1e-6)))), 1)
    return out


# --- radar --------------------------------------------------------------------------------------------------------
class Radar:
    def __init__(self, data_dir: Path, add_task: Callable[[str, dict], str] | None, cfg: dict | None = None,
                 log=print, settings=None, lookup=youtube_channel, client_factory=None,
                 page_lookup=youtube_page):
        self.file = Path(data_dir) / "radar.json"
        self.add_task = add_task          # (url, options) -> task id; None: only score (CLI)
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.log = log
        self.settings = settings          # for the optional LLM categories
        self.lookup = lookup
        self.page_lookup = page_lookup    # (channel url, tab, page, size) -> one page of all videos (M20)
        self.pages: dict[tuple, tuple[float, dict]] = {}
        self.client_factory = client_factory or (lambda: httpx.Client(timeout=self.cfg["timeout_s"],
                                                                     follow_redirects=True))
        self.lock = threading.Lock()
        self.check_lock = threading.Lock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    # --- state
    def load(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        return {"enabled": bool(d.get("enabled", self.cfg["enabled"])), "channels": list(d.get("channels", [])),
                "options": dict(d.get("options", {})), "seen": dict(d.get("seen", {})), "hits": list(d.get("hits", [])),
                "last_check": d.get("last_check"), "errors": dict(d.get("errors", {}))}

    def save(self, d: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def view(self) -> dict:
        d = self.load()
        day = time.time() - 86400
        return {"enabled": d["enabled"], "auto_queue": self.cfg["auto_queue"], "min_score": self.cfg["min_score"],
                "interval_min": self.cfg["interval_min"], "max_per_day": self.cfg["max_per_day"],
                "channels": [{**c, "error": d["errors"].get(c["key"])} for c in d["channels"]],
                "options": d["options"], "last_check": d["last_check"],
                "queued_today": sum(1 for h in d["hits"] if h.get("status") == "queued" and h.get("queued_at", 0) > day),
                "hits": sorted(d["hits"], key=lambda h: -h.get("found", 0))}

    def add_channels(self, texts: list[str]) -> dict:
        new = []
        for t in texts:
            c = parse_channel(t)
            if c["platform"] == "youtube" and not c.get("channel_id"):
                try:
                    info = self.lookup(c["url"])
                except Exception as e:      # noqa: BLE001  (yt-dlp raises many kinds)
                    raise ValueError(f"YouTube-Kanal nicht gefunden: {t} ({str(e)[:120]})")
                if not info.get("channel_id"):
                    raise ValueError(f"YouTube-Kanal nicht gefunden: {t}")
                c.update(channel_id=info["channel_id"], name=info.get("name") or c["key"])
            new.append(c)
        with self.lock:
            d = self.load()
            keys = {c["key"].lower() for c in d["channels"]}
            for c in new:
                if c["key"].lower() not in keys:
                    c.setdefault("name", c["key"])
                    d["channels"].append(c)
                    keys.add(c["key"].lower())
            self.save(d)
        return self.view()

    def remove_channels(self, keys: list[str]) -> dict:
        drop = set()
        for k in keys:
            try:
                drop.add(parse_channel(k)["key"].lower())
            except ValueError:
                drop.add(k.strip().lower())
        with self.lock:
            d = self.load()
            d["channels"] = [c for c in d["channels"] if c["key"].lower() not in drop]
            self.save(d)
        return self.view()

    def set(self, enabled: bool | None = None, options: dict | None = None) -> dict:
        with self.lock:
            d = self.load()
            if enabled is not None:
                d["enabled"] = bool(enabled)
            if options is not None:
                d["options"] = options
            self.save(d)
        return self.view()

    # --- all videos of one channel (M20), for the radar page
    def channel_videos(self, key: str, tab: str = "videos", page: int = 0) -> dict:
        """One page of all videos of a watched channel, newest first, with the trend score where the radar knows it.
        Kept [radar] list_cache_min minutes (a YouTube page needs a yt-dlp call of a few seconds)."""
        d = self.load()
        c = next((x for x in d["channels"] if x["key"].lower() == key.lower()), None)
        if c is None:
            raise KeyError(key)
        tabs = TWITCH_TABS if c["platform"] == "twitch" else YT_TABS
        if tab not in tabs:
            raise ValueError(f"unknown tab {tab}, choose from {', '.join(tabs)}")
        size = int(self.cfg["list_page"])
        ck = (c["key"], tab, page)
        hit = self.pages.get(ck)
        if hit and time.time() - hit[0] < self.cfg["list_cache_min"] * 60:
            res = hit[1]
        else:
            if c["platform"] == "twitch":
                with self.client_factory() as client:
                    res = twitch_page(client, c["key"], tab, page, size)
            else:
                url = f"https://www.youtube.com/channel/{c['channel_id']}" if c.get("channel_id") else c["url"]
                res = self.page_lookup(url, tab, page, size)
            self.pages[ck] = (time.time(), res)
        hits = {h["key"]: h for h in d["hits"]}
        out = []
        for v in res["videos"]:
            h = hits.get(f"{c['platform']}:{v['id']}")
            out.append({**v, "score": h["score"] if h else None, "status": h["status"] if h else None})
        return {"channel": {"key": c["key"], "name": res.get("name") or c.get("name") or c["key"],
                            "platform": c["platform"], "url": c["url"]},
                "tab": tab, "tabs": list(tabs), "page": page, "videos": out, "more": res["more"]}

    def queue_url(self, url: str) -> str:
        """Queue any video of a watched channel with the radar's run options."""
        if self.add_task is None:
            raise ValueError("Einreihen geht nur, wenn die Prüfliste läuft")
        return self.add_task(url, self.load()["options"])

    # --- one pass
    def _videos(self, client: httpx.Client, c: dict) -> tuple[str, list[dict]]:
        if c["platform"] == "twitch":
            return twitch_videos(client, c["key"])
        return youtube_videos(client, c["channel_id"])

    def _words_ok(self, title: str) -> str | None:
        low = title.lower()
        inc = [w.lower() for w in self.cfg["include_words"]]
        if inc and not any(w in low for w in inc):
            return "Titel ohne gesuchtes Wort"
        if any(w.lower() in low for w in self.cfg["exclude_words"]):
            return "Titel mit ausgeschlossenem Wort"
        return None

    def check(self, now: float | None = None, force: bool = False) -> list[dict]:
        """Look at all channels once. New hits are queued (auto_queue). Returns this pass's new hits.
        The network is asked without holding the lock, so the radar page stays usable during a check."""
        now = time.time() if now is None else now
        cfg = self.cfg
        found: list[dict] = []
        with self.check_lock:                       # one check at a time (background loop + button)
            with self.lock:
                d = self.load()
                if not d["enabled"] and not force:
                    return []
                channels = [dict(c) for c in d["channels"]]
            fetched: dict[str, tuple[str, list[dict]] | Exception] = {}
            with self.client_factory() as client:
                for c in channels:
                    try:
                        fetched[c["key"]] = self._videos(client, c)
                    except (httpx.HTTPError, ValueError, KeyError, ET.ParseError) as e:
                        fetched[c["key"]] = e
                        self.log(f"radar: {c['key']}: {e}")
            with self.lock:
                d = self.load()
                for c in d["channels"]:
                    res = fetched.get(c["key"])
                    if res is None:                 # added during the check: next time
                        continue
                    if isinstance(res, Exception):
                        d["errors"][c["key"]] = str(res)[:160]
                        continue
                    name, videos = res
                    d["errors"].pop(c["key"], None)
                    c["name"] = name or c.get("name") or c["key"]
                    scores = trend_scores(videos, now, cfg)
                    for v in videos:
                        key = f"{c['platform']}:{v['id']}"
                        if key in d["seen"]:
                            # update the score of a known hit (views keep growing)
                            for h in d["hits"]:
                                if h["key"] == key and scores.get(v["id"]) is not None:
                                    h.update(score=scores[v["id"]], views=v["views"])
                            continue
                        age_h = (now - v["published"]) / 3600
                        sc = scores.get(v["id"])
                        too_old = age_h > cfg["max_age_h"]
                        if too_old or (v.get("short") and cfg["skip_shorts"]) or sc is None or sc < cfg["min_score"]:
                            if too_old:
                                d["seen"][key] = "old"      # never a hit any more
                            continue                       # young and not (yet) hot: look again next time
                        d["seen"][key] = "hit"
                        found.append({"key": key, "platform": c["platform"], "channel": c["name"],
                                      "channel_key": c["key"], "id": v["id"], "url": v["url"], "title": v["title"],
                                      "views": v["views"], "score": sc, "age_h": round(age_h, 1),
                                      "published": v["published"], "duration": v.get("duration"), "found": now,
                                      "status": "new", "note": None, "category": None})
                d["last_check"] = now
                self.save(d)
            if found:
                self._fill_durations(found)          # network and LLM: outside the lock too
                self._categorize(found)
                with self.lock:
                    d = self.load()
                    self._queue(found, d, now)
                    d["hits"] = (found + d["hits"])[: cfg["keep_hits"]]
                    self.save(d)
        for h in found:
            self.log(f"radar: hit {h['score']:.0f} {h['channel']}: {h['title'][:60]} -> {h['status']}")
        return found

    def _fill_durations(self, hits: list[dict]) -> None:
        for ch in {h["channel_key"] for h in hits if h["duration"] is None and h["platform"] == "youtube"}:
            try:
                durs = self.lookup(f"https://www.youtube.com/channel/{self._channel_id(ch)}")["durations"]
            except Exception as e:      # noqa: BLE001
                self.log(f"radar: video lengths of {ch} unknown: {e}")
                continue
            for h in hits:
                if h["channel_key"] == ch and h["duration"] is None:
                    h["duration"] = durs.get(h["id"])

    def _channel_id(self, key: str) -> str:
        for c in self.load()["channels"]:
            if c["key"] == key:
                return c.get("channel_id") or key
        return key

    def _categorize(self, hits: list[dict]) -> None:
        if not self.cfg["categories"] or not self.cfg["category_list"] or self.settings is None:
            return
        try:
            from .radar_llm import categorize
            cats = categorize(self.settings, [h["title"] for h in hits], self.cfg)
        except Exception as e:      # noqa: BLE001  (LLM down: the radar keeps working without categories)
            self.log(f"radar: no categories: {str(e)[:160]}")
            return
        for h, cat in zip(hits, cats):
            h["category"] = cat

    def _queue(self, hits: list[dict], d: dict, now: float) -> None:
        cfg = self.cfg
        day = now - 86400
        done_today = sum(1 for h in d["hits"] if h.get("status") == "queued" and h.get("queued_at", 0) > day)
        for h in sorted(hits, key=lambda x: -x["score"]):
            dur = h.get("duration")
            why = None
            if dur and dur < cfg["min_duration_s"]:
                why = "zu kurz"
            elif dur and dur > cfg["max_duration_s"]:
                why = "zu lang"
            else:
                why = self._words_ok(h["title"])
            if not why and cfg["wanted_categories"] and h.get("category") not in cfg["wanted_categories"]:
                why = f"Kategorie {h.get('category') or '?'} nicht gewünscht"
            if why:
                h.update(status="skipped", note=why)
            elif not cfg["auto_queue"] or self.add_task is None:
                h.update(status="new")
            elif cfg["max_per_day"] and done_today >= cfg["max_per_day"]:   # 0 = no limit
                h.update(status="new", note="Tageslimit erreicht")
            else:
                try:
                    h["task_id"] = self.add_task(h["url"], d["options"])
                    h.update(status="queued", queued_at=now)
                    done_today += 1
                except Exception as e:      # noqa: BLE001
                    h.update(status="error", note=str(e)[:160])

    def queue_hit(self, key: str) -> dict:
        """Queue one hit by hand (from the radar page)."""
        if self.add_task is None:
            raise ValueError("Einreihen geht nur, wenn die Prüfliste läuft")
        with self.lock:
            d = self.load()
            h = next((x for x in d["hits"] if x["key"] == key), None)
            if h is None:
                raise KeyError(key)
            h["task_id"] = self.add_task(h["url"], d["options"])
            h.update(status="queued", queued_at=time.time(), note=None)
            self.save(d)
            return h

    # --- background
    def _loop(self) -> None:
        while not self.stop.wait(max(60.0, self.cfg["interval_min"] * 60)):
            try:
                self.check()
            except Exception as e:      # noqa: BLE001
                self.log(f"radar: {e}")

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="clipforge-radar", daemon=True)
            self.thread.start()
