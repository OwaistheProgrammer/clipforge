"""Model files that are not in git (M14b): what is missing and how to get it (`clipforge models`).

Sources live in config/models.toml. A file that exists is never downloaded again. Downloads go to a .part file
first, so a broken download never looks like a finished model.
"""

from __future__ import annotations

import os
import tomllib

import httpx

from .config import CONFIG_DIR, ROOT


def catalog() -> dict:
    return tomllib.loads((CONFIG_DIR / "models.toml").read_text(encoding="utf-8"))


def _present(entry: dict) -> bool:
    p = ROOT / entry["path"]
    if p.is_dir():                           # an OpenVINO model: every .xml graph with its .bin weights
        graphs = list(p.glob("*.xml"))
        return bool(graphs) and all(g.with_suffix(".bin").is_file() for g in graphs)
    return p.is_file() and p.stat().st_size > 0


def status() -> list[dict]:
    """Every known model with whether it is here (for setup --check and the settings page)."""
    cat = catalog()
    out = []
    for group in ("files", "whisper"):
        for name, e in cat.get(group, {}).items():
            out.append({"name": name, "group": group, "label": e["label"], "mb": e["mb"],
                        "needed": bool(e.get("needed")), "present": _present(e), "path": e["path"]})
    return out


def missing_needed() -> list[dict]:
    return [m for m in status() if m["needed"] and not m["present"]]


def has_intel_gpu() -> bool:
    try:
        import openvino
        return any(d.startswith("GPU") for d in openvino.Core().available_devices)
    except Exception:  # noqa: BLE001 - no OpenVINO device means: no
        return False


def _download_file(url: str, dest, log=print, timeout_s: float = 120) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=timeout_s) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    if part.stat().st_size == 0:
        part.unlink()
        raise RuntimeError(f"empty download: {url}")
    os.replace(part, dest)


def _download_repo(repo: str, dest, log=print) -> None:
    from huggingface_hub import snapshot_download
    snapshot_download(repo_id=repo, local_dir=str(dest))


def fetch(whisper: list[str], log=print) -> list[str]:
    """Download the needed files plus the chosen OpenVINO Whisper models. Returns the names that were loaded."""
    cat = catalog()
    todo = [("files", n, e) for n, e in cat.get("files", {}).items()]
    todo += [("whisper", n, cat["whisper"][n]) for n in whisper]
    loaded = []
    for group, name, e in todo:
        dest = ROOT / e["path"]
        if _present(e):
            log(f"  ok      {e['label']}")
            continue
        log(f"  laden   {e['label']} (ca. {e['mb']} MB) ...")
        if group == "files":
            _download_file(e["url"], dest, log)
        else:
            _download_repo(e["repo"], dest, log)
        if not _present(e):
            raise RuntimeError(f"{name}: download finished but {dest} is not a usable model")
        loaded.append(name)
    return loaded
