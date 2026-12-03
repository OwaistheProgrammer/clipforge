"""«Posten»: upload a finished clip to the person's own channel (YouTube Shorts, TikTok, Instagram Reels).

The upload runs in the browser profile the person logged in with (social.py, own profile in <data>/browser): the
network's own upload page is filled in like by hand (video, title, text, hashtags) and published. No developer app,
no API key, no paid service. It starts only from a click on the review page, with the text the person checked there.
The new post's link is saved like «Gepostet» (posts.py), so its numbers are fetched later.

Settings: [upload] in config/pipeline.toml (per target: network login, upload page, selectors, text limits).
A task: {"id", "job_id", "clip_id", "target", "network", "status": running|done|error, "step", "url", "error",
"started", "finished"}; kept in memory (the last [upload] keep_tasks).
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

DEFAULTS = {"headless": False, "timeout_s": 900, "step_timeout_s": 90, "keep_tasks": 50, "targets": {}}


class NotLoggedIn(RuntimeError):
    pass


def merge(cfg: dict | None) -> dict:
    out = {**DEFAULTS, **(cfg or {})}
    out["targets"] = {k: dict(v) for k, v in ((cfg or {}).get("targets") or {}).items() if v.get("network") in DRIVERS}
    return out


def clean_tags(tags) -> list[str]:
    """'#a #b, c' or ['#a', 'b'] -> ['a', 'b', 'c'] (no '#', no spaces, no doubles)."""
    if isinstance(tags, str):
        tags = re.split(r"[\s,]+", tags)
    out = []
    for t in tags or []:
        t = re.sub(r"[^\w]", "", str(t).strip().lstrip("#"), flags=re.UNICODE)
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    if limit <= 0 or len(text) <= limit:
        return text if limit > 0 else ""
    head = text[:limit - 1]
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,.;:-") + "…"


def compose(target_cfg: dict, title: str, description: str, tags) -> dict:
    """What goes into the network's fields. YouTube: {"title", "description"} (tags at the end of the description).
    TikTok and Instagram have one text field: {"caption", "tags"} (title, text; tags typed after it, one by one)."""
    title = " ".join((title or "").split())
    description = (description or "").strip()
    tags = clean_tags(tags)
    tag_line = " ".join(f"#{t}" for t in tags)
    if target_cfg.get("network") == "youtube":
        title = re.sub(r"[<>]", "", title)            # YouTube refuses < and > in titles
        title = _cut(title or description, int(target_cfg.get("title_max", 100)))
        limit = int(target_cfg.get("desc_max", 5000))
        room = limit - (len(tag_line) + 2 if tag_line else 0)
        desc = "\n\n".join(x for x in (_cut(description, room), tag_line) if x)
        return {"title": title, "description": desc[:limit]}
    limit = int(target_cfg.get("caption_max", 2200))
    while tags and len(" ".join(f"#{t}" for t in tags)) > limit // 2:     # tags never take more than half
        tags = tags[:-1]
    tag_len = len(" ".join(f"#{t}" for t in tags)) + (1 if tags else 0)
    if title and description.startswith(title):     # the text already starts with the title
        title = ""
    text = "\n\n".join(x for x in (title, description) if x)
    return {"caption": _cut(text, limit - tag_len - 2) + ("\n\n" if tags and text else ""), "tags": tags}


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for x in o:
            yield from walk(x)


def tiktok_link(answers: list, username: str | None = None) -> str | None:
    """Link of the new TikTok post from the answers the upload page loaded (item id + user name)."""
    item = user = None
    for a in answers:
        for d in walk(a):
            for k in ("item_id", "aweme_id"):
                v = d.get(k)
                if v and re.fullmatch(r"\d{10,}", str(v)):
                    item = str(v)
            u = d.get("uniqueId") or d.get("unique_id")
            if isinstance(u, str) and u:
                user = u
    user = username or user
    if item and user:
        return f"https://www.tiktok.com/@{user}/video/{item}"
    return None


def instagram_link(answers: list) -> str | None:
    """Link of the new reel from the answer of Instagram's «Teilen» (media.code)."""
    for a in answers:
        for d in walk(a):
            m = d.get("media")
            if isinstance(m, dict) and m.get("code"):
                return f"https://www.instagram.com/reel/{m['code']}/"
    return None


