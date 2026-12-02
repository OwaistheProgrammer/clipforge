"""MCP server (M14b): let an AI assistant (Claude Desktop, Claude Code, Cursor, ...) drive ClipForge.

    uv run clipforge mcp                 # stdio (the assistant starts it; see docs/MCP.md)
    uv run clipforge mcp --http          # streamable HTTP on 127.0.0.1:8770/mcp

It is a thin client of the review server (clipforge ui): videos go into the same queue, so only one heavy task
runs at a time and the review page shows everything. If the review server is not running, the first tool call
starts it in the background. Nothing here sends keys anywhere; the AI that picks clips is the one chosen in
`clipforge setup`, not the assistant that calls these tools.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from typing import Literal

import httpx

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

INSTRUCTIONS = """ClipForge turns long videos (YouTube, Twitch, Kick, TikTok, X, Instagram links or local files)
into short vertical clips with captions. Typical flow: add_videos -> queue_status until the task is done
(a 20-minute video takes about 5-10 minutes) -> get_clips -> review_clip (accept/reject, rename) ->
render_job for changes -> the person downloads the files from the review page (open_review_page).
Only one heavy task runs at a time; never add the same video twice. Times are in seconds of the source video."""

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)


class Ui:
    """The review server this MCP server talks to. Errors are ToolError: the assistant sees the reason."""

    def __init__(self, port: int, start: bool = True, data_dir: str | None = None) -> None:
        self.port, self.start, self.data_dir = port, start, data_dir
        self.base = f"http://127.0.0.1:{port}"

    def _up(self) -> bool:
        try:
            return httpx.get(f"{self.base}/api/queue", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    def ensure(self) -> None:
        if self._up():
            return
        if not self.start:
            raise ToolError(f"Die Prüfliste läuft nicht (Port {self.port}). Bitte starten: uv run clipforge ui")
        args = [sys.executable, "-m", "clipforge.cli"]
        if self.data_dir:
            args += ["--data-dir", self.data_dir]
        args += ["ui", "--no-browser", "--port", str(self.port)]
        flags = 0
        if os.name == "nt":       # keeps running when the assistant closes this MCP server
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        # stdin/stdout must not be shared: stdout is the MCP channel
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=os.name != "nt")
        for _ in range(60):
            time.sleep(0.5)
            if self._up():
                return
        raise ToolError("Die Prüfliste startet nicht. Im Terminal testen: uv run clipforge ui")

    def call(self, method: str, path: str, **kw):
        self.ensure()
        r = httpx.request(method, f"{self.base}{path}", timeout=60, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:300]
            raise ToolError(f"{r.status_code}: {detail}")
        return r.json()

    def url(self, path: str) -> str:
        return f"{self.base}{path}" if path else ""


def build(port: int = 8765, start_ui: bool = True, data_dir: str | None = None) -> MCPServer:
    ui = Ui(port, start_ui, data_dir)
    mcp = MCPServer("clipforge", title="ClipForge", instructions=INSTRUCTIONS, version="0.14")

    @mcp.tool(annotations=WRITE)
    def add_videos(sources: list[str], profile: Literal["fast", "balanced", "quality"] | None = None,
                   clips: int | None = None, platforms: list[str] | None = None,
                   variant: Literal["short", "medium", "long"] | None = None, series: bool | None = None,
                   captions: bool | None = None, hook: bool | None = None, style: str | None = None,
                   language: str | None = None, tight_cut: bool | None = None,
                   brand: bool | None = None, subs: str | None = None, collection: bool | None = None,
                   hook_style: Literal["box", "card", "impact"] | None = None,
                   progress_bar: bool | None = None,
                   depth: Literal["off", "blur", "title", "both"] | None = None,
                   parts: int | None = None, parts_from: str | None = None, parts_to: str | None = None,
                   content: Literal["auto", "talk", "gameplay"] | None = None) -> dict:
        """Queue one or more videos (links or full file paths on this computer) to be clipped.

        Options are optional: profile (fast/balanced/quality), clips (max finished clips), platforms
        (e.g. ["tiktok", "shorts", "reels"]: formats and safe zones), variant (clip length short/medium/long),
        series (multi-part stories), captions, hook (title text at the start), style (default/clean/pop/minimal),
        language (e.g. "de"; default: detected), tight_cut (cut long pauses out), brand (logo + outro on/off), collection (also one best-of video),
        hook_style (box/card/impact), progress_bar (thin bar over the clip),
        depth (off/blur: soft background/title: hook behind the person/both), subs (full path of
        an own .srt/.vtt file used instead of Whisper; only for a single video), parts (seconds per part: cut the
        whole video in order into Part 1/N, Part 2/N ... instead of picking moments; parts_from / parts_to limit the
        range, seconds or "m:ss"), content (auto/talk/gameplay: game videos like Roblox or Minecraft get
        action + reaction moments and facecam on top, game below). Returns the task ids; poll queue_status for progress."""
        opts = {k: v for k, v in dict(profile=profile, clips=clips, platforms=platforms, variant=variant,
                                       series=series, captions=captions, hook=hook, style=style,
                                       language=language, tight_cut=tight_cut, brand=brand, subs=subs, collection=collection,
                                       hook_style=hook_style, progress_bar=progress_bar, depth=depth, parts=parts,
                                       parts_from=parts_from, parts_to=parts_to, content=content).items() if v is not None}
        r = ui.call("POST", "/api/jobs", json={"sources": sources, "options": opts})
        return {"queued": r["task_ids"], "already_waiting": r["already_queued"],
                "review_page": ui.url("/")}

    @mcp.tool(annotations=READ)
    def queue_status(limit: int = 15) -> dict:
        """What runs, what waits (in order) and what finished recently. A task's job_id leads to get_clips."""
        q = ui.call("GET", "/api/queue")
        tasks = [{k: t.get(k) for k in ("task_id", "kind", "state", "step", "position", "job_id", "error", "note")}
                 | {"title": t.get("job_title") or t.get("label"), "last_log": (t.get("log") or [""])[-1]}
                 for t in q["tasks"][:max(1, min(limit, 100))]]
        return {"paused": q["paused"], "tasks": tasks}

    @mcp.tool(annotations=READ)
    def list_jobs(limit: int = 10) -> list[dict]:
        """Videos already processed, newest first, with how many clips wait for a decision."""
        jobs = ui.call("GET", "/api/jobs")[:max(1, min(limit, 100))]
        return [{k: j.get(k) for k in ("job_id", "title", "source", "duration_s", "language", "clips", "moments",
                                       "pending", "state", "created_at")} for j in jobs]

    @mcp.tool(annotations=READ)
    def get_clips(job_id: str) -> dict:
        """The clips of one video: title, reason, score, times, review state, quality issues and video links."""
        j = ui.call("GET", f"/api/jobs/{job_id}")
        clips = []
        for c in j["clips"]:
            q = c.get("quality") or {}
            clips.append({"clip_id": c["clip_id"], "title": c["title"], "reason": c.get("reason"),
                          "score": c.get("score"), "start": c["start"], "end": c["end"],
                          "duration_s": c.get("duration_s"), "review": c["review"], "rendered": c.get("rendered"),
                          "quality": q.get("status"), "issues": q.get("issues", []),
                          "videos": {f: ui.url(v) for f, v in (c.get("videos") or {}).items()}})
        return {"job_id": j["job_id"], "title": j["title"], "dirty": j.get("dirty"), "busy": j.get("busy"),
                "clips": clips, "other_moments": len(j.get("moments") or []),
                "review_page": ui.url(f"/#/job/{job_id}"), "warnings": j.get("warnings", [])}

    @mcp.tool(annotations=WRITE)
    def review_clip(job_id: str, clip_id: str, decision: Literal["accepted", "rejected", "proposed"] | None = None,
                    title: str | None = None) -> dict:
        """Accept or reject a clip, or give it a new title. A new title needs render_job to show in the video."""
        body = {k: v for k, v in (("review", decision), ("title", title)) if v is not None}
        if not body:
            raise ToolError("decision or title is needed")
        c = ui.call("PATCH", f"/api/jobs/{job_id}/clips/{clip_id}", json=body)
        return {"clip_id": c["clip_id"], "review": c["review"], "title": c["title"], "rendered": c.get("rendered")}

    @mcp.tool(annotations=WRITE)
    def render_job(job_id: str) -> dict:
        """Render the changes of one video again (only changed clips are made new). Returns the task id."""
        return ui.call("POST", f"/api/jobs/{job_id}/render")

    @mcp.tool(annotations=READ)
    def radar_hits(limit: int = 15) -> dict:
        """Trend radar: watched YouTube/Twitch channels and videos that run much better than usual (score 0-100,
        50 = usual, 75 = 2x, 100 = 4x). Hits with status 'queued' are already being clipped."""
        v = ui.call("GET", "/api/radar")
        keep = ("channel", "platform", "title", "url", "score", "views", "age_h", "status", "note", "key")
        return {"enabled": v["enabled"], "channels": [c.get("name") or c["key"] for c in v["channels"]],
                "hits": [{k: h.get(k) for k in keep} for h in v["hits"][:limit]]}

    @mcp.tool(annotations=WRITE)
    def radar_watch(add: list[str] | None = None, remove: list[str] | None = None, check_now: bool = False,
                    queue_key: str | None = None) -> dict:
        """Trend radar: add/remove channels (@name, youtube.com/@name, twitch.tv/name), check all channels now,
        or queue one hit by its key. Returns the radar's channels and newest hits."""
        if add or remove:
            ui.call("POST", "/api/radar", json={"add": add or [], "remove": remove or []})
        if queue_key:
            ui.call("POST", "/api/radar/queue", json={"key": queue_key})
        if check_now:
            ui.call("POST", "/api/radar/check", json={})
        return radar_hits()

    @mcp.tool(annotations=READ)
    def learned() -> dict:
        """What ClipForge learned from the person's review decisions and posted clips' numbers: data counts,
        suggestions (not applied until the person clicks 'Übernehmen' on the 'Gelernt' page) and applied values."""
        v = ui.call("GET", "/api/learn")
        return {"info": v["info"], "applied": v["applied"],
                "suggestions": [{k: s[k] for k in ("key", "current", "proposed", "title", "why", "is_applied")}
                                for s in v["suggestions"]]}

    @mcp.tool(annotations=WRITE)
    def cancel_task(task_id: str) -> dict:
        """Cancel a waiting task at once, or a running one after its current step."""
        t = ui.call("POST", f"/api/tasks/{task_id}/cancel")
        return {"task_id": t["task_id"], "state": t["state"], "cancel_requested": t.get("cancel")}

    @mcp.tool(annotations=READ)
    def open_review_page(job_id: str | None = None) -> dict:
        """The link to the review page in the browser (for the person: watch, trim, edit captions, download)."""
        ui.ensure()
        return {"url": ui.url(f"/#/job/{job_id}" if job_id else "/")}

    @mcp.tool(annotations=READ)
    def get_settings() -> dict:
        """Which AI picks the clips and which Whisper writes the transcript (no keys are ever returned)."""
        s = ui.call("GET", "/api/settings")
        return {"llm": s["llm"] or {"provider": "ollama (default)"}, "transcribe": s["transcribe"],
                "profile": s.get("profile") or "balanced (default)", "advice": s.get("advice", [])}

    return mcp


def main(port: int = 8765, http: bool = False, http_port: int = 8770, start_ui: bool = True,
         data_dir: str | None = None) -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)     # one line per request is noise in the assistant's log
    server = build(port, start_ui, data_dir)
    if http:
        server.run("streamable-http", host="127.0.0.1", port=http_port)
    else:
        server.run("stdio")
