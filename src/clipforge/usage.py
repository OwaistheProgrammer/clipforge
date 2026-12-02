"""Where ClipForge keeps its files and how much space they take (storage page of the review app).

measure() walks the places ClipForge writes to: the data folder (jobs, downloads, golden set, ...), the storage
folder (e.g. Google Drive), the model files, the Ollama language models, the Hugging Face cache (faster-whisper)
and the program itself (.venv, webui). For every disk it also gives total, used and free space, so the page can
show "ClipForge takes 12 GB = 2.5 % of C:". Hard links (export/ and posting folders) are counted once.
The result is kept [usage] cache_s seconds: walking 50 GB of files takes a few seconds.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

from .config import MODELS_DIR, ROOT, Settings

_CACHE: dict[str, tuple[float, dict]] = {}
_LOCK = threading.Lock()

# names of the data folder's parts on the page (anything else: its folder name)
PART_LABELS = {
    "jobs": "Jobs (Clips, Transkripte, Arbeitsdateien)",
    "downloads": "Heruntergeladene Videos",
    "golden": "Golden Set (Testvideos für Messungen)",
    "eval": "Messläufe",
    "bench": "Tempotests",
    "train": "Trainingsdaten",
    "dialect": "Mundart-Proben",
    "uploads": "Hochgeladene Videos",
    "templates": "Editor-Vorlagen",
}


def du(path: Path, links: bool = False) -> tuple[int, int]:
    """Bytes and file count below path. links=True: a hard-linked file counts once (slower: one stat per file)."""
    total = count = 0
    seen: set[tuple[int, int]] = set()
    stack = [Path(path)]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    if links:
                        st = os.stat(e.path)        # DirEntry.stat() has no inode/link count on Windows
                        if st.st_nlink > 1:
                            if (st.st_dev, st.st_ino) in seen:
                                continue
                            seen.add((st.st_dev, st.st_ino))
                    else:
                        st = e.stat(follow_symlinks=False)
                    total += st.st_size
                    count += 1
                except OSError:
                    continue
    return total, count


def _disk(path: Path) -> str | None:
    """The disk (drive letter or mount) a path is on, e.g. 'C:\\'."""
    try:
        p = Path(path).resolve()
    except OSError:
        return None
    return p.anchor or "/"


def cloud_name(path: str) -> bool:
    """A folder of a cloud app (Google Drive, OneDrive, Dropbox, iCloud)?"""
    return any(w in path.lower() for w in ("drive", "ablage", "onedrive", "dropbox", "icloud"))


def ollama_dir(cfg: dict) -> Path:
    own = str(cfg.get("ollama_dir") or "").strip() or os.environ.get("OLLAMA_MODELS", "")
    return Path(own).expanduser() if own else Path.home() / ".ollama" / "models"


def hf_dir() -> Path:
    if own := os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE"):
        return Path(own)
    return Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")


def _ollama_models(path: Path, used: str | None) -> list[dict]:
    """The installed Ollama models from the manifests (name, size), the one ClipForge uses first."""
    out = []
    man = path / "manifests"
    for f in man.rglob("*") if man.is_dir() else []:
        if not f.is_file():
            continue
        try:
            import json
            layers = json.loads(f.read_text(encoding="utf-8")).get("layers", [])
        except (OSError, ValueError):
            continue
        rel = f.relative_to(man).parts
        name = f"{rel[-2]}:{rel[-1]}" if len(rel) >= 2 else f.name
        if rel and rel[-3:-2] and rel[-3] not in ("library",):        # namespaced models (user/model:tag)
            name = f"{rel[-3]}/{name}"
        out.append({"label": name, "bytes": sum(int(x.get("size", 0)) for x in layers),
                    "used": bool(used) and name == used})
    return sorted(out, key=lambda m: (not m["used"], -m["bytes"]))


def measure(settings: Settings, fresh: bool = False) -> dict:
    cfg = settings.pipeline.get("usage", {})
    key = str(settings.data_dir)
    with _LOCK:                                  # one walk at a time (the page may ask twice)
        hit = _CACHE.get(key)
        if hit and not fresh and time.time() - hit[0] < cfg.get("cache_s", 300):
            return hit[1]
        out = _measure(settings, cfg)
        _CACHE[key] = (time.time(), out)
        return out


def _measure(settings: Settings, cfg: dict) -> dict:
    t0 = time.perf_counter()
    locs: list[dict] = []
    data = settings.data_dir

    parts, small = [], {"label": "Listen und Einstellungen (Warteschlange, Radar, Posts ...)", "path": str(data),
                        "bytes": 0, "files": 0}
    for d in sorted(data.iterdir()) if data.is_dir() else []:
        if d.is_dir():
            size, n = du(d, links=True)
            parts.append({"label": PART_LABELS.get(d.name, d.name), "path": str(d), "bytes": size, "files": n})
        else:                                   # single files (queue.json, radar.json, ...): one line
            small["bytes"] += d.stat().st_size
            small["files"] += 1
    parts.sort(key=lambda p: -p["bytes"])
    if small["files"]:
        parts.append(small)
    locs.append({"id": "data", "label": "Arbeitsordner", "kind": "local", "path": str(data),
                 "bytes": sum(p["bytes"] for p in parts), "files": sum(p["files"] for p in parts), "parts": parts,
                 "note": "Downloads, Jobs und Clips. Nach der Kopie in die Ablage werden Videos hier gelöscht."})

    st = settings.pipeline.get("storage", {})
    target = str(st.get("copy_to") or "").strip()
    if target:
        root = Path(target).expanduser()
        ready = root.is_dir()
        size, n = du(root) if ready else (0, 0)
        jobs = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")] if ready else []
        cloud = cloud_name(target)
        locs.append({"id": "storage", "label": "Google Drive" if "meine ablage" in target.lower() or
                     "my drive" in target.lower() else "Ablage", "kind": "cloud" if cloud else "local",
                     "path": str(root), "bytes": size, "files": n, "ready": ready, "parts": [],
                     "note": f"Fertige Clips von {len(jobs)} Videos" if ready else
                     "Ordner nicht gefunden. Läuft Google Drive?"})

    arch = str(st.get("archive_to") or "").strip()
    if arch:
        root = Path(arch).expanduser()
        ready = root.is_dir()
        size, n = du(root) if ready else (0, 0)
        locs.append({"id": "archive", "label": "Google Drive (Archiv)" if "meine ablage" in arch.lower() else
                     "Archiv", "kind": "cloud" if cloud_name(arch) else "local", "path": str(root), "bytes": size,
                     "files": n, "ready": ready, "parts": [],
                     "note": "Testvideos und Messläufe (zurückholen: clipforge clean --unarchive)" if ready else
                     "Noch leer oder nicht erreichbar"})

    size, n = du(MODELS_DIR)
    locs.append({"id": "models", "label": "Modelle von ClipForge", "kind": "local", "path": str(MODELS_DIR),
                 "bytes": size, "files": n, "parts": [],
                 "note": "Whisper (OpenVINO), Gesichter, Lachen, Sprecher, Auswahl"})

    od = ollama_dir(cfg)
    if od.is_dir():
        size, n = du(od)
        llm = settings.profile.get("llm", {})
        used = llm.get("model") if (llm.get("provider") or llm.get("backend") or "ollama") == "ollama" else None
        models = _ollama_models(od, used)
        locs.append({"id": "ollama", "label": "Sprach-KI (Ollama)", "kind": "local", "path": str(od),
                     "bytes": size, "files": n, "parts": [{"label": m["label"] + (" · von ClipForge benutzt"
                                                                                  if m["used"] else ""),
                                                           "path": "", "bytes": m["bytes"], "files": 0}
                                                          for m in models],
                     "note": "Alle Ollama-Modelle, auch solche, die ClipForge nicht braucht."})

    hd = hf_dir()
    if hd.is_dir():
        size, n = du(hd)
        locs.append({"id": "hf", "label": "Whisper-Cache (Hugging Face)", "kind": "local", "path": str(hd),
                     "bytes": size, "files": n, "parts": [], "note": "faster-whisper und andere geladene Modelle"})

    prog = []
    for name, label in ((".venv", "Python-Umgebung"), ("webui/node_modules", "Bausteine der Oberfläche")):
        size, n = du(ROOT / name)
        prog.append({"label": label, "path": str(ROOT / name), "bytes": size, "files": n})
    locs.append({"id": "program", "label": "Programm", "kind": "local", "path": str(ROOT),
                 "bytes": sum(p["bytes"] for p in prog), "files": sum(p["files"] for p in prog), "parts": prog,
                 "note": "Code, Python-Pakete und die Bausteine der Oberfläche"})

    disks: dict[str, dict] = {}
    for loc in locs:
        d = _disk(Path(loc["path"]))
        loc["disk"] = d
        if d is None:
            continue
        if d not in disks:
            try:
                u = shutil.disk_usage(d)
                disks[d] = {"root": d, "total": u.total, "used": u.used, "free": u.free, "clipforge": 0,
                            "kind": loc["kind"]}
            except OSError:
                continue
        disks[d]["clipforge"] += loc["bytes"]
        if loc["kind"] == "cloud":
            # Drive for desktop reports the PC's disk here, not the Google account: use [usage] storage_quota_gb
            quota = float(cfg.get("storage_quota_gb") or 0) * 1e9
            disks[d].update(kind="cloud", total=quota or None, used=None,
                            free=max(0.0, quota - loc["bytes"]) if quota else None)
    return {"measured_at": time.time(), "seconds": round(time.perf_counter() - t0, 1), "locations": locs,
            "disks": list(disks.values()),
            "total_local": sum(l["bytes"] for l in locs if l["kind"] == "local"),
            "total_cloud": sum(l["bytes"] for l in locs if l["kind"] == "cloud")}
