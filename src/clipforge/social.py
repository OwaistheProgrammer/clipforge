"""Logins for networks that only search with an account (TikTok, Instagram), and their keyword search. The same
logged-in profile also posts clips (upload.py, «Posten» on the review page; YouTube is a login for that only).

The user logs in once in a browser window that ClipForge opens (Playwright with the installed Edge or Chrome, own
profile in <data>/browser, so the everyday browser is not touched). ClipForge never sees or stores a password: the
window keeps the network's login cookie in that profile, like any browser. A search opens the same profile without a
window, loads the network's own search page and reads the results the page itself loads (no private API keys).

Settings: [social] in config/pipeline.toml (browser channels, wait times) and [social.platforms.<key>] (login page,
login cookie, search page, which answers hold the results). State per platform in <data>/social.json.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote

DEFAULTS = {
    "channels": ["msedge", "chrome", "chromium"],   # installed Edge first, then Chrome; chromium = Playwright's own
    "login_timeout_s": 600,
    "close_after_login_s": 1,
    "search_wait_s": 12,
    "scrolls": 3,
    "platforms": {},                                 # [social.platforms.<key>] in config/pipeline.toml
}


def _merge(cfg: dict | None) -> dict:
    out = {**DEFAULTS, **(cfg or {})}
    out["platforms"] = {k: dict(v) for k, v in ((cfg or {}).get("platforms") or {}).items()}
    return out


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for x in o:
            yield from _walk(x)


# --- parsers: the JSON the networks' own search pages load ----------------------------------------------------
def tiktok_items(answers: list) -> list[dict]:
    out, seen = [], set()
    for a in answers:
        for d in _walk(a):
            if not (isinstance(d.get("author"), dict) and isinstance(d.get("stats"), dict) and d.get("id")
                    and d.get("createTime")):
                continue
            vid = str(d["id"])
            user = d["author"].get("uniqueId") or ""
            if vid in seen or not user:
                continue
            seen.add(vid)
            video = d.get("video") or {}
            out.append({"platform": "tiktok", "id": vid, "url": f"https://www.tiktok.com/@{user}/video/{vid}",
                        "title": (d.get("desc") or "").strip(), "channel": d["author"].get("nickname") or user,
                        "channel_url": f"https://www.tiktok.com/@{user}", "channel_id": None,
                        "views": int(d["stats"].get("playCount") or 0),
                        "likes": int(d["stats"].get("diggCount") or 0),
                        "comments": int(d["stats"].get("commentCount") or 0),
                        "duration": float(video.get("duration") or 0) or None,
                        "published": float(d["createTime"]), "thumb": video.get("cover") or None,
                        "type": "short", "live": False})
    return out


def instagram_items(answers: list) -> list[dict]:
    out, seen = [], set()
    for a in answers:
        for d in _walk(a):
            if not (d.get("code") and d.get("taken_at") and isinstance(d.get("user"), dict)):
                continue
            if d.get("media_type") != 2 and not d.get("video_duration"):      # videos (Reels) only
                continue
            code = str(d["code"])
            if code in seen:
                continue
            seen.add(code)
            views = d.get("play_count") or d.get("ig_play_count") or d.get("view_count")
            cands = ((d.get("image_versions2") or {}).get("candidates") or [{}])
            user = d["user"].get("username") or ""
            cap = d.get("caption") or {}
            out.append({"platform": "instagram", "id": code, "url": f"https://www.instagram.com/reel/{code}/",
                        "title": (cap.get("text") if isinstance(cap, dict) else "") or "",
                        "channel": d["user"].get("full_name") or user,
                        "channel_url": f"https://www.instagram.com/{user}/" if user else None, "channel_id": None,
                        "views": int(views) if views is not None else None,
                        "likes": d.get("like_count"), "comments": d.get("comment_count"),
                        "duration": float(d.get("video_duration") or 0) or None,
                        "published": float(d["taken_at"]), "thumb": cands[0].get("url"), "type": "short",
                        "live": False})
    return out


PARSERS = {"tiktok": tiktok_items, "instagram": instagram_items}


def _profile_pids(profile: Path) -> set[int]:
    """Processes of the browser started on this profile (its command line names the profile folder)."""
    import psutil
    key = str(profile).lower().replace("/", "\\")
    out = set()
    for pr in psutil.process_iter(["name", "cmdline"]):
        try:
            if (pr.info["name"] or "").lower() in ("msedge.exe", "chrome.exe") and                     any(key in str(a).lower().replace("/", "\\") for a in pr.info["cmdline"] or []):
                out.add(pr.pid)
        except (psutil.Error, OSError):
            continue
    return out


def hide_windows(profile: Path, stop: threading.Event, every_s: float = 0.3, max_s: float = 1800) -> None:
    """Windows: while a hidden (headless) search runs, hide any window of its browser that turns visible, so it never
    shows in the taskbar or Alt+Tab. Other OS: nothing to do."""
    import sys
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    end = time.time() + max_s
    pids: set[int] = set()
    n = 0
    while not stop.wait(every_s) and time.time() < end:
        if n % 10 == 0 or not pids:          # new browser processes start during the first seconds
            pids = _profile_pids(profile)
        n += 1

        def cb(h, _l):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(h):
                user32.ShowWindow(h, 0)       # SW_HIDE
            return True
        user32.EnumWindows(proc(cb), 0)


class Social:
    def __init__(self, data_dir: Path, cfg: dict | None = None, log=print):
        self.cfg = _merge(cfg)
        self.profile = Path(data_dir) / "browser"
        self.file = Path(data_dir) / "social.json"
        self.log = log
        self.lock = threading.Lock()          # one browser on the profile at a time
        self.login_thread: threading.Thread | None = None
        self.login_platform: str | None = None
        self.cancel = threading.Event()       # «Abbrechen» on the radar page

    # --- state
    def load(self) -> dict:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _set(self, platform: str, **kw) -> None:
        d = self.load()
        d[platform] = {**d.get(platform, {}), **kw}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    def logged_in(self, platform: str) -> bool:
        return bool(self.load().get(platform, {}).get("logged_in"))

    def view(self) -> dict:
        d = self.load()
        return {"login_open": self.login_platform,
                "platforms": [{"key": k, "name": p["name"], "logged_in": bool(d.get(k, {}).get("logged_in")),
                               "search": self.can_search(k),
                               "since": d.get(k, {}).get("since"), "error": d.get(k, {}).get("error")}
                              for k, p in self.cfg["platforms"].items()]}

    def can_search(self, platform: str) -> bool:
        return platform in PARSERS and bool(self.cfg["platforms"].get(platform, {}).get("search_url"))

    def logged_out(self, platform: str, error: str) -> None:
        """The network asked for a login again (e.g. during an upload): the page shows «Einloggen» again."""
        self._set(platform, logged_in=False, error=error)

    def run(self, fn, headless: bool = True):
        """fn(context) with the logged-in profile (one browser on it at a time); returns what fn returns."""
        from playwright.sync_api import sync_playwright
        with self._busy(), sync_playwright() as p:
            ctx = self._context(p, headless=headless)
            try:
                return fn(ctx)
            finally:
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001  (window closed by the user)
                    pass

    # --- browser
    def _context(self, p, headless: bool):
        self.profile.mkdir(parents=True, exist_ok=True)
        last: Exception | None = None
        args = ["--disable-blink-features=AutomationControlled"]
        if headless:                      # a hidden browser still has a window: far off screen, never shown
            args.append("--window-position=-32000,-32000")
        for ch in self.cfg["channels"]:
            try:
                kw = {} if ch == "chromium" else {"channel": ch}
                ctx = p.chromium.launch_persistent_context(
                    str(self.profile), headless=headless, viewport={"width": 1200, "height": 900}, args=args,
                    ignore_default_args=["--enable-automation"], **kw)   # Google refuses logins in "automated" browsers
            except Exception as e:      # noqa: BLE001  (browser missing: try the next one)
                last = e
                continue
            if headless:
                stop = threading.Event()
                threading.Thread(target=hide_windows, args=(self.profile, stop), name="clipforge-hide",
                                 daemon=True).start()
                ctx.on("close", lambda _c: stop.set())
            return ctx
        raise RuntimeError(f"Kein Browser gefunden (Edge oder Chrome): {str(last)[:160]}")

    def _has_cookie(self, ctx, plat: dict) -> bool:
        return any(c["name"] == plat["cookie"] and c["domain"].lstrip(".").endswith(plat["domain"]) and c["value"]
                   for c in ctx.cookies())

    # --- login: a window the user logs in with
    def start_login(self, platform: str) -> dict:
        if platform not in self.cfg["platforms"]:
            raise KeyError(platform)
        if self.login_thread and self.login_thread.is_alive():
            raise ValueError(f"Das Login-Fenster für {self.cfg['platforms'][self.login_platform]['name']} ist noch offen")
        self.login_platform = platform
        self.cancel.clear()
        self.login_thread = threading.Thread(target=self._login, args=(platform,), name="clipforge-login",
                                             daemon=True)
        self.login_thread.start()
        return self.view()

    def cancel_login(self) -> dict:
        """«Abbrechen»: the login window (and any popup it opened) closes within a second."""
        self.cancel.set()
        t = self.login_thread
        if t is not None:
            t.join(timeout=10)
        return self.view()

    def _login(self, platform: str) -> None:
        from playwright.sync_api import sync_playwright
        plat = self.cfg["platforms"][platform]
        try:
            with self.lock, sync_playwright() as p:
                ctx = self._context(p, headless=False)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.goto(plat["login_url"])
                    if self._wait_login(ctx, page, plat):
                        self._set(platform, logged_in=True, since=time.time(), error=None)
                        self.log(f"social: logged in to {platform}")
                    else:
                        self._set(platform, error=None)
                        self.log(f"social: login window of {platform} closed without login")
                finally:
                    try:
                        ctx.close()               # also closes popups (e.g. «Mit Google anmelden»)
                    except Exception:  # noqa: BLE001  (browser already gone)
                        pass
        except Exception as e:      # noqa: BLE001
            self._set(platform, error=str(e)[:200])
            self.log(f"social: login {platform}: {e}")
        finally:
            self.login_platform = None

    def _wait_login(self, ctx, page, plat: dict) -> bool:
        """True once the login cookie is there. False when the user closes the login window (X; a popup left open
        does not count), presses «Abbrechen», or after login_timeout_s."""
        end = time.time() + self.cfg["login_timeout_s"]
        while time.time() < end and not self.cancel.is_set():
            if page.is_closed() or not ctx.pages:
                return False
            try:
                if self._has_cookie(ctx, plat):
                    page.wait_for_timeout(self.cfg["close_after_login_s"] * 1000)   # the page saves its cookies
                    return True
                page.wait_for_timeout(500)    # lets Playwright notice a closed window (time.sleep would not)
            except Exception:  # noqa: BLE001  (window closed while waiting)
                return self._has_cookie_safe(ctx, plat)
        return False

    def _has_cookie_safe(self, ctx, plat: dict) -> bool:
        try:
            return self._has_cookie(ctx, plat)
        except Exception:  # noqa: BLE001  (browser gone)
            return False

    def logout(self, platform: str) -> dict:
        from playwright.sync_api import sync_playwright
        plat = self.cfg["platforms"][platform]
        with self._busy(), sync_playwright() as p:
            ctx = self._context(p, headless=True)
            try:
                ctx.clear_cookies(domain=plat["domain"])
                ctx.clear_cookies(domain="." + plat["domain"])
                ctx.clear_cookies(domain="www." + plat["domain"])
            finally:
                ctx.close()
        self._set(platform, logged_in=False, since=None, error=None)
        return self.view()

    def _busy(self):
        if not self.lock.acquire(timeout=60):
            raise ValueError("Das Login-Fenster ist noch offen, bitte zuerst schliessen")
        lock = self.lock

        class _Release:
            def __enter__(self):
                return None

            def __exit__(self, *a):
                lock.release()
        return _Release()

    # --- search: the network's own search page, without a window
    def search(self, query: str, platforms: list[str]) -> tuple[list[dict], dict[str, str]]:
        todo = [k for k in platforms if self.can_search(k) and self.logged_in(k)]
        if not todo:
            return [], {}
        from playwright.sync_api import sync_playwright
        results: list[dict] = []
        errors: dict[str, str] = {}
        with self._busy(), sync_playwright() as p:
            ctx = self._context(p, headless=True)
            try:
                for k in todo:
                    plat = self.cfg["platforms"][k]
                    try:
                        if not self._has_cookie(ctx, plat):
                            self._set(k, logged_in=False, error="Login abgelaufen, bitte neu einloggen")
                            errors[k] = "Login abgelaufen, bitte neu einloggen"
                            continue
                        got = PARSERS[k](self._answers(ctx, plat, query))
                        results += got
                        self.log(f"social: {k} {query!r}: {len(got)} videos")
                    except Exception as e:      # noqa: BLE001  (page changed, timeout)
                        errors[k] = str(e)[:160]
            finally:
                ctx.close()
        return results, errors

    def _answers(self, ctx, plat: dict, query: str) -> list:
        answers: list = []

        def on_response(r):
            if any(a in r.url for a in plat["answers"]) and "json" in (r.headers.get("content-type") or ""):
                try:
                    answers.append(r.json())
                except Exception:  # noqa: BLE001  (body gone after a navigation)
                    pass
        page = ctx.new_page()
        try:
            page.on("response", on_response)
            page.goto(plat["search_url"].format(q=quote(query)), wait_until="domcontentloaded")
            wait = self.cfg["search_wait_s"]
            end = time.time() + wait
            while time.time() < end and not answers:
                page.wait_for_timeout(500)
            for _ in range(int(self.cfg["scrolls"])):         # more results load while scrolling
                page.mouse.wheel(0, 4000)
                page.wait_for_timeout(1500)
        finally:
            page.close()
        return answers
