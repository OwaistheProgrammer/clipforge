"""Watch folders (ported idea from AutoClip's OBS auto-capture): new recordings are queued automatically.

The person chooses folders (e.g. the OBS recording folder) on the review page or with `clipforge watch add`.
Kept in <data>/watch.json: {"enabled", "folders", "options", "seen"}. A file is queued once its size has not
changed for [watch] stable_s seconds (the recording is finished). Files that were already there when a folder
was added are not queued (no flood of old videos).
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

DEFAULTS = {"poll_s": 10, "stable_s": 20, "extensions": [".mp4", ".mkv", ".mov", ".flv", ".webm", ".ts"]}


class Watcher:
    def __init__(self, data_dir: Path, add_task, cfg: dict | None = None, log=print):
        self.file = Path(data_dir) / "watch.json"
        self.add_task = add_task          # (source, options) -> task id
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.log = log
        self.lock = threading.Lock()
        self.sizes: dict[str, tuple[int, float]] = {}    # path -> (size, first time seen with this size)
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    # --- state
    def load(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        return {"enabled": bool(d.get("enabled", True)), "folders": list(d.get("folders", [])),
                "options": dict(d.get("options", {})), "seen": dict(d.get("seen", {}))}

    def save(self, d: dict) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def view(self) -> dict:
        d = self.load()
        return {"enabled": d["enabled"], "folders": [{"path": f, "exists": Path(f).is_dir()} for f in d["folders"]],
                "options": d["options"], "queued": sum(1 for v in d["seen"].values() if v == "queued")}

    def _files(self, folder: str) -> list[Path]:
        p = Path(folder)
        if not p.is_dir():
            return []
        ext = {e.lower() for e in self.cfg["extensions"]}
        return [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in ext]

    def set(self, folders: list[str] | None = None, enabled: bool | None = None, options: dict | None = None) -> dict:
        with self.lock:
            d = self.load()
            if folders is not None:
                clean = []
                for f in folders:
                    f = str(Path(str(f).strip().strip('"')).expanduser())
                    if not Path(f).is_dir():
                        raise ValueError(f"Ordner nicht gefunden: {f}")
                    if f not in clean:
                        clean.append(f)
                for f in clean:
                    if f not in d["folders"]:          # a new folder: what is there now counts as old
                        for x in self._files(f):
                            d["seen"].setdefault(str(x), "old")
                d["folders"] = clean
            if enabled is not None:
                d["enabled"] = bool(enabled)
            if options is not None:
                d["options"] = options
            self.save(d)
            return self.view()

    # --- polling
    def check(self, now: float | None = None) -> list[str]:
        """One pass: queue finished new files. Returns the queued paths."""
        now = time.time() if now is None else now
        queued = []
        with self.lock:
            d = self.load()
            if not d["enabled"]:
                return []
            for folder in d["folders"]:
                for f in self._files(folder):
                    key = str(f)
                    if key in d["seen"]:
                        continue
                    try:
                        size = f.stat().st_size
                    except OSError:
                        continue
                    old = self.sizes.get(key)
                    if old is None or old[0] != size or size == 0:
                        self.sizes[key] = (size, now)
                        continue
                    if now - old[1] < self.cfg["stable_s"]:
                        continue
                    try:
                        self.add_task(key, d["options"])
                    except Exception as e:      # noqa: BLE001  (a bad file must not stop the watcher)
                        self.log(f"watch: {f.name} not queued: {e}")
                        d["seen"][key] = "error"
                        continue
                    d["seen"][key] = "queued"
                    self.sizes.pop(key, None)
                    queued.append(key)
                    self.log(f"watch: new recording queued: {f.name}")
            if queued or any(v == "error" for v in d["seen"].values()):
                self.save(d)
        return queued

    def _loop(self) -> None:
        while not self.stop.wait(self.cfg["poll_s"]):
            try:
                self.check()
            except Exception as e:      # noqa: BLE001
                self.log(f"watch: {e}")

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="clipforge-watch", daemon=True)
            self.thread.start()