# --- drivers: one per network, fill the network's own upload page ------------------------------------------------
def _check_login(page, c: dict, network: str) -> None:
    if any(h in page.url for h in c.get("login_hosts", [])):
        raise NotLoggedIn(network)


def _set_text(page, box, text: str) -> None:
    """Replace the content of a text box (contenteditable) with text."""
    box.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    if text:
        page.keyboard.insert_text(text)


def _by_labels(page, role: str, labels: list[str], exact: bool = True):
    pat = "|".join(re.escape(x) for x in labels)
    return page.get_by_role(role, name=re.compile(rf"^\s*({pat})\s*$" if exact else pat, re.I))


def youtube(ctx, video: Path, text: dict, c: dict, step: Callable[[str], None], timeout_s: float, wait_ms: int) -> str:
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(wait_ms)
    pending: set = set()
    final = {"done": False, "seen": False}
    hosts = c.get("upload_hosts", [])

    def on_request(r):
        if any(h in r.url for h in hosts) and r.method in ("POST", "PUT"):
            pending.add(r)
            final["seen"] = True

    def on_done(r):
        pending.discard(r)
        try:
            resp = r.response()
            if resp is not None and (resp.headers.get("x-goog-upload-status") or "").lower() == "final":
                final["done"] = True
        except Exception:  # noqa: BLE001  (response gone)
            pass
    page.on("request", on_request)
    page.on("requestfinished", on_done)
    page.on("requestfailed", lambda r: pending.discard(r))

    step("YouTube Studio öffnen")
    page.goto(c["upload_url"])
    page.wait_for_load_state("domcontentloaded")
    _check_login(page, c, "youtube")
    step("Video hochladen")
    page.locator(c["file_input"]).first.set_input_files(str(video))
    step("Titel und Text eintragen")
    _set_text(page, page.locator(c["title_box"]).first, text["title"])
    _set_text(page, page.locator(c["desc_box"]).first, text["description"])
    page.locator(c["not_for_kids"]).first.click()
    link = page.locator(c["link"]).first
    link.wait_for()
    url = (link.get_attribute("href") or "").strip()
    for _ in range(int(c.get("next_clicks", 3))):
        page.locator(c["next_button"]).first.click()
        page.wait_for_timeout(800)
    page.locator(c["visibility_radio"].format(v=c.get("visibility", "PUBLIC"))).first.click()
    step("Warten, bis das Video ganz hochgeladen ist")
    end = time.time() + timeout_s
    quiet_since = None
    while time.time() < end:
        if final["done"]:
            break
        if final["seen"] and not pending:            # no "final" answer seen: 10 s without upload traffic
            quiet_since = quiet_since or time.time()
            if time.time() - quiet_since > 10:
                break
        else:
            quiet_since = None
        page.wait_for_timeout(1000)
    else:
        raise TimeoutError("Das Hochladen hat zu lange gedauert")
    step("Veröffentlichen")
    page.locator(c["done_button"]).first.click()
    page.wait_for_timeout(4000)                     # YouTube saves the details
    if not url.startswith("http"):
        raise RuntimeError("Veröffentlicht, aber der Link wurde nicht gefunden")
    return url


