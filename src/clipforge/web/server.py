"""Review UI server (M10): a small local FastAPI app over the job folders. API: see API.md next to this file.

Everything the page changes goes to review.json in the job (never into plan.json or the stage outputs).
Rendering runs the normal pipeline in a background thread; its cache renders only the clips that changed.
One task runs at a time (Whisper, the LLM and FFmpeg share the RAM): queue.py, kept in <data>/queue.json (M14).
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import ValidationError

from .. import options as run_options
from .. import brand, platforms, review, sources, storage
from ..stages import matte
from .. import learn
from ..posts import Posts
from ..radar import Radar
from ..social import Social
from ..upload import Uploads
from .watch import Watcher
from .queue import Queue, QueueLocked
from ..config import STYLES_DIR, Settings, load_settings, shared_profile
from ..jobs import Job
from ..models import (Candidates, ClipEdit, ClipQc, ClipReview, Content, Plan, Transcript, PlannedClip, ProbeInfo, Reframe,
                      Results, SourceInfo)
from ..stages import boundaries, export, ingest, quality

STATIC = Path(__file__).parent / "static"    # the review page, built from webui/ (Astryx, React)
TEMPLATES = "templates"          # <data>/templates/<name>.json: editor looks to reuse (M13)
TEMPLATE_KEYS = ("style", "style_overrides", "layout", "hook", "captions", "progress_bar")   # no crop: it belongs to one clip
# Windows can map .js to text/plain in the registry (breaks module scripts); the libass wasm needs its type
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/wasm", ".wasm")


# --- reading jobs ----------------------------------------------------------------------

def _load(job: Job, name: str, cls):
    try:
        return job.load_model(name, cls) if job.path(name).exists() else None
    except (ValidationError, ValueError):
        return None


def media_url(job: Job, rel: str) -> str | None:
    p = job.path(rel)
    if not p.exists():
        p = storage.remote(job, p)        # a clip that is only in the storage folder now (Google Drive)
        if p is None:
            return None
    return f"/media/{job.manifest.job_id}/{rel}?v={int(p.stat().st_mtime)}"


def start_commands() -> dict:
    """How to start ClipForge again (shown after "Beenden"): from its folder, and as one line from anywhere."""
    from ..config import ROOT
    folder = str(ROOT)
    return {"folder": folder, "start": "uv run clipforge ui",
            "start_anywhere": f'uv run --directory "{folder}" clipforge ui'}


def kit_url(job: Job, name: str, rel: str) -> str | None:
    """Posting kit download: older jobs kept a ZIP, newer ones only the folder (zipped on download)."""
    if rel.endswith(".zip"):
        return media_url(job, rel)
    p = job.path(rel)
    return f"/api/jobs/{job.manifest.job_id}/kits/{name}.zip?v={int(p.stat().st_mtime)}" if p.is_dir() else None


def job_title(job: Job, src: SourceInfo | None) -> str:
    if src and src.title:
        return src.title
    return Path(job.manifest.source.value).name or job.manifest.source.value


class Store:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.edit_lock = threading.Lock()
        qc = settings.pipeline.get("queue", {})
        self.tasks = Queue(Path(settings.data_dir) / "queue.json", start=False,   # runners: create_app
                           start_lock=self.edit_lock, keep=qc.get("keep_finished", 100),
                           log_lines=qc.get("log_lines", 200))

    @property
    def jobs_dir(self) -> Path:
        return self.settings.jobs_dir

    def job(self, job_id: str) -> Job:
        if not re.fullmatch(r"[\w.-]+", job_id or "") or set(job_id) == {"."}:
            raise HTTPException(404, "Job nicht gefunden")
        folder = self.jobs_dir / job_id
        if not (folder / "manifest.json").exists():
            raise HTTPException(404, "Job nicht gefunden")
        return Job(folder)

    def job_settings(self, job: Job) -> tuple[Settings, dict | None]:
        """Settings of the job's last run. Jobs from before M10 have no options.json: today's defaults with
        the job's profile (other Whisper/LLM settings would redo the whole video); mode auto keeps an earlier
        mode a/b download, see pipeline.run."""
        opts = run_options.load(job)
        try:
            s = run_options.settings_for(opts if opts is not None else self.old_job_options(job),
                                         self.settings.data_dir)
        except ValueError:        # e.g. a style that no longer exists
            s, opts = load_settings(job.manifest.profile, self.settings.data_dir), None
        if not (opts or {}).get("llm"):
            # made before M14b: with the shared profile's engines (a provider chosen later must not redo it)
            s.profile["llm"] = shared_profile(s.profile_name)["llm"]
            s.profile.pop("transcribe_cloud", None)
        return s, opts

    @staticmethod
    def old_job_options(job: Job) -> dict:
        return {"profile": job.manifest.profile}

    # --- clips as the page shows them
    def clips(self, job: Job, p: dict) -> tuple[list[dict], list[dict], bool]:
        plan = _load(job, "plan.json", Plan)
        cands = _load(job, "moments.json", Candidates) or _load(job, "candidates.json", Candidates)
        if plan is None:
            return [], [], False
        rev = review.load(job)
        res = _load(job, "results.json", Results)
        done = {c.clip_id: c for c in res.clips} if res else {}
        plan_by_id = {c.clip_id: c for c in plan.clips}
        tr = _load(job, "transcript.json", Transcript)
        words = review.all_words(tr) if tr else None
        qc_on = p.get("qc", {}).get("enabled", True)
        fixes = quality.load_fixes(job) if qc_on else None
        ai = {c.clip_id: c for c in (quality.apply_fixes(plan.clips, fixes) if fixes else plan.clips)}
        mine = review.apply(plan.clips, rev)
        final = quality.apply_fixes(mine, fixes) if fixes else mine
        fmt0 = p["output"]["formats"][0]
        known = platforms.load()
        chosen = [n for n in platforms.chosen(p) if n in known]
        out, dirty = [], False
        for c in final:
            r = rev.clips.get(c.clip_id)
            ok = r is not None and (r.added if c.origin == "user" else review.matches(r, plan_by_id[c.clip_id]))
            r = r if ok else None
            d = done.get(c.clip_id)
            wk = review.words_key(rev, c.start, c.end, words)
            rendered = bool(d and abs(d.start - c.start) < 1e-3 and abs(d.end - c.end) < 1e-3
                            and d.title == c.title and d.words_key == wk and d.edit_key == review.edit_key(c.edit))
            if c.status == "rejected":
                dirty |= d is not None          # still in the export folder
            else:
                dirty |= not rendered
            qc = _load(job, f"clips/{c.clip_id}/qc.json", ClipQc)
            if qc and (abs(qc.start - c.start) > 1e-3 or abs(qc.end - c.end) > 1e-3):
                qc = None
            state = r.review if r else "proposed"
            if state == "proposed" and qc and qc.status == "needs_review":
                state = "needs_review"
            a = ai.get(c.clip_id, c)
            videos = {f: u for f in p["output"]["formats"]
                      if (u := media_url(job, f"clips/{c.clip_id}/clip_{f}.mp4"))}
            out.append({
                "clip_id": c.clip_id, "candidate_id": c.candidate_id, "title": c.title, "reason": c.reason,
                "score": c.score, "start": c.start, "end": c.end, "ai_start": a.start, "ai_end": a.end,
                "duration_s": round(c.end - c.start, 2), "review": state,
                "edited": c.status == "edited" or bool(wk) or c.origin == "user" or bool(review.edit_key(c.edit)) or
                          bool(r and r.title and r.title.strip() != (a.title or "")),
                "rendered": rendered, "video": videos.get(fmt0), "videos": videos,
                "thumb": media_url(job, f"export/thumbs/{c.candidate_id}.jpg"),
                "quality": {"status": qc.status, "total": qc.score.total if qc.score else None,
                            "parts": qc.score.parts if qc.score else {}, "issues": quality.issues_of(qc),
                            "rounds": len(qc.rounds)} if qc else None,
                "series": {"id": c.series_id, "part": c.part, "parts": c.parts} if c.series_id else None,
                "platforms": {n: videos[known[n]["format"]] for n in chosen if known[n]["format"] in videos},
                "platform_issues": d.platform_issues if d and rendered else [],
                "posts": {n: x.model_dump() for n, x in d.posts.items()} if d and rendered else {},
                "covers": {n: u for n, rel in d.covers.items() if (u := media_url(job, rel))} if d and rendered else {},
                "origin": c.origin})
        out.sort(key=lambda x: x["score"], reverse=True)
        have = {c.candidate_id for c in final if not c.series_id}
        moments = [{"id": m.id, "title": m.title, "reason": m.reason, "score": m.score, "start": m.start,
                    "end": m.end, "thumb": media_url(job, f"export/thumbs/{m.id}.jpg")}
                   for m in (cands.candidates if cands else []) if m.id not in have]
        moments.sort(key=lambda x: x["score"], reverse=True)
        return out, moments, dirty

    def summary(self, folder: Path) -> dict | None:
        try:
            job = Job(folder)
        except (OSError, ValueError):
            return None
        m = job.manifest
        src, probe = _load(job, "source.json", SourceInfo), _load(job, "probe.json", ProbeInfo)
        res = _load(job, "results.json", Results)
        cands = _load(job, "moments.json", Candidates)
        rev = review.load(job)
        pending = 0
        if res:
            for c in res.clips:
                r = rev.clips.get(c.clip_id)
                if not (r and r.review in ("accepted", "rejected")):
                    pending += 1
        thumb = None
        if res and res.clips:
            first = max(res.clips, key=lambda c: c.score)
            plan = _load(job, "plan.json", Plan)
            cid = next((c.candidate_id for c in (plan.clips if plan else []) if c.clip_id == first.clip_id), None)
            thumb = media_url(job, f"export/thumbs/{cid}.jpg") if cid else None
        if self.tasks.busy_job(m.job_id):
            state = "running"
        elif res:
            state = "done"
        elif job.path("plan.json").exists():
            state = "selected"
        else:
            state = "failed"
        return {"job_id": m.job_id, "title": job_title(job, src), "source": m.source.value,
                "created_at": m.created_at, "duration_s": probe.duration_s if probe else None,
                "language": res.language if res else None, "mode": m.mode, "clips": len(res.clips) if res else 0,
                "moments": len(cands.candidates) if cands else 0, "pending": pending, "thumb": thumb, "state": state}


# --- app ---------------------------------------------------------------------------------

def create_app(settings: Settings, start_queue: bool = True) -> FastAPI:
    store = Store(settings)
    app = FastAPI(title="ClipForge", docs_url=None, redoc_url=None)
    # only pages opened as 127.0.0.1/localhost may use the API (no DNS rebinding from other sites)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.state.store = store

    @app.middleware("http")
    async def no_stale_page(request, call_next):
        """The page itself must never come from the browser cache (an old app.js after an update)."""
        resp = await call_next(request)
        if not request.url.path.startswith(("/media/", "/api/")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    def limits(p: dict) -> tuple[float, float]:
        return float(p["clips"]["min_s"]), float(p["clips"]["max_s"])

    def platform_list() -> list[dict]:
        return [{"name": n, "label": v.get("label", n), "format": v["format"], "max_s": v.get("max_s"),
                 "safe": {sd: v.get(f"safe_{sd}", 0.0) for sd in platforms.SIDES}}
                for n, v in platforms.load().items()]

    @app.get("/api/options")
    def get_options():
        p = settings.pipeline
        lo, hi = limits(p)
        return {"platforms": platform_list(), "styles": sorted(x.stem for x in STYLES_DIR.glob("*.json")), "formats": list(p["format_sizes"]),
                "layouts": ["auto", "crop", "blur", "black", "split", "facecam"], "min_s": lo, "max_s": hi,
                "defaults": {"style": p["output"]["style"], "formats": p["output"]["formats"],
                             "captions": p["output"].get("captions", True), "hook": p["output"].get("hook", True),
                             "layout": p["output"].get("layout", "auto"), "platforms": [],
                             "tight_cut": p.get("tightcut", {}).get("enabled", False),
                             "brand": p.get("brand", {}).get("enabled", False),
                             "collection": p.get("collection", {}).get("enabled", False),
                             "hook_style": p.get("captions", {}).get("hook_style", "box"),
                             "progress_bar": p.get("captions", {}).get("progress_bar", False),
                             "depth": matte.mode(p)},
                "hook_styles": ["box", "card", "impact"],
                "depth_modes": ["off", "blur", "title", "both"],
                "depth_ready": matte.available(p),
                "parts_choices": p.get("parts", {}).get("choices", [30, 60, 90, 180]),
                "contents": ["auto", "talk", "gameplay"],
                "brand": {"logo": brand.logo_file({**p, "brand": {**p.get("brand", {}), "enabled": True}}) is not None,
                          "outro": brand.outro_file({**p, "brand": {**p.get("brand", {}), "enabled": True}}) is not None}}

    @app.get("/api/jobs")
    def list_jobs():
        if not store.jobs_dir.exists():
            return []
        out = [s for f in sorted(store.jobs_dir.iterdir(), reverse=True) if f.is_dir() and (s := store.summary(f))]
        return out

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = store.job(job_id)
        p_settings, opts = store.job_settings(job)
        p = p_settings.pipeline
        src, probe = _load(job, "source.json", SourceInfo), _load(job, "probe.json", ProbeInfo)
        res = _load(job, "results.json", Results)
        clips, moments, dirty = store.clips(job, p)
        o = p["output"]
        return {"job_id": job_id, "title": job_title(job, src), "source": job.manifest.source.value,
                "duration_s": probe.duration_s if probe else None, "language": res.language if res else None,
                "mode": job.manifest.mode,
                "content": c.model_dump() if (c := _load(job, "content.json", Content)) else None,   # M21
                "heatmap": [h.model_dump() for h in probe.heatmap] if probe else [],
                "options": {"style": o["style"], "formats": o["formats"], "captions": o.get("captions", True),
                            "hook": o.get("hook", True), "layout": o.get("layout", "auto"),
                            "platforms": platforms.chosen(p),
                            "tight_cut": p.get("tightcut", {}).get("enabled", False),
                            "brand": p.get("brand", {}).get("enabled", False),
                            "collection": p.get("collection", {}).get("enabled", False),
                            "hook_style": p.get("captions", {}).get("hook_style", "box"),
                            "progress_bar": p.get("captions", {}).get("progress_bar", False),
                            "depth": matte.mode(p),
                            "caption_lang": p.get("captions", {}).get("translate_to", "")},
                "safe_zones": {f: z for f in o["formats"] if (z := platforms.safe_zone(p, f))},
                "platforms": platform_list(),
                "options_known": opts is not None, "dirty": dirty, "busy": store.tasks.busy_job(job_id),
                "storage": export.storage_state(job, settings.pipeline),
                "clips": clips, "moments": moments, "warnings": res.warnings if res else [],
                "kits": {n: u for n, rel in (res.kits if res else {}).items() if (u := kit_url(job, n, rel))},
                "collection": ({**res.collection, "url": media_url(job, res.collection["video"]),
                                "urls": {f: media_url(job, v) for f, v in res.collection["videos"].items()}}
                               if res and res.collection else None)}

    @app.get("/api/jobs/{job_id}/words")
    def get_words(job_id: str, start: float, end: float):
        job = store.job(job_id)
        tr = job.load_model("transcript.json", Transcript)
        rev = review.load(job)
        words, sentences = [], []
        for s in tr.segments:
            if s.end < start or s.start > end:
                continue
            if start <= s.start <= end:
                sentences.append(s.start)
            for w in s.words:
                if w.end < start or w.start > end:
                    continue
                new = rev.words.get(review.wkey(w.start))
                words.append({"start": w.start, "end": w.end, "w": w.w if new is None else new,
                              "orig": None if new is None else w.w})
        return {"words": words, "sentences": sentences}

    def clip_view(job: Job, clip_id: str) -> dict:
        p = store.job_settings(job)[0].pipeline
        clips, _, _ = store.clips(job, p)
        found = next((c for c in clips if c["clip_id"] == clip_id), None)
        if found is None:
            raise HTTPException(404, "Clip nicht mehr im Plan (die Auswahl wurde neu gemacht)")
        return found

    def not_busy(job_id: str) -> None:
        if store.tasks.busy_job(job_id):
            raise HTTPException(409, "Gerade wird gerendert. Änderungen gehen wieder, sobald es fertig ist.")

    @app.patch("/api/jobs/{job_id}/clips/{clip_id}")
    def patch_clip(job_id: str, clip_id: str, body: dict = Body(...)):
        job = store.job(job_id)
        not_busy(job_id)
        p = store.job_settings(job)[0].pipeline
        with store.edit_lock:
            not_busy(job_id)       # again inside the lock: no task can start in between
            plan = job.load_model("plan.json", Plan)
            rev = review.load(job)
            base: PlannedClip | None = next((c for c in plan.clips if c.clip_id == clip_id), None)
            r = rev.clips.get(clip_id)
            if base is None and not (r and r.added):
                raise HTTPException(404, "Clip nicht gefunden")
            if base is not None and not review.matches(r, base):     # none yet, or made for an older plan
                r = ClipReview(candidate_id=base.candidate_id, ai_start=base.start, ai_end=base.end)
            # the AI times as the page shows them (after the quality rounds' fixes)
            shown = quality.apply_fixes([base], quality.load_fixes(job))[0] if base is not None else None
            before = r.model_dump()
            if body.get("reset"):
                if r.added:
                    r = r.model_copy(update={"review": "accepted"})
                else:
                    r = r.model_copy(update={"start": None, "end": None, "title": None, "edit": ClipEdit()})
            if "review" in body:
                if body["review"] not in ("proposed", "accepted", "rejected"):
                    raise HTTPException(422, "Unbekannter Status")
                r = r.model_copy(update={"review": body["review"]})
            if "title" in body:
                t = (body.get("title") or "").strip()
                if len(t) > 120:
                    raise HTTPException(422, "Der Titel ist zu lang (höchstens 120 Zeichen)")
                r = r.model_copy(update={"title": t or None})
            if "start" in body or "end" in body:
                ref = shown or PlannedClip(clip_id=clip_id, candidate_id=r.candidate_id, start=r.start or 0,
                                           end=r.end or 0, title="", reason="", score=0)
                cur_s = r.start if r.start is not None else ref.start
                cur_e = r.end if r.end is not None else ref.end
                try:
                    s = float(body.get("start", cur_s))
                    e = float(body.get("end", cur_e))
                except (TypeError, ValueError):
                    raise HTTPException(422, "Start und Ende müssen Zahlen sein")
                words = [w for seg in job.load_model("transcript.json", Transcript).segments for w in seg.words]
                dur = (_load(job, "probe.json", ProbeInfo) or ProbeInfo(duration_s=e, width=0, height=0, fps=0,
                                                                       has_audio=True)).duration_s
                s, e = max(0.0, quality.snap(s, words, "start")), min(dur, quality.snap(e, words, "end"))
                lo, hi = limits(p)
                if not lo <= e - s <= hi:
                    raise HTTPException(422, f"Der Clip ist {e - s:.1f} s lang, erlaubt sind {lo:.0f} bis {hi:.0f} s")
                if shown is not None and abs(s - shown.start) < 1e-3 and abs(e - shown.end) < 1e-3:
                    s = e = None    # back to the AI times
                r = r.model_copy(update={"start": None if s is None else round(s, 3),
                                         "end": None if e is None else round(e, 3)})
            rev.clips[clip_id] = r
            review.save(job, rev)
        after = r.model_dump()
        if after != before:
            review.log_correction(settings.data_dir, job, {
                "kind": "clip", "clip_id": clip_id, "candidate_id": r.candidate_id,
                "ai": {"start": base.start, "end": base.end, "title": base.title, "score": base.score} if base else None,
                "before": before, "after": after})
        return clip_view(job, clip_id)

    @app.post("/api/jobs/{job_id}/words")
    def post_words(job_id: str, body: dict = Body(...)):
        job = store.job(job_id)
        not_busy(job_id)
        tr = job.load_model("transcript.json", Transcript)
        by_start = {review.wkey(w.start): w for s in tr.segments for w in s.words}
        changed, log = 0, []
        with store.edit_lock:
            not_busy(job_id)       # again inside the lock: no task can start in between
            rev = review.load(job)
            for ed in body.get("edits", []):
                try:
                    k = review.wkey(float(ed["start"]))
                except (KeyError, TypeError, ValueError):
                    raise HTTPException(422, "Wort ohne gültige Startzeit")
                w = by_start.get(k)
                if w is None:
                    raise HTTPException(404, f"Kein Wort bei {k} s")
                new = str(ed.get("w", "")).strip()
                if len(new) > 60:
                    raise HTTPException(422, "Das Wort ist zu lang")
                old = rev.words.get(k)
                if new == w.w:
                    rev.words.pop(k, None)
                else:
                    rev.words[k] = new
                if rev.words.get(k) != old:
                    changed += 1
                    log.append({"start": w.start, "orig": w.w, "before": old, "after": rev.words.get(k)})
            review.save(job, rev)
        for entry in log:
            review.log_correction(settings.data_dir, job, {"kind": "word", **entry})
        p = store.job_settings(job)[0].pipeline
        clips, _, dirty = store.clips(job, p)
        return {"changed": changed, "dirty": dirty,
                "stale": [c["clip_id"] for c in clips if not c["rendered"] and c["review"] != "rejected"]}

    @app.post("/api/jobs/{job_id}/moments/{moment_id}")
    def add_moment(job_id: str, moment_id: str):
        job = store.job(job_id)
        not_busy(job_id)
        p = store.job_settings(job)[0].pipeline
        cands = _load(job, "moments.json", Candidates)
        m = next((c for c in (cands.candidates if cands else []) if c.id == moment_id), None)
        if m is None:
            raise HTTPException(404, "Moment nicht gefunden")
        tr = job.load_model("transcript.json", Transcript)
        words = [w for s in tr.segments for w in s.words]
        start, end = m.variants.get(p["variants"]["render"], (m.start, m.end)) if m.variants else (m.start, m.end)
        b = p["boundaries"]
        probe = _load(job, "probe.json", ProbeInfo)
        if probe is None:
            raise HTTPException(409, "Das Video ist noch nicht fertig analysiert")
        s, e = boundaries.padded(start, end, words, b["pad_before_s"], b["pad_after_s"], probe.duration_s)
        lo, hi = limits(p)
        if e - s > hi:
            e = quality.snap(s + hi, words, "start")
        if e - s < lo:           # a short moment: grow it at the end (then at the start) to the shortest length
            e = min(probe.duration_s, quality.snap(s + lo, words, "end"))
            if e - s < lo:
                s = max(0.0, quality.snap(e - lo, words, "start"))
        if not lo - 0.01 <= e - s <= hi + 0.01:
            raise HTTPException(422, f"Dieser Moment passt nicht in {lo:.0f} bis {hi:.0f} s")
        seg_by_id = {x.id: x for x in tr.segments}
        cid = f"u_{moment_id}"
        with store.edit_lock:
            not_busy(job_id)       # again inside the lock: no task can start in between
            rev = review.load(job)
            plan = job.load_model("plan.json", Plan)
            if any(c.candidate_id == moment_id and not c.series_id for c in plan.clips):
                raise HTTPException(409, "Dieser Moment ist schon ein Clip")
            rev.clips[cid] = ClipReview(candidate_id=moment_id, review="accepted", start=round(s, 3), end=round(e, 3),
                                        title=m.title, added=True, reason=m.reason, score=m.score,
                                        peak=seg_by_id[m.peak_seg].start if m.peak_seg in seg_by_id else None)
            review.save(job, rev)
        review.log_correction(settings.data_dir, job, {"kind": "add", "clip_id": cid, "candidate_id": moment_id,
                                                       "score": m.score, "start": s, "end": e})
        return clip_view(job, cid)

    copy_locks: dict[str, threading.Lock] = {}     # one storage copy per job at a time (double click)

    @app.post("/api/jobs/{job_id}/storage")
    def copy_to_storage(job_id: str):
        """Copy the finished clips (export/) to the storage folder (config/local.toml [paths] copy_to) now, e.g.
        when Google Drive was not running after the last run. Normal runs copy by themselves."""
        job = store.job(job_id)
        state = export.storage_state(job, settings.pipeline, fresh=True)
        if not state["configured"]:
            raise HTTPException(409, "Kein Ablage-Ordner eingerichtet (config/local.toml [paths] copy_to)")
        if not state["ready"]:
            raise HTTPException(409, "Ablage-Ordner nicht gefunden. Läuft Google Drive?")
        if store.tasks.busy_job(job_id):
            raise HTTPException(409, "Der Job wird gerade gerendert, bitte danach kopieren")
        if not job.path("export").is_dir():
            raise HTTPException(409, "Noch keine fertigen Clips")
        lock = copy_locks.setdefault(job_id, threading.Lock())
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "Wird schon kopiert")
        try:
            export.copy_out(job, settings.pipeline, log=lambda *a: None)
        except OSError as e:
            raise HTTPException(500, f"Kopieren fehlgeschlagen: {e}") from e
        finally:
            lock.release()
        return export.storage_state(job, settings.pipeline, fresh=True)

    @app.post("/api/jobs/{job_id}/render")
    def render(job_id: str):
        job = store.job(job_id)
        same = store.tasks.pending("render", job_id=job_id)
        if same:                  # waits already: it reads the newest decisions when it starts (also behind a running one)
            return {"task_id": same["task_id"], "queued": True}
        src = _load(job, "source.json", SourceInfo)
        t = store.tasks.add("render", {"job_id": job_id}, job_id=job_id, label=job_title(job, src))
        return {"task_id": t["task_id"], "queued": True}

    @app.post("/api/jobs")
    def new_job(body: dict = Body(...)):
        """One source ("source") or many ("sources": list, or several lines in "source"): one task each."""
        raw = body.get("sources") if isinstance(body.get("sources"), list) else str(body.get("source") or "").splitlines()
        sources = []
        for x in raw:
            v = str(x or "").strip().strip('"')
            if v and v not in sources:
                sources.append(v)
        if not sources:
            raise HTTPException(422, "Bitte einen Link oder Dateipfad angeben")
        if len(sources) > 50:
            raise HTTPException(422, "Höchstens 50 Videos auf einmal")
        for v in sources:
            if not ingest.is_url(v) and not Path(v).expanduser().is_file():
                raise HTTPException(422, f"Datei nicht gefunden: {v}" if len(sources) > 1 else "Datei nicht gefunden")
        opts = run_options.clean(body.get("options"))
        for k in run_options.ENGINES:          # which AI runs is a setting of this computer, not of a request
            opts.pop(k, None)
        try:
            run_options.settings_for(opts, settings.data_dir)      # check now, run later
        except ValueError as e:
            raise HTTPException(422, str(e))
        ids, again = [], []
        for v in sources:
            same = store.tasks.pending("run", spec={"source": v, "options": opts})   # other options: a new task
            if same:
                again.append(same["task_id"])
                continue
            ids.append(store.tasks.add("run", {"source": v, "options": opts}, label=v)["task_id"])
        first = (ids or again)[0]
        return {"task_id": first, "task_ids": ids, "already_queued": again, "job_id": None}

    @app.get("/api/tasks")
    def list_tasks():
        return [store.tasks.view(t) for t in sorted(store.tasks.all(), key=lambda t: int(t["task_id"][1:]),
                                                    reverse=True)]

    titles: dict[str, str] = {}

    def with_title(v: dict) -> dict:
        """job_title: the video's title once the task knows its job (a new run learns it from its log)."""
        jid = v.get("job_id")
        if jid and jid not in titles:
            try:
                job = store.job(jid)
                src = _load(job, "source.json", SourceInfo)
                if src and src.title:
                    titles[jid] = src.title
            except HTTPException:
                pass
        v["job_title"] = titles.get(jid) if jid else None
        return v

    def queue_view(full: bool = False) -> dict:
        out = store.tasks.listing(full)
        out["tasks"] = [with_title(v) for v in out["tasks"]]
        return out

    @app.get("/api/queue")
    def get_queue():
        """Running, then waiting in order, then finished; logs only the last line (full log: /api/tasks/{id})."""
        return queue_view()

    def task_action(fn, *a):
        try:
            return fn(*a)
        except KeyError:
            raise HTTPException(404, "Aufgabe nicht gefunden")
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel_task(task_id: str):
        return store.tasks.view(task_action(store.tasks.cancel, task_id))

    @app.post("/api/tasks/{task_id}/move")
    def move_task(task_id: str, body: dict = Body(...)):
        task_action(store.tasks.move, task_id, str(body.get("to", "")))
        return queue_view()

    @app.post("/api/tasks/{task_id}/retry")
    def retry_task(task_id: str):
        return with_title(store.tasks.view(task_action(store.tasks.retry, task_id)))

    @app.delete("/api/tasks/{task_id}")
    def delete_task(task_id: str):
        task_action(store.tasks.remove, task_id)
        return {"deleted": task_id}

    @app.post("/api/queue/clear")
    def clear_queue():
        return {"removed": store.tasks.clear_finished()}

    @app.post("/api/queue/pause")
    def pause_queue(body: dict = Body(default={})):
        store.tasks.set_paused(bool((body or {}).get("paused", True)))
        return queue_view()

    # --- settings (M14b): the same as `clipforge setup`; keys go to .env and never come back
    from .. import setup_wizard as sw

    def from_this_computer(request: Request, json_body: bool = True) -> None:
        """Settings only from this computer and from this page (not from another website, not even a GET:
        the model list sends a stored key to the provider)."""
        host = request.client.host if request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(403, "Einstellungen lassen sich nur auf diesem Computer ändern")
        origin = request.headers.get("origin")
        if origin and (urlsplit(origin).hostname or "") not in ("127.0.0.1", "localhost", "::1", "testserver"):
            raise HTTPException(403, "Anfrage von einer fremden Seite abgelehnt")
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            raise HTTPException(403, "Anfrage von einer fremden Seite abgelehnt")
        if json_body and not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415, "JSON erwartet")

    # --- drag & drop: a browser gives no file path, so a dropped video is copied into <data>/uploads/
    up_cfg = {"max_gb": 20.0, "extensions": [".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts", ".m4v",
                                              ".mp3", ".wav", ".m4a"], **settings.pipeline.get("upload", {})}

    def upload_name(name: str) -> str:
        stem, ext = os.path.splitext(Path(str(name).replace("\\", "/")).name)
        ext = ext.lower()
        if ext not in up_cfg["extensions"]:
            raise HTTPException(415, f"Dateityp {ext or '?'} geht nicht. Erlaubt: {', '.join(up_cfg['extensions'])}")
        stem = re.sub(r"[^\w\- ().]+", "_", stem).strip(" ._") or "video"
        return stem[:80] + ext

    @app.post("/api/upload")
    async def upload(request: Request, name: str, size: int | None = None):
        """Raw file body (application/octet-stream). The same name and size already there = no second copy."""
        from_this_computer(request, json_body=False)
        fname = upload_name(name)
        limit = int(up_cfg["max_gb"] * 1024 ** 3)
        if size is not None and size > limit:
            raise HTTPException(413, f"Datei zu gross (höchstens {up_cfg['max_gb']:g} GB)")
        folder = Path(settings.data_dir) / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / fname
        if size and target.is_file() and target.stat().st_size == size:
            return {"path": str(target.resolve()), "name": fname, "size": size, "existing": True}
        part = folder / f".{fname}.{os.getpid()}.part"
        written = 0
        try:
            with part.open("wb") as f:
                async for chunk in request.stream():
                    written += len(chunk)
                    if written > limit:
                        raise HTTPException(413, f"Datei zu gross (höchstens {up_cfg['max_gb']:g} GB)")
                    f.write(chunk)
            if written == 0 or (size is not None and written != size):
                raise HTTPException(400, "Upload unvollständig, bitte nochmals versuchen")
            if target.exists() and target.stat().st_size != written:   # other file, same name: keep both
                n = 2
                while (folder / f"{target.stem} ({n}){target.suffix}").exists():
                    n += 1
                target = folder / f"{target.stem} ({n}){target.suffix}"
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
        return {"path": str(target.resolve()), "name": target.name, "size": written, "existing": False}

    def settings_view() -> dict:
        st = sw.status()
        hw = sw.hardware()
        from ..config import ROOT
        running = Path(settings.data_dir).resolve()
        wanted = Path(st["data_dir"]).expanduser() if st["data_dir"] else ROOT / "data"
        # a new data folder counts after a restart (the queue and the jobs live there)
        st.update(hardware=hw, advice=sw.advice(hw), data_dir_running=str(running),
                  restart_needed=wanted.resolve() != running)
        return st

    @app.get("/api/settings")
    def get_settings():
        return settings_view()

    @app.post("/api/settings")
    def set_settings(request: Request, body: dict = Body(...)):
        from_this_computer(request)
        try:
            sw.save(sw.check_choice(body))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return settings_view()

    @app.post("/api/settings/key")
    def set_key(request: Request, body: dict = Body(...)):
        from_this_computer(request)
        name = str(body.get("name") or "")
        try:
            sw.save_key(name, str(body.get("value") or ""))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {"name": name, "key_set": sw.has_key(name)}

    @app.get("/api/settings/models")
    def settings_models(request: Request, provider: str, base_url: str = ""):
        from .. import llm as llm_mod
        from_this_computer(request, json_body=False)
        try:
            choice = sw.check_choice({"llm": {"provider": provider, "base_url": base_url}})["llm"]
            return {"models": llm_mod.list_models(choice, settings.ollama_url)}
        except ValueError as e:
            raise HTTPException(422, str(e))
        except llm_mod.LlmUnavailable as e:
            raise HTTPException(424, str(e))

    @app.post("/api/settings/test")
    def settings_test(request: Request, body: dict = Body(default={})):
        """One tiny call. Not while a task runs (Whisper and a local LLM never share the RAM)."""
        from_this_computer(request)
        if any(t.get("state") == "running" for t in store.tasks.all()):
            raise HTTPException(409, "Gerade läuft eine Aufgabe. Test geht, sobald sie fertig ist.")
        try:
            choice = sw.check_choice({"llm": body.get("llm")}) if body.get("llm") else None
        except ValueError as e:
            raise HTTPException(422, str(e))
        return sw.test_llm(choice)

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str):
        t = store.tasks.items.get(task_id)
        if t is None:
            raise HTTPException(404, "Aufgabe nicht gefunden")
        return {**with_title(store.tasks.view(t)), "paused": store.tasks.paused}

    @app.get("/api/jobs/{job_id}/preview")
    def preview(job_id: str, start: float, end: float | None = None):
        job = store.job(job_id)
        try:
            path, offset = sources.source_for(job, start, end if end is not None else start + 1)
        except sources.VideoUnavailable:
            raise HTTPException(404, "Für diese Stelle ist kein Video geladen (Modus B)")
        if not Path(path).exists() or not (_load(job, "probe.json", ProbeInfo) or ProbeInfo(
                duration_s=0, width=0, height=0, fps=0, has_audio=True)).has_video:
            raise HTTPException(404, "Das Originalvideo ist nicht mehr da")
        return {"url": f"/api/jobs/{job_id}/preview/file?start={start}&end={end if end is not None else start + 1}",
                "offset": offset}

    @app.get("/api/jobs/{job_id}/preview/file")
    def preview_file(job_id: str, start: float, end: float):
        job = store.job(job_id)
        try:
            path, _ = sources.source_for(job, start, end)
        except sources.VideoUnavailable:
            raise HTTPException(404, "Für diese Stelle ist kein Video geladen (Modus B)")
        if not Path(path).exists():
            raise HTTPException(404, "Das Originalvideo ist nicht mehr da")
        return FileResponse(path)

    # --- editor (M13) -------------------------------------------------------------
    styles = review.styles

    def editor_clip(job: Job, clip_id: str, rev=None):
        from ..pipeline import clip_of

        clip = clip_of(job, clip_id, rev)
        if clip is None:
            raise HTTPException(404, "Clip nicht gefunden")
        return clip

    def font_map(job: Job, style: dict) -> dict[str, str]:
        """ASS font name (lower case) -> URL, as the libass worker in the page looks fonts up."""
        from ..stages import captions

        folder = captions.ensure_job_fonts(job, style["name"])
        if folder is None:
            return {}
        files = {f.name: f for f in folder.iterdir() if f.is_file()}
        out = {}
        names = [(style["font"], style["font_file"])] if style["font_available"] else []
        from .. import fonts as font_cfg

        names += [(n, p.name) for p, n in font_cfg.available().values()]
        for name, fname in names:
            if fname in files:
                out[name.lower()] = media_url(job, f"fonts/{fname}")
        return out

    def editor_state(job: Job, clip_id: str, draft: ClipEdit | None = None, light: bool = False) -> dict:
        """light: for the live preview (no clip list, no fonts): only what changes with the draft."""
        from ..stages import captions

        jset = store.job_settings(job)[0]
        rev = review.load(job)
        clip = editor_clip(job, clip_id, rev)
        if draft is not None:
            clip = clip.model_copy(update={"edit": draft})
        cp = review.clip_settings(jset.pipeline, clip.edit)
        style = captions.style_for(cp)
        fmt = cp["output"]["formats"][0]
        size = cp["format_sizes"][fmt]
        plate_rel = f"clips/{clip_id}/plate_{fmt}.mp4"
        side = _plate_meta(job, clip_id, fmt)
        ass, notes, info, resolved, layout_note = "", [], {}, None, None
        if job.path(f"clips/{clip_id}/reframe.json").exists():
            fps = job.load_model(f"clips/{clip_id}/reframe.json", Reframe).formats
            if fmt in fps:
                texts, _, notes, _ = captions.build(job, clip, cp, rev, {fmt: fps[fmt]}, info)
                ass = texts[f"captions_{fmt}.ass"]
                lay = fps[fmt].layout
                resolved = "crop" if lay in ("face_center", "center") else lay
                layout_note = fps[fmt].note
        pos = info.get(fmt, {})
        from ..stages import cliffhanger
        cliff = None
        if (clip.series_id and clip.part and clip.parts and clip.part < clip.parts       # M12: end card of a part
                and not cliffhanger.next_rejected(job, clip, rev)):
            lang = _load(job, "transcript.json", Transcript)
            cliff = {"auto": cliffhanger.auto_text(job, clip), "mode": cliffhanger.cfg(cp)["mode"],
                     "next": cliffhanger.next_label(cp, lang.language if lang else None, clip),
                     "seconds": cliffhanger.cfg(cp)["duration_s"]}
        from ..stages import packaging
        run_p = jset.pipeline
        tr0 = _load(job, "transcript.json", Transcript) if clip.part else None
        texts = {     # what the video shows without own texts (the editor's placeholders)
            "hook": packaging.headline_text(run_p, job, clip) or clip.title,
            "label": captions.part_label(run_p, tr0.language if tr0 else None, clip),
            "progress_bar": bool(run_p.get("captions", {}).get("progress_bar", False)),
        }
        base = {"candidate_id": clip.candidate_id, "start": clip.start, "end": clip.end}
        return {"clip": None if light else clip_view(job, clip_id), "edit": (clip.edit or ClipEdit()).model_dump(),
                "base": base,
                "style": {k: (style.get("keywords") or {}).get("color") if k == "keywords_color" else style.get(k)
                          for k in review.STYLE_KEYS} | {"name": style["name"], "font": style["font"]},
                "styles": styles(), "layouts": list(review.LAYOUTS),
                "run": {"style": jset.pipeline["output"]["style"], "layout": jset.pipeline["output"].get("layout", "auto"),
                        "hook": jset.pipeline["output"].get("hook", True),
                        "captions": jset.pipeline["output"].get("captions", True)},
                "format": fmt, "width": size["width"], "height": size["height"],
                "safe_zone": platforms.safe_zone(cp, fmt), "limits": platforms.limits(cp, fmt),
                "plate": media_url(job, plate_rel) if job.path(plate_rel).exists() else None,
                "plate_fresh": bool(side and side.get("visual") == review.visual_key(clip, cp)),
                "ass": ass, "notes": notes, "fonts": {} if light else font_map(job, style),
                "fallback_font": style["font"].lower(),
                "caption_y": pos.get("center"), "caption_y_default": pos.get("default"),
                "resolved_layout": resolved, "layout_note": layout_note, "cliff": cliff, "texts": texts,
                "busy": store.tasks.busy_job(job.manifest.job_id)}

    def _plate_meta(job: Job, clip_id: str, fmt: str) -> dict | None:
        p = job.path(f"clips/{clip_id}/plate_{fmt}.json")
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            return None

    def parse_edit(body: dict) -> ClipEdit:
        try:
            return review.clean_edit(body or {}, styles())
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.get("/api/jobs/{job_id}/clips/{clip_id}/editor")
    def get_editor(job_id: str, clip_id: str):
        return editor_state(store.job(job_id), clip_id)

    @app.post("/api/jobs/{job_id}/clips/{clip_id}/ass")
    def live_ass(job_id: str, clip_id: str, body: dict = Body(...)):
        """Captions for unsaved editor settings (live preview); nothing is stored."""
        job = store.job(job_id)
        if not isinstance(body, dict):
            raise HTTPException(422, "edit: object expected")
        draft = parse_edit(body.get("edit") or {})
        st = editor_state(job, clip_id, draft, light=draft.style is None)   # a new style may need its font
        return {"ass": st["ass"], "notes": st["notes"], "style": st["style"],
                **({"fonts": st["fonts"]} if st["fonts"] else {}),
                "caption_y": st["caption_y"], "caption_y_default": st["caption_y_default"],
                "fallback_font": st["fallback_font"], "safe_zone": st["safe_zone"]}

    @app.put("/api/jobs/{job_id}/clips/{clip_id}/edit")
    def put_edit(job_id: str, clip_id: str, body: dict = Body(...)):
        job = store.job(job_id)
        not_busy(job_id)
        if not isinstance(body, dict):
            raise HTTPException(422, "edit: object expected")
        want = body.pop("base", None)       # the clip the page opened; refuse when the plan changed since
        new = parse_edit(body)
        with store.edit_lock:
            not_busy(job_id)       # again inside the lock: no task can start in between
            if isinstance(want, dict):
                now = editor_clip(job, clip_id)
                if (want.get("candidate_id") != now.candidate_id or abs(float(want.get("start", -1)) - now.start) > 1e-3
                        or abs(float(want.get("end", -1)) - now.end) > 1e-3):
                    raise HTTPException(409, "Der Clip hat sich inzwischen geändert (neue Auswahl oder Zeiten). "
                                             "Bitte den Editor neu öffnen.")
            plan = job.load_model("plan.json", Plan)
            rev = review.load(job)
            base = next((c for c in plan.clips if c.clip_id == clip_id), None)
            r = rev.clips.get(clip_id)
            if base is None and not (r and r.added):
                raise HTTPException(404, "Clip nicht gefunden")
            if base is not None and not review.matches(r, base):
                r = ClipReview(candidate_id=base.candidate_id, ai_start=base.start, ai_end=base.end)
            before = r.edit.model_dump()
            r = r.model_copy(update={"edit": new})
            rev.clips[clip_id] = r
            review.save(job, rev)
        if new.model_dump() != before:
            review.log_correction(settings.data_dir, job, {"kind": "edit", "clip_id": clip_id,
                                                           "candidate_id": r.candidate_id,
                                                           "before": before, "after": new.model_dump()})
        return editor_state(job, clip_id)

    @app.post("/api/jobs/{job_id}/clips/{clip_id}/plate")
    def make_plate(job_id: str, clip_id: str):
        """Render the clean editor video of this clip (picture as saved, no captions)."""
        job = store.job(job_id)
        clip = editor_clip(job, clip_id)
        same = store.tasks.pending("plate", job_id=job_id, clip_id=clip_id)   # runs after a running task
        if same:
            return {"task_id": same["task_id"]}
        t = store.tasks.add("plate", {"job_id": job_id, "clip_id": clip_id}, job_id=job_id, clip_id=clip_id,
                            label=f"Vorschau: {clip.title}")
        return {"task_id": t["task_id"]}

    # --- what each kind of task does (also for tasks kept from the last server run)
    def run_task(spec, log):
        from .. import pipeline

        opts = run_options.clean(spec.get("options"))
        pipeline.run(spec["source"], run_options.settings_for(opts, settings.data_dir), log=log, options=opts)

    def render_task(spec, log):
        from .. import pipeline

        job = store.job(spec["job_id"])
        jset, opts = store.job_settings(job)
        if opts is None:
            opts = store.old_job_options(job)
            log(f"Optionen: unbekannt (alter Job), Standardwerte mit Profil {opts['profile']}")
        pipeline.run(job.manifest.source.value, jset, log=log, job_dir=job.dir, options=opts)

    def plate_task(spec, log):
        from .. import pipeline

        job = store.job(spec["job_id"])
        clip_id = spec["clip_id"]
        jset = store.job_settings(job)[0]
        clip = editor_clip(job, clip_id, review.load(job))
        cp = review.clip_settings(jset.pipeline, clip.edit)
        out = pipeline.plate(job.dir, clip_id, jset, log)
        meta = out.with_suffix(".json")
        tmp = meta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"visual": review.visual_key(clip, cp)}), encoding="utf-8")
        tmp.replace(meta)

    store.tasks.runners.update({"run": run_task, "render": render_task, "plate": plate_task})

    # watch folders: new recordings (e.g. OBS) are queued by themselves
    def watch_add(src: str, opts: dict) -> str:
        o = run_options.clean(opts)
        for k in run_options.ENGINES:
            o.pop(k, None)
        return store.tasks.add("run", {"source": src, "options": o}, label=f"Ordner: {Path(src).name}")["task_id"]

    watcher = Watcher(Path(settings.data_dir), watch_add, settings.pipeline.get("watch"))
    app.state.watcher = watcher
    if start_queue:
        store.tasks.start()
        watcher.start()

    @app.get("/api/watch")
    def get_watch():
        return watcher.view()

    @app.post("/api/watch")
    def set_watch(body: dict = Body(...)):
        opts = body.get("options")
        if opts is not None:
            opts = run_options.clean(opts)
            try:
                run_options.settings_for(opts, settings.data_dir)
            except ValueError as e:
                raise HTTPException(422, str(e))
        try:
            return watcher.set(body.get("folders"), body.get("enabled"), opts)
        except ValueError as e:
            raise HTTPException(422, str(e))

    # trend radar (M16): channels are checked every [radar] interval_min, hits are queued by themselves
    def radar_add(url: str, opts: dict) -> str:
        o = run_options.clean(opts)
        for k in run_options.ENGINES:
            o.pop(k, None)
        return store.tasks.add("run", {"source": url, "options": o}, label="Radar")["task_id"]

    social = Social(Path(settings.data_dir), settings.pipeline.get("social"))
    radar = Radar(Path(settings.data_dir), radar_add, settings.pipeline.get("radar"), settings=settings, social=social)
    app.state.radar = radar
    if start_queue:
        radar.start()

    @app.get("/api/radar")
    def get_radar():
        return radar.view()

    @app.post("/api/radar")
    def set_radar(body: dict = Body(...)):
        opts = body.get("options")
        if opts is not None:
            opts = run_options.clean(opts)
            try:
                run_options.settings_for(opts, settings.data_dir)
            except ValueError as e:
                raise HTTPException(422, str(e))
        try:
            if body.get("add"):
                radar.add_channels([str(x) for x in body["add"]])
            if body.get("remove"):
                radar.remove_channels([str(x) for x in body["remove"]])
            if body.get("add_keywords"):
                radar.add_keywords(list(body["add_keywords"]))
            if body.get("remove_keywords"):
                radar.remove_keywords([str(x) for x in body["remove_keywords"]])
            return radar.set(body.get("enabled"), opts)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.post("/api/social/{platform}/login")
    def social_login(platform: str):
        """Opens a browser window on this computer; the user logs in there (ClipForge never sees the password)."""
        try:
            return social.start_login(platform)
        except KeyError:
            raise HTTPException(404, "Unbekanntes Netzwerk")
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/social/login/cancel")
    def social_login_cancel():
        """Closes the login window (and its popups)."""
        return social.cancel_login()

    @app.post("/api/social/{platform}/logout")
    def social_logout(platform: str):
        if platform not in social.cfg["platforms"]:
            raise HTTPException(404, "Unbekanntes Netzwerk")
        try:
            return social.logout(platform)
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.get("/api/social")
    def social_view():
        return social.view()

    @app.post("/api/radar/check")
    def check_radar(body: dict = Body(default={})):
        found = radar.check(force=True)
        return {**radar.view(), "found": len(found)}

    # posted clips and their numbers (M17): fetched after [learn] stats_days days
    posts = Posts(Path(settings.data_dir), settings.pipeline.get("learn"))
    app.state.posts = posts
    if start_queue:
        posts.start()

    @app.get("/api/posts")
    def get_posts(job: str | None = None):
        return {"posts": posts.for_job(job) if job else posts.load(),
                "stats_days": posts.cfg["stats_days"]}

    def candidate_of(job: Job, clip_id: str) -> str:
        r = review.load(job).clips.get(clip_id)
        plan = job.load_model("plan.json", Plan) if job.path("plan.json").exists() else None
        cand = r.candidate_id if r else next((c.candidate_id for c in (plan.clips if plan else [])
                                              if c.clip_id == clip_id), None)
        if cand is None:
            raise HTTPException(404, "Clip nicht gefunden")
        return cand

    @app.post("/api/posts")
    def add_post(body: dict = Body(...)):
        job_id, clip_id = str(body.get("job_id", "")), str(body.get("clip_id", ""))
        job = store.job(job_id)
        cand = candidate_of(job, clip_id)
        try:
            return posts.add(job_id, clip_id, str(body.get("url", "")), cand)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.delete("/api/posts/{post_id}")
    def delete_post(post_id: str):
        try:
            posts.remove(post_id)
        except KeyError:
            raise HTTPException(404, "Post nicht gefunden")
        return {"ok": True}

    @app.post("/api/posts/{post_id}/stats")
    def post_stats(post_id: str, body: dict = Body(...)):
        def num(k):
            v = body.get(k)
            if v in (None, ""):
                return None
            try:
                return int(v)
            except (TypeError, ValueError):
                raise HTTPException(422, f"{k}: bitte eine Zahl")
        try:
            return posts.set_stats(post_id, num("views"), num("likes"), num("comments"))
        except KeyError:
            raise HTTPException(404, "Post nicht gefunden")
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.post("/api/posts/{post_id}/refresh")
    def refresh_post(post_id: str):
        try:
            posts.refresh(post_id)
        except KeyError:
            raise HTTPException(404, "Post nicht gefunden")
        return next(p for p in posts.load() if p["id"] == post_id)

    # «Posten»: upload a clip in the logged-in browser window, only after the person's click (upload.py)
    uploads = Uploads(settings.pipeline.get("upload"), social, posts.add,
                      labels={n: v.get("label", n) for n, v in platforms.load().items()})
    app.state.uploads = uploads

    @app.get("/api/upload")
    def get_upload():
        return uploads.view()

    @app.get("/api/upload/{task_id}")
    def get_upload_task(task_id: str):
        try:
            return uploads.get(task_id)
        except KeyError:
            raise HTTPException(404, "Upload nicht gefunden")

    @app.post("/api/jobs/{job_id}/clips/{clip_id}/upload")
    def upload_clip(job_id: str, clip_id: str, body: dict = Body(...)):
        job = store.job(job_id)
        target = str(body.get("target", ""))
        known = platforms.load()
        if target not in uploads.cfg["targets"] or target not in known:
            raise HTTPException(404, "Diese Plattform kann ClipForge nicht direkt posten")
        cand = candidate_of(job, clip_id)
        rel = f"clips/{clip_id}/clip_{known[target]['format']}.mp4"
        video = job.path(rel)
        if not video.exists():
            video = storage.remote(job, video) or video
        try:
            return uploads.start(job_id, clip_id, cand, target, video, str(body.get("title", "")),
                                 str(body.get("description", "")), body.get("tags") or [])
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))

    # self-learning (M17): suggestions from decisions and numbers, applied only on a click
    def learn_view() -> dict:
        from ..config import load_local
        return learn.view(Path(settings.data_dir), load_settings(None, settings.data_dir, use_local=False).pipeline,
                          load_local())

    @app.get("/api/learn")
    def get_learn():
        return learn_view()

    @app.post("/api/learn/apply")
    def apply_learn(body: dict = Body(...)):
        keys = [str(k) for k in body.get("keys", [])]
        try:
            learn.apply(learn_view()["suggestions"], keys)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return learn_view()

    @app.post("/api/learn/reset")
    def reset_learn(body: dict = Body(default={})):
        learn.reset([str(k) for k in body.get("keys", [])] or None)
        return learn_view()

    @app.get("/api/radar/videos")
    def radar_videos(channel: str, tab: str = "videos", page: int = 0):
        """M20: all videos of a watched channel, one page (newest first)."""
        try:
            res = radar.channel_videos(channel, tab, max(0, page))
        except KeyError:
            raise HTTPException(404, "Kanal nicht in der Watchlist")
        except ValueError as e:
            raise HTTPException(422, str(e))
        except Exception as e:      # noqa: BLE001  (network, yt-dlp)
            raise HTTPException(502, f"Videos konnten nicht geladen werden: {str(e)[:160]}")
        done = set()
        for f in (store.jobs_dir.iterdir() if store.jobs_dir.exists() else []):
            try:
                done.add(Job(f).manifest.source.value)
            except (OSError, ValueError):
                continue
        for v in res["videos"]:
            v["job"] = v["url"] in done
        return res

    @app.get("/api/radar/search")
    def radar_search(q: str, types: str = "", min_s: float | None = None, max_s: float | None = None,
                     platforms: str = "", fresh: bool = False, sort: str = "trend", min_views: int | None = None,
                     period: str | None = None):
        """Keyword search: videos, Shorts and VODs about q from many channels, best trend first."""
        try:
            return radar.search(q, [t for t in types.split(",") if t], min_s, max_s,
                                [p for p in platforms.split(",") if p] or None, fresh, sort, min_views, period)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except Exception as e:      # noqa: BLE001  (network)
            raise HTTPException(502, f"Suche fehlgeschlagen: {str(e)[:160]}")

    @app.post("/api/radar/videos/queue")
    def queue_radar_video(body: dict = Body(...)):
        """M20: queue any video from a channel's list (or a search result: body.video) with the radar's options."""
        url = str(body.get("url", "")).strip()
        if not ingest.is_url(url):
            raise HTTPException(422, "Kein Link")
        video = body.get("video") if isinstance(body.get("video"), dict) else None
        try:
            return {"task_id": radar.queue_url(url, video)}
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/radar/queue")
    def queue_radar_hit(body: dict = Body(...)):
        try:
            return radar.queue_hit(str(body.get("key", "")))
        except KeyError:
            raise HTTPException(404, "Treffer nicht gefunden")

    # --- templates: saved looks for any clip
    def templates_dir() -> Path:
        return Path(settings.data_dir) / TEMPLATES

    def template_file(name: str) -> Path:
        slug = re.sub(r"[^\w-]+", "-", (name or "").strip().lower()).strip("-")[:40]
        if not slug:
            raise HTTPException(422, "Bitte einen Namen angeben")
        return templates_dir() / f"{slug}.json"

    @app.get("/api/templates")
    def list_templates():
        d = templates_dir()
        out = []
        for f in sorted(d.glob("*.json")) if d.exists() else []:
            try:
                t = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": f.stem, "name": t.get("name", f.stem), "edit": t.get("edit", {})})
            except (OSError, ValueError):
                continue
        return out

    @app.post("/api/templates")
    def save_template(body: dict = Body(...)):
        name = str(body.get("name") or "").strip()[:60]
        f = template_file(name)
        e = parse_edit({k: v for k, v in (body.get("edit") or {}).items() if k in TEMPLATE_KEYS})
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"name": name, "edit": e.model_dump(exclude={"crop_x"})}, ensure_ascii=False,
                                  indent=2), encoding="utf-8")
        tmp.replace(f)
        return {"id": f.stem, "name": name, "edit": e.model_dump(exclude={"crop_x"})}

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: str):
        f = template_file(template_id)
        if not f.exists():
            raise HTTPException(404, "Vorlage nicht gefunden")
        f.unlink()
        return {"deleted": template_id}

    @app.get("/api/jobs/{job_id}/kits/{name}.zip")
    def kit_zip(job_id: str, name: str):
        """The posting kit of one platform as a ZIP, made now and deleted after sending (no copy kept on disk)."""
        import tempfile

        from starlette.background import BackgroundTask

        job = store.job(job_id)
        res = _load(job, "results.json", Results)
        rel = (res.kits if res else {}).get(name)
        folder = job.path(rel) if rel and not rel.endswith(".zip") else None
        if folder is None or not folder.is_dir():
            raise HTTPException(404, "Paket nicht gefunden")
        fd, tmp = tempfile.mkstemp(suffix=".zip", dir=settings.data_dir)
        os.close(fd)
        export.zip_kit(folder, Path(tmp), storage.remote_files(job, folder))
        return FileResponse(tmp, media_type="application/zip", filename=f"kit_{name}.zip",
                            background=BackgroundTask(os.unlink, tmp))

    @app.post("/api/shutdown")
    def shutdown(body: dict = Body(default={})):
        """The "Beenden" button: stop the review page server. A running task first answers 409 with its name;
        with {"force": true} it stops anyway (the task starts again at its last stage on the next start)."""
        running = [t for t in store.tasks.all() if t.get("state") == "running"]
        if running and not body.get("force"):
            raise HTTPException(409, f"Läuft gerade: {running[0].get('label') or running[0].get('kind')}")
        stop = getattr(app.state, "stop", None)
        if stop is None:
            raise HTTPException(501, "Beenden geht nur, wenn ClipForge mit `clipforge ui` gestartet wurde")
        threading.Timer(0.5, stop).start()          # answer first, then stop
        return {"ok": True, **start_commands()}

    @app.get("/api/storage/usage")
    def storage_usage(fresh: bool = False):
        """Where ClipForge keeps its files and how much space they take (usage.py, kept [usage] cache_s)."""
        from .. import usage
        return usage.measure(settings, fresh=fresh)

    @app.post("/api/storage/open")
    def storage_open(body: dict = Body(...)):
        """Open one of the measured folders in the file explorer (only those, never a path from elsewhere)."""
        from .. import usage
        path = str(body.get("path") or "")
        known = {loc["path"] for loc in usage.measure(settings)["locations"]}
        if path not in known or not Path(path).is_dir():
            raise HTTPException(404, "Ordner nicht gefunden")
        if hasattr(os, "startfile"):
            os.startfile(path)                  # Windows: Explorer
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
        return {"ok": True}

    @app.get("/media/{job_id}/{rel:path}")
    def media(job_id: str, rel: str):
        job = store.job(job_id)
        root = job.dir.resolve()
        p = (root / rel).resolve()
        if root not in p.parents:
            raise HTTPException(404, "Datei nicht gefunden")
        if not p.is_file():
            p = storage.remote(job, p)    # deleted after the copy: play the storage copy (Google Drive)
            if p is None:
                raise HTTPException(404, "Datei nicht gefunden (ist Google Drive gestartet?)")
        return FileResponse(p)

    @app.get("/v2", include_in_schema=False)
    @app.get("/v2/{rel:path}", include_in_schema=False)
    def old_v2(rel: str = ""):        # the new page lived under /v2 until 2026-12-02: old links keep working
        return RedirectResponse("/" + rel, status_code=301)

    if STATIC.joinpath("index.html").exists():
        # built app (webui/, `npm run build`): files as they are, any other path = the app (deep links)
        @app.get("/", include_in_schema=False)
        @app.get("/{rel:path}", include_in_schema=False)
        def ui(rel: str = ""):
            p = (STATIC / rel).resolve()
            if rel and STATIC.resolve() in p.parents and p.is_file():
                return FileResponse(p)
            # unknown API/media paths and missing files are 404, only page paths get the app
            if rel.split("/")[0] in ("api", "media", "assets", "vendor") or "." in rel.rsplit("/", 1)[-1]:
                raise HTTPException(404, "Nicht gefunden")
            return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
    return app


def serve(data_dir=None, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    import uvicorn

    settings = load_settings(None, data_dir)
    try:
        app = create_app(settings)
    except QueueLocked as e:
        raise SystemExit(str(e))
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"
    print(f"ClipForge Prüfliste: {url}  (Daten: {settings.data_dir}, beenden mit Ctrl+C)")
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    # Ctrl+C: the review page keeps connections open (video, polling), so wait at most a few seconds for them
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning",
                                           timeout_graceful_shutdown=3))
    app.state.stop = lambda: setattr(server, "should_exit", True)      # the "Beenden" button (/api/shutdown)
    server.run()
    print(f"ClipForge Prüfliste beendet. Wieder starten (aus jedem Ordner): {start_commands()['start_anywhere']}")
