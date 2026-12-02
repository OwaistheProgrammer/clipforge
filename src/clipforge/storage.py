"""Free disk space once a job's clips are safe in the storage folder (e.g. Google Drive, [storage] copy_to).

clean(): after export.copy_out, the big inputs go: the downloaded source video (or mode b sound file), the
CFR copy, audio.wav and the mode b sections (source/sec_NN.mp4). Small files (transcript, moments, plan,
review, clips) stay, so the review page and the editor keep working.

Each deleted file is written to cleaned.json with its size and modification time. When the job is rendered
again, ensure_source() downloads the source again and restore() gives a re-made file of the same size its
old modification time back. The cache keys (path + size + mtime, jobs.file_key) then stay the same, so
Whisper and the LLM selection do not run again. Mode b sections are fetched again by the normal stage
(missing files are not cached, see sources.load_sections).

With [storage] clean_clips_after_copy the finished clip videos go too (export/, posting folders, clips/<id>/,
best-of): they are in the storage folder. cleaned.json then also names the storage copy of each one; the review
page plays and downloads that copy (remote()), and a new render first copies them back (restore_clips()) so
unchanged clips are not rendered again. Editor preview videos (plate_*.mp4) stay, they are not in the storage.

Only files inside the data folder are deleted, never the person's own video files.
"""

from __future__ import annotations

import json
import os
import shutil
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


def _same_bytes(a: Path, b: Path, n: int = 1 << 20) -> bool:
    """Same file content? (size first, then start and end compared: enough for rendered videos)"""
    try:
        if os.path.samefile(a, b):
            return True
        size = a.stat().st_size
        if size != b.stat().st_size:
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            if fa.read(n) != fb.read(n):
                return False
            fa.seek(max(0, size - n))
            fb.seek(max(0, size - n))
            return fa.read(n) == fb.read(n)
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


def clean(job, pipeline: dict, data_dir: Path, log=print, copied: Path | None = None) -> int:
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
    if cfg(pipeline).get("clean_clips_after_copy", False) and copied is not None:
        freed += clean_clips(job, copied, log)
    return freed


def clip_twins(job, dest: Path) -> dict[Path, Path]:
    """Every clip video of the job that has the same content in the storage copy dest: local -> storage file."""
    exp = job.path("export")
    twins: dict[Path, Path] = {}
    for e in exp.glob("*.mp4") if exp.is_dir() else []:
        d = dest / e.name
        if d.is_file() and d.stat().st_size == e.stat().st_size:
            twins[e] = d
    mains = list(twins)
    for v in exp.glob("posting/*/*.mp4") if exp.is_dir() else []:   # posting videos are the export ones
        if (exp / v.name) in twins:
            twins[v] = twins[exp / v.name]
    for v in job.dir.rglob("*.mp4"):                  # clips/<id>/clip_<fmt>.mp4, best-of videos
        rel = v.relative_to(job.dir).parts
        if v in twins or len(rel) == 1 or rel[0] in ("export", "source") or v.name.startswith("plate_"):
            continue
        twin = next((twins[e] for e in mains if _same_bytes(v, e)), None)
        if twin is not None:
            twins[v] = twin
    return twins


def clean_clips(job, dest: Path, log=print) -> int:
    """Delete the clip videos that are safe in the storage copy dest. Returns bytes freed (hard links count once)."""
    seen = _load(job)
    freed = 0
    for local, remote_file in clip_twins(job, dest).items():
        st = local.stat()
        try:
            local.unlink()
        except OSError as e:          # e.g. the review page plays it right now
            log(f"WARNUNG: {local.name} konnte nicht gelöscht werden: {e}")
            continue
        seen[str(local.resolve())] = [st.st_size, st.st_mtime, str(remote_file)]
        if st.st_nlink <= 1:          # the last name of the file: now the space is free
            freed += st.st_size
    if seen:
        job.path(FILE).write_text(json.dumps(seen, indent=1), encoding="utf-8")
    if freed:
        log(f"Clips nur noch in der Ablage: {freed / 1e6:.0f} MB frei gemacht")
    return freed