def tiktok(ctx, video: Path, text: dict, c: dict, step: Callable[[str], None], timeout_s: float, wait_ms: int) -> str:
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(wait_ms)
    answers: list = []

    def on_response(r):
        if "json" in (r.headers.get("content-type") or "") and "tiktok" in r.url:
            try:
                answers.append(r.json())
            except Exception:  # noqa: BLE001
                pass
    page.on("response", on_response)

    step("TikTok Studio öffnen")
    page.goto(c["upload_url"])
    page.wait_for_load_state("domcontentloaded")
    _check_login(page, c, "tiktok")
    step("Video hochladen")
    page.locator(c["file_input"]).first.set_input_files(str(video))
    step("Text und Hashtags eintragen")
    box = page.locator(c["caption_box"]).first
    _set_text(page, box, text["caption"])
    for t in text.get("tags", []):
        page.keyboard.type(f"#{t}", delay=40)
        page.wait_for_timeout(int(c.get("tag_wait_ms", 900)))
        page.keyboard.press("Space")
    step("Warten, bis das Video ganz hochgeladen ist")
    btn = page.locator(c["post_button"]).first
    end = time.time() + timeout_s
    while time.time() < end:
        if btn.is_visible() and btn.is_enabled() and btn.get_attribute("aria-disabled") != "true" \
                and btn.get_attribute("data-disabled") != "true":
            break
        page.wait_for_timeout(1000)
    else:
        raise TimeoutError("Das Hochladen hat zu lange gedauert")
    step("Veröffentlichen")
    answers.clear()
    btn.click()
    confirm = page.locator(c["confirm_button"]).first
    try:
        confirm.wait_for(timeout=5000)
        confirm.click()
    except Exception:  # noqa: BLE001  (no question: fine)
        pass
    end = time.time() + timeout_s
    while time.time() < end and not any(u in page.url for u in c.get("done_urls", [])):
        if tiktok_link(answers):
            break
        page.wait_for_timeout(1000)
    url = tiktok_link(answers)
    if url:
        return url
    step("Link suchen")
    page.goto(c["content_url"])
    a = page.locator("a[href*='/video/']").first
    a.wait_for()
    href = a.get_attribute("href") or ""
    if href.startswith("/"):
        href = "https://www.tiktok.com" + href
    if not href.startswith("http"):
        raise RuntimeError("Gepostet, aber der Link wurde nicht gefunden")
    return href


def instagram(ctx, video: Path, text: dict, c: dict, step: Callable[[str], None], timeout_s: float,
              wait_ms: int) -> str:
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(wait_ms)
    answers: list = []

    def on_response(r):
        if any(a in r.url for a in c.get("answers", [])) and "json" in (r.headers.get("content-type") or ""):
            try:
                answers.append(r.json())
            except Exception:  # noqa: BLE001
                pass
    page.on("response", on_response)

    def click_if(loc, ms: int = 3000) -> bool:
        try:
            loc.first.wait_for(timeout=ms)
            loc.first.click()
            return True
        except Exception:  # noqa: BLE001
            return False

    step("Instagram öffnen")
    page.goto(c["upload_url"])
    page.wait_for_load_state("domcontentloaded")
    _check_login(page, c, "instagram")
    step("Neuen Beitrag öffnen")
    if not click_if(_by_labels(page, "link", c["create_labels"], exact=False), wait_ms):
        raise RuntimeError("Knopf «Neuer Beitrag» nicht gefunden")
    file_input = page.locator(c["file_input"]).first
    try:
        file_input.wait_for(state="attached", timeout=4000)
    except Exception:  # noqa: BLE001  (newer menu: «Erstellen» → «Beitrag»)
        click_if(_by_labels(page, "link", c["post_labels"], exact=False))
        file_input.wait_for(state="attached")
    step("Video hochladen")
    file_input.set_input_files(str(video))
    click_if(_by_labels(page, "button", c["ok_labels"]))
    for _ in range(2):                                  # crop → edit → text
        if not click_if(_by_labels(page, "button", c["next_labels"]), wait_ms):
            raise RuntimeError("Knopf «Weiter» nicht gefunden")
        page.wait_for_timeout(1000)
    step("Text und Hashtags eintragen")
    caption = text["caption"] + " ".join(f"#{t}" for t in text.get("tags", []))
    _set_text(page, page.locator(c["caption_box"]).first, caption)
    step("Veröffentlichen (Instagram lädt das Video jetzt hoch)")
    if not click_if(_by_labels(page, "button", c["share_labels"]), wait_ms):
        raise RuntimeError("Knopf «Teilen» nicht gefunden")
    end = time.time() + timeout_s
    while time.time() < end:
        url = instagram_link(answers)
        if url:
            page.wait_for_timeout(2000)
            return url
        page.wait_for_timeout(1000)
    raise TimeoutError("Instagram hat das Teilen nicht bestätigt")


DRIVERS = {"youtube": youtube, "tiktok": tiktok, "instagram": instagram}


