"""Posted clips and their real numbers (M17): the person pastes the link of a post, ClipForge fetches views, likes
and comments after [learn] stats_days days (yt-dlp, no download, no account). Platforms that block this (often
Instagram) get the numbers typed in by hand. Kept in <data>/posts.json.

A post: {"id", "job_id", "clip_id", "candidate_id", "platform", "url", "added", "stats": [{"t", "day", "views",
"likes", "comments", "manual"}], "error"}.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from .stages.ingest import platform_of

DEFAULTS = {"stats_days": [1, 3, 7], "poll_min": 60, "timeout_s": 30}
PLATFORMS = ("youtube", "tiktok", "instagram", "x", "twitch", "kick")


def fetch_stats(url: str, timeout_s: float = 30) -> dict:
    """{"views", "likes", "comments"} of a public post (yt-dlp metadata only)."""
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": timeout_s,
            "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as y:
        d = y.extract_info(url, download=False)
    out = {"views": d.get("view_count"), "likes": d.get("like_count"), "comments": d.get("comment_count")}
    if out["views"] is None:
        raise ValueError("keine Aufrufe gefunden (Plattform zeigt sie ohne Login nicht)")
    return out


class Posts:
    def __init__(self, data_dir: Path, cfg: dict | None = None, fetch: Callable[[str], dict] | None = None, log=print):
        self.file = Path(data_dir) / "posts.json"
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.fetch = fetch or (lambda url: fetch_stats(url, self.cfg["timeout_s"]))
        self.log = log
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    def load(self) -> list[dict]:
        try:
            return list(json.loads(self.file.read_text(encoding="utf-8")).get("posts", []))
        except (OSError, ValueError):
            return []

    def save(self, posts: list[dict]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"posts": posts}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def for_job(self, job_id: str) -> list[dict]:
        return [p for p in self.load() if p["job_id"] == job_id]

    def add(self, job_id: str, clip_id: str, url: str, candidate_id: str | None = None) -> dict:
        url = (url or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("Bitte den ganzen Link des Posts einfügen (https://…)")
        platform = platform_of(url)
        if platform not in PLATFORMS:
            raise ValueError("Link nicht erkannt: YouTube, TikTok, Instagram, X, Twitch oder Kick")
        with self.lock:
            posts = self.load()
            for p in posts:
                if p["url"] == url:
                    if p["job_id"] == job_id and p["clip_id"] == clip_id:
                        return p
                    raise ValueError("Dieser Link gehört schon zu einem anderen Clip")
            post = {"id": secrets.token_hex(4), "job_id": job_id, "clip_id": clip_id, "candidate_id": candidate_id,
                    "platform": platform, "url": url, "added": time.time(), "stats": [], "error": None}
            posts.append(post)
            self.save(posts)
        return post

    def remove(self, post_id: str) -> None:
        with self.lock:
            posts = self.load()
            keep = [p for p in posts if p["id"] != post_id]
            if len(keep) == len(posts):
                raise KeyError(post_id)
            self.save(keep)

    def set_stats(self, post_id: str, views: int, likes: int | None = None, comments: int | None = None,
                  now: float | None = None) -> dict:
        """Numbers typed in by hand (for platforms that block fetching)."""
        if views is None or int(views) < 0:
            raise ValueError("Aufrufe fehlen")
        now = time.time() if now is None else now
        with self.lock:
            posts = self.load()
            p = self._get(posts, post_id)
            day = (now - p["added"]) / 86400
            p["stats"].append({"t": now, "day": round(day, 2), "views": int(views),
                               "likes": None if likes is None else int(likes),
                               "comments": None if comments is None else int(comments), "manual": True})
            p["error"] = None
            self.save(posts)
            return p

    @staticmethod
    def _get(posts: list[dict], post_id: str) -> dict:
        for p in posts:
            if p["id"] == post_id:
                return p
        raise KeyError(post_id)

    def due(self, p: dict, now: float) -> bool:
        """A checkpoint day (1, 3, 7) has passed that has no numbers yet."""
        age = (now - p["added"]) / 86400
        done = {m for s in p["stats"] for m in s.get("marks", [s.get("mark")])}
        return any(age >= d and d not in done for d in self.cfg["stats_days"])

    def refresh(self, post_id: str | None = None, now: float | None = None) -> int:
        """Fetch numbers of due posts (or of one post right now). Returns how many were updated."""
        now = time.time() if now is None else now
        with self.lock:
            posts = self.load()
            todo = [p for p in posts if p["id"] == post_id] if post_id else [p for p in posts if self.due(p, now)]
        if post_id and not todo:
            raise KeyError(post_id)
        n = 0
        for p in todo:
            try:
                st = self.fetch(p["url"])
                err = None
            except Exception as e:      # noqa: BLE001  (yt-dlp raises many kinds; one post must not stop the rest)
                st, err = None, str(e)[:200]
            with self.lock:
                posts = self.load()
                try:
                    q = self._get(posts, p["id"])
                except KeyError:
                    continue
                age = (now - q["added"]) / 86400
                if st:
                    done = {m for s in q["stats"] for m in s.get("marks", [s.get("mark")])}
                    marks = [d for d in self.cfg["stats_days"] if age >= d and d not in done]
                    # a late fetch (PC was off) stands for every checkpoint it passed, not only the last
                    q["stats"].append({"t": now, "day": round(age, 2), "mark": max(marks) if marks else None,
                                       "marks": marks, **st, "manual": False})
                    q["error"] = None
                    n += 1
                else:
                    q["error"] = err
                self.save(posts)
        return n

    def _loop(self) -> None:
        while not self.stop.wait(max(60.0, self.cfg["poll_min"] * 60)):
            try:
                self.refresh()
            except Exception as e:      # noqa: BLE001
                self.log(f"posts: {e}")

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="clipforge-posts", daemon=True)
            self.thread.start()


def latest(p: dict) -> dict | None:
    return p["stats"][-1] if p["stats"] else None


def views_at(p: dict, day: float = 7.0) -> int | None:
    """Views closest to `day` days (the last one before it, else the first after it)."""
    st = sorted(p["stats"], key=lambda s: s["day"])
    before = [s for s in st if s["day"] <= day + 0.5]
    pick = before[-1] if before else (st[0] if st else None)
    return None if pick is None else pick.get("views")
