"""Task queue of the review server (M14): one task after the other, kept in <data>/queue.json.

Whisper, the LLM and FFmpeg share the RAM, so only one task runs at a time. The queue survives a restart:
a task that was running when the server stopped is queued again at the front (the stage cache makes it
continue where it stopped). Tasks can be cancelled (a queued one at once, a running one after its current
step), moved up and down, retried, and the whole queue can be paused. Quick editor previews (kind "plate")
go first. Only one server may run the queue of a data folder (queue.lock).

A task is a dict: task_id, kind (run | render | plate), spec (what to do, JSON), job_id, clip_id, label,
state (queued | running | done | failed | cancelled), step, log (last lines), error, note, created, started,
ended, cancel (requested). runners[kind](spec, log) does the work; log() raises Cancelled after a cancel.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

LOG = logging.getLogger("clipforge.queue")
OPEN = ("queued", "running")
STATES = ("queued", "running", "done", "failed", "cancelled")
FIRST = ("plate",)           # kinds that go before other queued tasks (a few seconds each)


class Cancelled(BaseException):
    """Raised inside a running task after the person cancelled it. A BaseException, so the pipeline's
    "a broken check must not stop the export" handlers (except Exception) do not swallow it."""


class QueueLocked(RuntimeError):
    """Another server already runs the queue of this data folder."""


class Queue:
    def __init__(self, path: Path | None, runners: dict[str, Callable] | None = None, start: bool = True,
                 start_lock: threading.Lock | None = None, keep: int = 100, log_lines: int = 200) -> None:
        """start_lock: held while a task switches to running (the server's edit lock: no edit is half written
        when a render starts). keep: finished tasks kept; log_lines: log lines kept per task ([queue] config)."""
        self.path = Path(path) if path else None
        self.runners = runners or {}
        self.start_lock = start_lock or threading.Lock()
        self.keep, self.log_lines = int(keep), int(log_lines)
        self.items: dict[str, dict] = {}
        self.order: list[str] = []        # queued task ids, first = next
        self.paused = False
        self.lock = threading.RLock()
        self.wake = threading.Condition(self.lock)
        self.next_id = 1
        self._started = False
        self._lockfile = None
        self._load()
        if start:
            self.start()

    def start(self) -> None:
        """Start the worker (after the runners are known: queued tasks from the last session run at once)."""
        with self.lock:
            if self._started:
                return
            self._own_folder()
            self._started = True
        threading.Thread(target=self._work, daemon=True, name="clipforge-queue").start()

    def _own_folder(self) -> None:
        """Only one worker per data folder (two would both run Whisper and overwrite each other's queue.json)."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path.with_suffix(".lock"), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            raise QueueLocked(f"Für {self.path.parent} läuft schon eine Prüfliste (anderer Port?). "
                              "Bitte zuerst beenden.") from None
        self._lockfile = f       # stays open while the server runs; the system frees it when the process ends

    # --- reading
    def all(self) -> list[dict]:
        with self.lock:
            return list(self.items.values())

    def busy_job(self, job_id: str) -> bool:
        """A task is working on this job now (edits wait; queued tasks read the job only when they start)."""
        return any(t.get("job_id") == job_id and t.get("state") == "running" for t in self.all())

    def pending(self, kind: str, job_id: str | None = None, clip_id: str | None = None,
                spec: dict | None = None) -> dict | None:
        """A queued task of this kind for the same job / clip / spec (no need to add it twice)."""
        for t in self.all():
            if t.get("state") != "queued" or t.get("kind") != kind:
                continue
            if job_id is not None and t.get("job_id") != job_id:
                continue
            if clip_id is not None and t.get("clip_id") != clip_id:
                continue
            if spec is not None and (t.get("spec") or {}) != spec:
                continue
            return t
        return None

    def view(self, t: dict, full: bool = True) -> dict:
        with self.lock:
            out = {k: v for k, v in t.items() if k not in ("log", "spec")}
            log = list(t.get("log") or [])
            out["position"] = self.order.index(t["task_id"]) + 1 if t["task_id"] in self.order else None
        out["log"] = log if full else log[-1:]
        return out

    def listing(self, full: bool = False) -> dict:
        """Running first, then queued in order, then finished (newest first)."""
        with self.lock:
            run = [t for t in self.items.values() if t["state"] == "running"]
            queued = [self.items[i] for i in self.order]
            done = sorted((t for t in self.items.values() if t["state"] not in OPEN),
                          key=lambda t: t.get("ended") or 0, reverse=True)
            return {"paused": self.paused, "tasks": [self.view(t, full) for t in run + queued + done]}

    # --- changing
    def add(self, kind: str, spec: dict, job_id: str | None = None, clip_id: str | None = None,
            label: str = "") -> dict:
        with self.lock:
            tid = f"t{self.next_id}"
            self.next_id += 1
            t = {"task_id": tid, "kind": kind, "spec": spec, "job_id": job_id, "clip_id": clip_id,
                 "label": label, "state": "queued", "step": "", "log": collections.deque(maxlen=self.log_lines),
                 "error": None, "note": "", "created": time.time(), "started": None, "ended": None,
                 "cancel": False}
            self.items[tid] = t
            if kind in FIRST:      # before the first queued task that is not a quick one
                at = next((i for i, x in enumerate(self.order) if self.items[x]["kind"] not in FIRST), len(self.order))
                self.order.insert(at, tid)
            else:
                self.order.append(tid)
            self._save()
            self.wake.notify_all()
            return t

    def cancel(self, tid: str) -> dict:
        with self.lock:
            t = self._get(tid)
            if t["state"] == "queued":
                self.order.remove(tid)
                t["state"], t["ended"] = "cancelled", time.time()
            elif t["state"] == "running":
                t["cancel"] = True          # stops at the next step (log line)
            else:
                raise ValueError("Die Aufgabe ist schon beendet")
            self._save()
            return t

    def move(self, tid: str, where: str) -> dict:
        with self.lock:
            t = self._get(tid)
            if tid not in self.order:
                raise ValueError("Nur wartende Aufgaben lassen sich verschieben")
            i = self.order.index(tid)
            j = {"up": i - 1, "down": i + 1, "top": 0, "bottom": len(self.order) - 1}.get(where)
            if j is None:
                raise ValueError("where: up, down, top oder bottom")
            j = max(0, min(len(self.order) - 1, j))
            self.order.insert(j, self.order.pop(i))
            self._save()
            return t

    def retry(self, tid: str) -> dict:
        """The same work again as a new task (a failed or cancelled one; the stage cache keeps what was done)."""
        with self.lock:
            t = self._get(tid)
            if t["state"] not in ("failed", "cancelled"):
                raise ValueError("Nur fehlgeschlagene oder abgebrochene Aufgaben lassen sich wiederholen")
            spec = t.get("spec") or {}
            same = self.pending(t["kind"], spec=spec)
            if same:
                return same
            return self.add(t["kind"], spec, job_id=t.get("job_id"), clip_id=t.get("clip_id"), label=t.get("label", ""))

    def remove(self, tid: str) -> None:
        with self.lock:
            t = self._get(tid)
            if t["state"] in OPEN:
                raise ValueError("Laufende oder wartende Aufgaben zuerst abbrechen")
            del self.items[tid]
            self._save()

    def clear_finished(self) -> int:
        with self.lock:
            gone = [k for k, t in self.items.items() if t["state"] not in OPEN]
            for k in gone:
                del self.items[k]
            self._save()
            return len(gone)

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            self.paused = paused
            self._save()
            self.wake.notify_all()

    def _get(self, tid: str) -> dict:
        t = self.items.get(tid)
        if t is None:
            raise KeyError(tid)
        return t

    # --- the worker
    def _next(self) -> dict:
        while True:
            with self.lock:
                while self.paused or not self.order:
                    self.wake.wait()
            # start_lock first, then the queue lock (the same order as an edit request: no deadlock)
            with self.start_lock, self.lock:
                if self.paused or not self.order:
                    continue
                t = self.items[self.order.pop(0)]
                t["state"], t["started"], t["cancel"] = "running", time.time(), False
                self._save()
                return t

    def _work(self) -> None:
        while True:
            try:
                self._one(self._next())
            except BaseException:  # noqa: BLE001 - the worker must never die (the queue would stop for good)
                LOG.exception("queue worker")
                time.sleep(1)

    def _one(self, t: dict) -> None:
        def log(line: str) -> None:
            line = str(line)
            t["log"].append(line)
            m = re.match(r"\s*\[run\]\s+(\S+)", line)
            if m:
                t["step"] = m.group(1)
            m = re.match(r"Job (\S+)\s", line)
            if m and not t["job_id"]:
                t["job_id"] = m.group(1)
            if t["cancel"]:
                raise Cancelled()
        try:
            run = self.runners.get(t["kind"])
            if run is None:
                raise ValueError(f"unknown task kind {t['kind']}")
            run(t["spec"], log)
            state, err = "done", None
        except Cancelled:
            state, err = "cancelled", None
            t["log"].append("Abgebrochen.")
        except BaseException as e:  # noqa: BLE001 - shown on the page (also SystemExit from a library)
            state, err = "failed", f"{type(e).__name__}: {e}"[:500]
            t["log"].append(f"FEHLER: {err}")
        with self.lock:
            t["state"], t["error"], t["ended"] = state, err, time.time()
            self._trim()
            self._save()

    def _trim(self) -> None:
        done = sorted((t for t in self.items.values() if t["state"] not in OPEN), key=lambda t: t.get("ended") or 0)
        for t in done[:max(0, len(done) - self.keep)]:
            del self.items[t["task_id"]]

    # --- keeping it on disk
    def _save(self) -> None:
        if self.path is None:
            return
        data = {"paused": self.paused, "next_id": self.next_id, "order": self.order,
                "tasks": [{**t, "log": list(t["log"])[-40:]} for t in self.items.values()]}
        text = json.dumps(data, ensure_ascii=False, indent=1)
        tmp = self.path.with_suffix(".tmp")
        for i in range(5):        # Windows: a virus scanner or the indexer may hold the file for a moment
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, self.path)
                return
            except OSError as e:
                if i == 4:
                    LOG.warning("queue.json not saved: %s", e)   # still in memory, saved with the next change
                    return
                time.sleep(0.1 * (i + 1))

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as e:
            # a broken file: keep it for a look, start empty (the jobs themselves are not in it)
            LOG.warning("queue.json unreadable (%s), kept as queue.json.bad", e)
            try:
                os.replace(self.path, self.path.with_suffix(".json.bad"))
            except OSError:
                pass
            return
        self.paused = bool(data.get("paused"))
        for t in data.get("tasks") or []:
            if not (isinstance(t, dict) and isinstance(t.get("task_id"), str) and t.get("state") in STATES):
                continue          # a damaged entry: skip it, keep the others
            t["log"] = collections.deque(t.get("log") or [], maxlen=self.log_lines)
            for k, v in (("kind", ""), ("spec", {}), ("job_id", None), ("clip_id", None), ("label", ""),
                         ("step", ""), ("error", None), ("note", ""), ("created", None), ("started", None),
                         ("ended", None), ("cancel", False)):
                t.setdefault(k, v)
            self.items[t["task_id"]] = t
        order = [i for i in data.get("order") or [] if i in self.items and self.items[i]["state"] == "queued"]
        # a task that was running when the server stopped: again first (its finished stages are cached)
        again = [t["task_id"] for t in self.items.values() if t["state"] == "running"]
        for i in again:
            t = self.items[i]
            if t.get("cancel"):
                t["state"], t["ended"] = "cancelled", time.time()
                continue
            t["state"], t["note"], t["started"] = "queued", "Nach Neustart fortgesetzt", None
        self.order = [i for i in again if self.items[i]["state"] == "queued"] + order
        self.order += [k for k, t in self.items.items() if t["state"] == "queued" and k not in self.order]
        nums = [int(k[1:]) for k in self.items if k[1:].isdigit()]
        try:
            first = int(data.get("next_id", 1))
        except (TypeError, ValueError):
            first = 1
        self.next_id = max([first] + [n + 1 for n in nums])