class Uploads:
    """Runs one upload at a time in a thread. run_browser(fn, headless) -> fn(context) (social.Social.run);
    add_post(job_id, clip_id, url, candidate_id) saves the link (posts.Posts.add)."""

    def __init__(self, cfg: dict | None, social, add_post: Callable, labels: dict[str, str] | None = None,
                 log=print, drivers: dict | None = None):
        self.cfg = merge(cfg)
        self.social = social
        self.add_post = add_post
        self.labels = labels or {}
        self.log = log
        self.drivers = drivers or DRIVERS
        self.tasks: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None

    def targets(self) -> list[dict]:
        nets = {p["key"]: p for p in self.social.view()["platforms"]}
        return [{"name": k, "label": self.labels.get(k, k), "network": t["network"],
                 "network_name": nets.get(t["network"], {}).get("name", t["network"]),
                 "logged_in": bool(nets.get(t["network"], {}).get("logged_in")),
                 "title": t["network"] == "youtube"}
                for k, t in self.cfg["targets"].items()]

    def view(self) -> dict:
        running = next((t for t in self.tasks.values() if t["status"] == "running"), None)
        return {"targets": self.targets(), "running": running, "login_open": self.social.view().get("login_open")}

    def get(self, task_id: str) -> dict:
        return self.tasks[task_id]

    def for_clip(self, job_id: str, clip_id: str) -> list[dict]:
        return [t for t in self.tasks.values() if t["job_id"] == job_id and t["clip_id"] == clip_id]

    def start(self, job_id: str, clip_id: str, candidate_id: str | None, target: str, video: Path,
              title: str, description: str, tags) -> dict:
        if target not in self.cfg["targets"]:
            raise KeyError(target)
        c = self.cfg["targets"][target]
        if not self.social.logged_in(c["network"]):
            raise PermissionError(f"Bitte zuerst bei {self.targets_by_name()[target]['network_name']} einloggen")
        if not Path(video).is_file():
            raise FileNotFoundError("Das Video dieses Clips ist nicht da (zuerst rendern)")
        text = compose(c, title, description, tags)
        if not (text.get("title") or text.get("caption") or text.get("tags")):
            raise ValueError("Bitte einen Text eingeben")
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                raise RuntimeError("Es wird gerade schon ein Clip gepostet")
            task = {"id": secrets.token_hex(4), "job_id": job_id, "clip_id": clip_id, "target": target,
                    "network": c["network"], "status": "running", "step": "Browser starten", "url": None,
                    "error": None, "post": None, "started": time.time(), "finished": None}
            self.tasks[task["id"]] = task
            self._trim()
            self.thread = threading.Thread(target=self._run, args=(task, c, Path(video), text, candidate_id),
                                           name="clipforge-upload", daemon=True)
            self.thread.start()
        return task

    def targets_by_name(self) -> dict[str, dict]:
        return {t["name"]: t for t in self.targets()}

    def _trim(self) -> None:
        done = [k for k, t in self.tasks.items() if t["status"] != "running"]
        for k in done[:max(0, len(self.tasks) - int(self.cfg["keep_tasks"]))]:
            self.tasks.pop(k, None)

    def _run(self, task: dict, c: dict, video: Path, text: dict, candidate_id: str | None) -> None:
        def step(s: str) -> None:
            task["step"] = s
            self.log(f"upload {task['target']} {task['clip_id']}: {s}")
        drive = self.drivers[c["network"]]
        wait_ms = int(float(self.cfg["step_timeout_s"]) * 1000)
        try:
            url = self.social.run(lambda ctx: drive(ctx, video, text, c, step, float(self.cfg["timeout_s"]), wait_ms),
                                  headless=bool(self.cfg["headless"]))
            task["url"] = url
            try:
                task["post"] = self.add_post(task["job_id"], task["clip_id"], url, candidate_id)
            except ValueError as e:              # link not recognised: the post is online all the same
                task["error"] = f"Online, aber nicht gespeichert: {e}"
            task["status"] = "done"
            task["step"] = "Fertig"
        except NotLoggedIn:
            self.social.logged_out(c["network"], "Login abgelaufen, bitte neu einloggen")
            task.update(status="error", error="Nicht mehr eingeloggt. Bitte neu einloggen und nochmals posten.")
        except Exception as e:      # noqa: BLE001  (page changed, timeout, window closed by the person)
            msg = str(e).splitlines()[0][:240] if str(e) else type(e).__name__
            if "closed" in msg.lower():
                msg = "Das Browser-Fenster wurde geschlossen"
            task.update(status="error", error=msg)
            self.log(f"upload {task['target']} {task['clip_id']}: {e}")
        finally:
            task["finished"] = time.time()

