"""Free disk space once a job's clips are safe in the storage folder (e.g. Google Drive, [storage] copy_to).

clean(): after export.copy_out, the big inputs go: the downloaded source video (or mode b sound file), the
CFR copy, audio.wav and the mode b sections (source/sec_NN.mp4). Small files (transcript, moments, plan,
review, clips) stay, so the review page and the editor keep working.

Each deleted file is written to cleaned.json with its size and modification time. When the job is rendered
again, ensure_source() downloads the source again and restore() gives a re-made file of the same size its
old modification time back. The cache keys (path + size + mtime, jobs.file_key) then stay the same, so
Whisper and the LLM selection do not run again. Mode b sections are fetched again by the normal stage
(missing files are not cached, see sources.load_sections).

Only files inside the data folder are deleted, never the person's own video files.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .models import SourceInfo

FILE = "cleaned.json"


def cfg(pipeline: dict) -> dict:
    return pipeline.get("storage", {})


def _inside(path: Path, folder: Path) -> bool:
    try:
        return path.resolve().is_relative_to(folder.resolve())
    except OSError:
        return False


def _load(job) -> dict[str, list]:
    f = job.path(FILE)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def heavy_files(job, data_dir: Path) -> list[Path]:
    """The big files that can be had again: source download, CFR copy, audio.wav, mode b sections."""
    out: list[Path] = []
    try:
        src = job.load_model("source.json", SourceInfo)
    except (OSError, ValueError):
        return out
    path = Path(src.path)
    if _inside(path, data_dir) and not src.converted_to_cfr:   # a CFR copy cannot be made from the download alone
        out.append(path)
    out.append(job.path("audio.wav"))
    out += sorted(job.path("source").glob("sec_*.mp4")) if job.path("source").is_dir() else []
    return [p for p in out if p.is_file()]


def clean(job, pipeline: dict, data_dir: Path, log=print) -> int:
    """Delete the heavy files of a finished job (only with [storage] clean_after_copy). Returns bytes freed."""
    if not cfg(pipeline).get("clean_after_copy", False):
        return 0
    seen = _load(job)
    freed = 0
    for p in heavy_files(job, data_dir):
        st = p.stat()
        seen[str(p.resolve())] = [st.st_size, st.st_mtime]
        try:
            p.unlink()
            freed += st.st_size
        except OSError as e:          # e.g. the review page plays it right now
            log(f"WARNUNG: {p.name} konnte nicht gelöscht werden: {e}")
            seen.pop(str(p.resolve()), None)
    if freed:
        job.path(FILE).write_text(json.dumps(seen, indent=1), encoding="utf-8")
        log(f"Platz frei gemacht: {freed / 1e6:.0f} MB (Quellvideo und Ton, Clips sind in der Ablage)")
    return freed


def restore(job) -> None:
    """A deleted file that was made again with the same size gets its old modification time back."""
    for name, (size, mtime) in _load(job).items():
        p = Path(name)
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_size == size and int(st.st_mtime) != int(mtime):
            os.utime(p, (mtime, mtime))


def source_missing(job) -> bool:
    try:
        return not Path(job.load_model("source.json", SourceInfo).path).exists()
    except (OSError, ValueError):
        return False


def ensure_source(job, downloads_dir: Path, cookies_from_browser: str | None = None, max_height: int = 1080,
                  log=print) -> None:
    """Download the source video (mode b: the sound) again after clean(), to the same path as before.
    source.json and heatmap.json stay as they are (new view counts or heatmaps must not change the clips)."""
    if not source_missing(job):
        return
    from .stages import ingest

    src = job.load_model("source.json", SourceInfo)
    want = Path(src.path)
    if not ingest.is_url(src.original):
        raise FileNotFoundError(f"Quellvideo fehlt: {want}")
    log("Quellvideo wurde nach der Ablage-Kopie gelöscht, lade es neu ...")
    if src.mode == "b":
        got = ingest.download_audio(src.original, downloads_dir, cookies_from_browser)
    else:
        got, _ = ingest.download(src.original, downloads_dir, cookies_from_browser, max_height)
    if got.resolve() != want.resolve():
        want.parent.mkdir(parents=True, exist_ok=True)
        os.replace(got, want)
    restore(job)


def slim_export(job) -> int:
    """Older jobs (before 2026-12-02): every clip was copied up to 8 times (export/, posting/<platform>/, one ZIP
    per platform). Turn the posting videos into hard links and drop the ZIPs. Returns bytes freed."""
    from .models import Results

    out = job.path("export")
    if not out.is_dir():
        return 0
    freed = 0
    for z in out.glob("kit_*.zip"):
        freed += z.stat().st_size
        z.unlink()
    for v in out.glob("posting/*/*.mp4"):
        main = out / v.name
        if main.is_file() and v.stat().st_nlink == 1 and main.stat().st_size == v.stat().st_size:
            freed += v.stat().st_size
            v.unlink()
            try:
                os.link(main, v)
            except OSError:
                import shutil
                shutil.copy2(main, v)
                freed -= v.stat().st_size
    f = job.path("results.json")
    if f.exists():
        res = Results.model_validate_json(f.read_text(encoding="utf-8"))
        kits = {n: f"export/posting/{n}" for n in res.kits if job.path(f"export/posting/{n}").is_dir()}
        if kits != res.kits:
            job.save_model("results.json", res.model_copy(update={"kits": kits}))
    return freed


def slim_storage(root: Path) -> int:
    """The storage folder (e.g. Google Drive): no ZIPs and no second video in the posting folders. Bytes freed."""
    freed = 0
    if not root.is_dir():
        return 0
    for d in root.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        for f in [*d.glob("kit_*.zip"), *d.glob("posting/*/*.mp4")]:
            freed += f.stat().st_size
            f.unlink()
    return freed
