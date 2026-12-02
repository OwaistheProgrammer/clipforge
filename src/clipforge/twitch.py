"""Twitch signals (M15): chat activity and viewer clips of a past broadcast (VOD), without an account or key.

Both come from Twitch's public web GraphQL endpoint (the one the Twitch website uses):
- chat: the chat is sampled every `chat_step_s` seconds (one page of about 60 messages each); the page's message
  count over the time it covers is the chat speed there. A spike against the stream's usual speed = a reaction.
- clips: viewers' clips of this VOD with their start in the VOD, length and views. Many/popular clips = a highlight.
Only for twitch.tv VOD links; local files and other platforms never go online here.
"""

from __future__ import annotations

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import httpx
import numpy as np

GQL = "https://gql.twitch.tv/gql"
WEB_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"      # the public client id of the twitch.tv website
CHAT_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
CLIPS_QUERY = ("query($id: ID!, $after: Cursor) { video(id: $id) { clips(first: 100, after: $after) { "
               "edges { cursor node { id title viewCount durationSeconds videoOffsetSeconds } } "
               "pageInfo { hasNextPage } } } }")


def vod_id(url: str | None, video_id: str | None = None) -> str | None:
    """The numeric VOD id of a twitch.tv/videos/<id> (or /<channel>/v/<id>) link, else None."""
    if url:
        u = urlparse(url.strip())
        host = (u.hostname or "").lower()
        if host == "twitch.tv" or host.endswith(".twitch.tv"):
            m = re.search(r"/(?:videos|v)/(\d+)", u.path)
            if m:
                return m.group(1)
            return None
    if video_id and re.fullmatch(r"v\d{6,}", video_id):
        return video_id[1:]
    return None


def _post(client: httpx.Client, body) -> dict | list:
    r = client.post(GQL, content=json.dumps(body), headers={"Client-Id": WEB_CLIENT_ID, "Content-Type": "text/plain"})
    r.raise_for_status()
    return r.json()


def chat_page(client: httpx.Client, vid: str, offset: int) -> list[float]:
    """Message times (seconds in the VOD) of the chat page that starts at offset."""
    body = [{"operationName": "VideoCommentsByOffsetOrCursor",
             "variables": {"videoID": vid, "contentOffsetSeconds": int(offset)},
             "extensions": {"persistedQuery": {"version": 1, "sha256Hash": CHAT_HASH}}}]
    data = _post(client, body)[0].get("data") or {}
    edges = ((data.get("video") or {}).get("comments") or {}).get("edges") or []
    return [float(e["node"]["contentOffsetSeconds"]) for e in edges if e.get("node")]


def page_rate(times: list[float], offset: float, step_s: float) -> float:
    """Messages per second around offset from one page. A page that covers less than step_s seconds is a busy
    chat (rate = count/covered); an empty page or one far after offset means a quiet chat."""
    t = [x for x in times if x >= offset - 1]
    if not t:
        return 0.0
    span = max(t) - min(offset, min(t))
    return len(t) / max(span, 1.0)


def chat_rates(vid: str, duration_s: float, step_s: float = 20.0, workers: int = 6, timeout: float = 20.0,
               client: httpx.Client | None = None) -> list[tuple[float, float]]:
    """(offset, messages per second) every step_s seconds over the VOD."""
    offsets = list(np.arange(0, max(duration_s - 1, 1), step_s))
    own = client is None
    client = client or httpx.Client(timeout=timeout)
    try:
        def one(off):
            try:
                return off, page_rate(chat_page(client, vid, off), off, step_s)
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                return off, None
        with ThreadPoolExecutor(max_workers=workers) as ex:
            got = list(ex.map(one, offsets))
    finally:
        if own:
            client.close()
    return [(float(o), r) for o, r in got if r is not None]


def vod_clips(vid: str, max_pages: int = 20, timeout: float = 20.0,
              client: httpx.Client | None = None) -> list[dict]:
    """Viewer clips of the VOD: {"start", "duration", "views", "title"} (start in seconds of the VOD)."""
    own = client is None
    client = client or httpx.Client(timeout=timeout)
    out, after = [], None
    try:
        for _ in range(max_pages):
            d = _post(client, {"query": CLIPS_QUERY, "variables": {"id": vid, "after": after}})
            clips = (((d.get("data") or {}).get("video") or {}).get("clips")) or {}
            edges = clips.get("edges") or []
            for e in edges:
                n = e.get("node") or {}
                if n.get("videoOffsetSeconds") is None:
                    continue
                out.append({"start": float(n["videoOffsetSeconds"]), "duration": float(n.get("durationSeconds") or 30),
                            "views": int(n.get("viewCount") or 0), "title": n.get("title") or ""})
            if not (clips.get("pageInfo") or {}).get("hasNextPage") or not edges:
                break
            after = edges[-1].get("cursor")
    finally:
        if own:
            client.close()
    return out


def chat_series(rates: list[tuple[float, float]], duration_s: float, delay_s: float = 6.0, baseline_s: float = 1800.0,
                peak: float = 3.0) -> list[float]:
    """Per second 0..1: chat speed against the usual speed of the last/next baseline_s seconds (rolling median),
    moved back by delay_s (chat reacts a few seconds after the moment). peak x the usual speed = 1."""
    n = int(math.ceil(duration_s))
    if not rates or n <= 0:
        return []
    xs = np.array([o for o, _ in rates])
    ys = np.array([r for _, r in rates])
    per_s = np.interp(np.arange(n) + delay_s, xs, ys, left=ys[0], right=ys[-1])
    step = max(1, int(round(xs[1] - xs[0]))) if len(xs) > 1 else 1
    half = max(1, int(baseline_s / step / 2))
    base = np.array([np.median(ys[max(0, i - half):i + half + 1]) for i in range(len(ys))])
    base_s = np.interp(np.arange(n) + delay_s, xs, base, left=base[0], right=base[-1])
    floor = max(float(np.median(ys)) * 0.25, 1e-3)          # very quiet parts must not explode
    rel = per_s / np.maximum(base_s, floor)
    return [round(float(v), 4) for v in np.clip((rel - 1.0) / max(peak - 1.0, 1e-6), 0.0, 1.0)]


def clip_series(clips: list[dict], duration_s: float) -> list[float]:
    """Per second 0..1: how many (and how popular) viewer clips cover this second."""
    n = int(math.ceil(duration_s))
    if not clips or n <= 0:
        return []
    s = np.zeros(n)
    for c in clips:
        a = max(0, int(c["start"]))
        b = min(n, int(math.ceil(c["start"] + c["duration"])))
        s[a:b] += 1.0 + math.log1p(c["views"])
    top = float(s.max())
    return [round(float(v), 4) for v in (s / top if top > 0 else s)]