def remote(job, local: Path) -> Path | None:
    """The storage copy of a deleted clip video (None if it was not deleted or the storage is not there)."""
    rec = _load(job).get(str(Path(local).resolve()))
    if rec and len(rec) > 2 and not Path(local).exists():
        r = Path(rec[2])
        return r if r.is_file() else None
    return None


def _in_export(job, name: str) -> bool:
    try:
        return Path(name).relative_to(job.dir.resolve()).parts[0] == "export"
    except ValueError:
        return False


def remote_files(job, folder: Path) -> dict[str, Path]:
    """Deleted clip videos of one folder (e.g. export/posting/tiktok) whose storage copy is there: name -> file."""
    folder = Path(folder).resolve()
    out = {}
    for k, v in _load(job).items():
        p = Path(k)
        if len(v) > 2 and p.parent == folder and not p.exists() and Path(v[2]).is_file():
            out[p.name] = Path(v[2])
    return out


def clips_away(job) -> bool:
    """Are the exported clip videos of this job only in the storage folder now? (then a new copy would lose them)"""
    return any(len(v) > 2 and _in_export(job, k) and not Path(k).exists() for k, v in _load(job).items())


def restore_clips(job, log=print) -> int:
    """Before a new render: copy the deleted clip videos back from the storage folder (old modification time),
    so the cache keeps every clip that does not change. Files under export/ are made again by the export stage.
    Returns the number of files back; a clip whose storage copy is missing is just rendered again."""
    back = 0
    seen = _load(job)
    gone = [k for k, v in seen.items() if len(v) > 2 and _in_export(job, k)]
    if gone:                           # export/ is made again by this run (names may change): forget those
        for k in gone:
            seen.pop(k)
        job.path(FILE).write_text(json.dumps(seen, indent=1), encoding="utf-8")
    for name, rec in seen.items():
        p = Path(name)
        if len(rec) < 3 or p.exists():
            continue
        r = Path(rec[2])
        if not r.is_file():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(r, p)
        back += 1
    if back:
        log(f"{back} Clips aus der Ablage zurückgeholt")
        restore(job)
    return back


def restore(job) -> None:
    """A deleted file that was made again with the same size gets its old modification time back."""
    for name, (size, mtime, *_) in _load(job).items():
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


ARCHIVE = "archive.json"        # in the data folder: files moved to the archive folder (clean --archive)


def _archive_list(data_dir: Path) -> dict[str, int]:
    f = Path(data_dir) / ARCHIVE
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def archive(data_dir: Path, target: Path, folders: list[str], min_mb: float, log=print) -> int:
    """Move the big files of the test and measurement folders (golden set, eval runs, ...) to target (e.g. Google
    Drive). Small files (heatmaps, transcripts, results) stay, so lists and results keep working. Each file is
    copied first, checked by size and only then deleted. archive.json lists them for unarchive(). Bytes moved."""
    data_dir, target = Path(data_dir), Path(target)
    moved = _archive_list(data_dir)
    done = 0
    for name in folders:
        root = data_dir / name
        for f in sorted(root.rglob("*")) if root.is_dir() else []:
            if not f.is_file() or f.stat().st_size < min_mb * 1e6 or f.name.endswith(".part"):
                continue
            rel = f.relative_to(data_dir).as_posix()
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            shutil.copy2(f, tmp)
            size = f.stat().st_size
            if tmp.stat().st_size != size:
                tmp.unlink()
                log(f"WARNUNG: {rel} nicht gleich gross kopiert, bleibt auf dem PC")
                continue
            os.replace(tmp, dest)
            f.unlink()
            moved[rel] = size
            done += size
            (data_dir / ARCHIVE).write_text(json.dumps(moved, indent=1), encoding="utf-8")
            log(f"  {rel}: {size / 1e6:.0f} MB")
    return done


def unarchive(data_dir: Path, target: Path, log=print) -> int:
    """Copy the archived files back to the data folder (e.g. for a new golden set measurement). Bytes back."""
    data_dir, target = Path(data_dir), Path(target)
    moved = _archive_list(data_dir)
    back = 0
    for rel, size in list(moved.items()):
        src, dst = target / rel, data_dir / rel
        if dst.exists() or not src.is_file():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        back += size
        log(f"  {rel}: {size / 1e6:.0f} MB")
    return back
