"""Job folders, manifest and stage cache.

A job folder holds one manifest.json plus one JSON file per stage. A stage is
skipped when its cache key (stage name + version + input keys + params) matches
the one stored in the manifest and its outputs still exist.
"""

from __future__ import annotations

import hashlib
import os
import json
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from .models import Manifest, SourceRef, StageRecord

T = TypeVar("T", bound=BaseModel)


def file_key(path: Path) -> str:
    """Cheap identity for big files: path + size + modification time (no hashing)."""
    st = path.stat()
    return f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}"


def json_key(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def make_cache_key(stage: str, version: str, **parts: Any) -> str:
    blob = json.dumps({"stage": stage, "version": version, **parts}, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Job:
    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.manifest_path = folder / "manifest.json"
        self.manifest = Manifest.model_validate_json(self.manifest_path.read_text(encoding="utf-8"))

    # --- creation / lookup ---------------------------------------------------
    @classmethod
    def create(cls, jobs_dir: Path, source: SourceRef, profile: str) -> "Job":
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        job_id = f"{stamp}-{secrets.token_hex(3)}"
        folder = jobs_dir / job_id
        folder.mkdir(parents=True)
        m = Manifest(job_id=job_id, created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                     source=source, profile=profile)
        (folder / "manifest.json").write_text(m.model_dump_json(indent=1), encoding="utf-8")
        return cls(folder)

    @classmethod
    def find_existing(cls, jobs_dir: Path, source: SourceRef) -> "Job | None":
        """Reuse the newest job for the same source so the cache works across runs."""
        if not jobs_dir.exists():
            return None
        for folder in sorted(jobs_dir.iterdir(), reverse=True):
            mp = folder / "manifest.json"
            if not mp.exists():
                continue
            try:
                m = Manifest.model_validate_json(mp.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if m.source.kind == source.kind and m.source.value == source.value:
                return cls(folder)
        return None

    # --- files ---------------------------------------------------------------
    def path(self, name: str) -> Path:
        return self.dir / name

    def save_model(self, name: str, model: BaseModel) -> Path:
        p = self.path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(model.model_dump_json(indent=1), encoding="utf-8")
        os.replace(tmp, p)      # atomic: a reader in another thread never sees half a file
        return p

    def load_model(self, name: str, cls_: type[T]) -> T:
        return cls_.model_validate_json(self.path(name).read_text(encoding="utf-8"))

    def save_manifest(self) -> None:
        self.manifest_path.write_text(self.manifest.model_dump_json(indent=1), encoding="utf-8")

    # --- cache ---------------------------------------------------------------
    def is_cached(self, stage: str, cache_key: str) -> bool:
        rec = self.manifest.stages.get(stage)
        if not rec or rec.status != "done" or rec.cache_key != cache_key:
            return False
        return all(self.path(o).exists() for o in rec.outputs)

    def run_stage(self, stage: str, version: str, cache_key: str, fn: Callable[[], dict],
                  log: Callable[[str], None] = print) -> StageRecord:
        """Run fn() unless cached. fn returns {"outputs": [...], "device": ..., "warnings": [...]}
        and optionally "retry": True (result is usable but must not be cached, e.g. the LLM was down)."""
        if self.is_cached(stage, cache_key):
            log(f"  [cache] {stage}")
            return self.manifest.stages[stage]
        log(f"  [run]   {stage} ...")
        t0 = time.perf_counter()
        info = fn()
        rec = StageRecord(status="retry" if info.get("retry") else "done", version=version, cache_key=cache_key,
                          outputs=info.get("outputs", []), device=info.get("device"),
                          duration_s=round(time.perf_counter() - t0, 2), warnings=info.get("warnings", []))
        self.manifest.stages[stage] = rec
        self.save_manifest()
        for w in rec.warnings:
            log(f"  [warn]  {stage}: {w}")
        log(f"  [done]  {stage} in {rec.duration_s:.1f}s" + (f" on {rec.device}" if rec.device else ""))
        return rec
