"""Export: copy finished clips with readable names, write results.json and the overview page."""

from __future__ import annotations

import os
import re
import shutil
import time
import unicodedata
import zipfile
from pathlib import Path

from pydantic import ValidationError

from ..models import Candidates, ClipQc, ClipResult, Plan, ProbeInfo, Reframe, Results, SourceInfo, Transcript
from .. import brand, platforms, review, sources, tightcut
from . import collection as collection_stage
from . import overview, postcopy, quality

VERSION = "7"


def slug(text: str, max_len: int = 40) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return (t[:max_len].rstrip("-")) or "clip"


def place(src: Path, dst: Path) -> None:
    """Put a finished file into export/ without a second copy on disk: a hard link (same file, no extra space;
    export/ is rebuilt on every run), a normal copy where links do not work (other drive, FAT)."""
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def zip_kit(folder: Path, dest: Path, extra: dict[str, Path] | None = None) -> Path:
    """The posting folder of one platform as a ZIP (built when downloaded, not kept on disk).
    extra: name -> file for videos that are only in the storage folder now (storage.remote_files)."""
    files = {f.name: f for f in folder.iterdir() if f.is_file()}
    files = {**(extra or {}), **files}
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as z:   # videos do not compress: store only
        for name in sorted(files):
            z.write(files[name], name)
    return dest


def final_clips(job, qc_on: bool, skip: set[str] | None = None, rev=None) -> list:
    """The clips that get exported: review decisions, quality fixes, minus clips that were not rendered."""
    plan = job.load_model("plan.json", Plan)
    rev = rev if rev is not None else review.load(job)
    base = [c for c in review.apply(plan.clips, rev) if c.status != "rejected"]
    clips = quality.apply_fixes(base, quality.load_fixes(job)) if qc_on else base
    return [c for c in clips if c.clip_id not in (skip or set())]


def kit_formats(pipeline: dict, formats: list[str]) -> list[str]:
    """Formats that need a cover: those of the kit platforms that were rendered, else the first format."""
    pl = platforms.load()
    want = [pl[n]["format"] for n in postcopy.targets(pipeline) if pl[n]["format"] in formats]
    return list(dict.fromkeys(want)) or formats[:1]


def write_kits(out_dir: Path, items: list[dict], names: list[str], formats: list[str], pl: dict) -> dict[str, str]:
    """export/posting/<platform>/ with video, cover and post text per clip (videos and covers are hard links,
    no extra space). The ZIP per platform is made when it is downloaded (zip_kit, review page).
    items: {"base", "folder", "videos", "posts"} per clip in rank order. Returns platform -> folder."""
    kits = {}
    for n in names:
        fmt = pl[n]["format"] if pl[n]["format"] in formats else formats[0]
        d = out_dir / "posting" / n
        d.mkdir(parents=True, exist_ok=True)
        files = []
        for it in items:
            if fmt not in it["videos"]:
                continue
            video = d / f"{it['base']}.mp4"
            place(out_dir / Path(it["videos"][fmt]).name, video)
            files.append(video)
            cov = it["folder"] / f"cover_{fmt}.jpg"
            if cov.exists():
                place(cov, d / f"{it['base']}_cover.jpg")
                files.append(d / f"{it['base']}_cover.jpg")
            post = it["posts"].get(n)
            if post:
                (d / f"{it['base']}.txt").write_text(postcopy.as_text(post), encoding="utf-8", newline="\n")
                files.append(d / f"{it['base']}.txt")
        if not files:
            continue
        kits[n] = f"export/posting/{n}"
    return kits


def run(job, profile_name: str, warnings: list[str], render_min_score: int = 70,
        formats: list[str] | None = None, qc_on: bool = True, skip: set[str] | None = None, rev=None,
        pipeline: dict | None = None) -> dict:
    """skip: clip ids that were not rendered in this run (mode b: video could not be downloaded).
    rev: the review snapshot the run rendered with (default: review.json now)."""
    formats = formats or ["9x16"]
    plan = job.load_model("plan.json", Plan)
    rev = rev if rev is not None else review.load(job)
    base_clips = [c for c in review.apply(plan.clips, rev) if c.status != "rejected"]   # review UI decisions
    clips = final_clips(job, qc_on, skip, rev)
    planned = {c.clip_id: c for c in base_clips}
    src = job.load_model("source.json", SourceInfo)
    tr = job.load_model("transcript.json", Transcript)
    tr_words = review.all_words(tr)
    probe = job.load_model("probe.json", ProbeInfo)
    # moments.json = candidates with final scores (signals mixed in); older jobs only have candidates.json
    cands = job.load_model("moments.json" if job.path("moments.json").exists() else "candidates.json", Candidates)
    out_dir = job.path("export")
    if out_dir.exists():
        shutil.rmtree(out_dir)  # our own output folder: rebuilt on every run so no stale clips stay
    out_dir.mkdir()
    results, outputs, rendered = [], ["results.json", "export/overview.html"], {}
    series_files: dict[str, list[str]] = {}
    ranked = sorted(clips, key=lambda c: c.score, reverse=True)
    checked: dict[str, dict] = {}   # candidate id -> quality info for the overview
    pl = platforms.load()
    chosen = [n for n in platforms.chosen(pipeline or {}) if n in pl]
    kit_names = postcopy.targets(pipeline or {}) if (pipeline or {}).get("package", {}).get("enabled", True) else []
    kit_items: list[dict] = []
    outro_s = brand.outro_seconds(pipeline or {})    # the brand outro makes every clip longer
    for rank, c in enumerate(ranked, 1):
        folder = job.path(f"clips/{c.clip_id}")
        base = f"{rank:02d}_{slug(c.title)}" + (f"_p{c.part}of{c.parts}" if c.part else "")
        videos = {}
        for fmt in formats:
            name = f"{base}.mp4" if len(formats) == 1 else f"{base}_{fmt}.mp4"
            place(folder / f"clip_{fmt}.mp4", out_dir / name)
            videos[fmt] = f"export/{name}"
            outputs.append(f"export/{name}")
        cut_list = tightcut.load(folder)
        length = c.end - c.start - tightcut.removed(cut_list) + outro_s
        (out_dir / f"{base}.srt").write_text(tightcut.remap_srt((folder / "captions.srt").read_text(encoding="utf-8"),
                                                                 cut_list), encoding="utf-8")
        if c.series_id:
            series_files.setdefault(c.series_id, []).append(videos[formats[0]].removeprefix("export/"))
        else:
            rendered[c.candidate_id] = videos[formats[0]].removeprefix("export/")
        qpath = folder / "qc.json"
        qc = None
        if qc_on and qpath.exists():
            try:
                qc = ClipQc.model_validate_json(qpath.read_text(encoding="utf-8"))
            except ValidationError:
                qc = None
            if qc and (abs(qc.start - c.start) > 1e-3 or abs(qc.end - c.end) > 1e-3):
                qc = None     # from another plan or run
        b = planned[c.clip_id]
        status = qc.status if qc else "pass"
        issues = quality.issues_of(qc) if qc else []
        parts = qc.score.parts if qc and qc.score else {}
        if qc and not c.series_id:
            checked[c.candidate_id] = {"status": status, "issues": issues, "parts": parts,
                                       "total": qc.score.total if qc.score else None,
                                       "rounds": len(qc.rounds), "start": qc.start, "end": qc.end,
                                       "base_start": b.start, "base_end": b.end}
        posts = postcopy.posts_for(job, c) if kit_names else {}
        covers = {}
        for n in kit_names:
            f = pl[n]["format"] if pl[n]["format"] in formats else formats[0]
            if (folder / f"cover_{f}.jpg").exists():
                covers[n] = f"export/posting/{n}/{base}_cover.jpg"
        kit_items.append({"base": base, "folder": folder, "videos": videos, "posts": posts})
        plans = job.load_model(f"clips/{c.clip_id}/reframe.json", Reframe).formats
        fp = plans[formats[0]]
        results.append(ClipResult(clip_id=c.clip_id, title=c.title, reason=c.reason, score=c.score,
                                  start=c.start, end=c.end, duration_s=round(length, 2),
                                  video=videos[formats[0]], videos=videos, srt=f"export/{base}.srt",
                                  layout=fp.layout, layouts={f: plans[f].layout for f in formats},
                                  burned_subs=fp.burned_subs_action, series_id=c.series_id, part=c.part,
                                  parts=c.parts, status=status, qc_issues=issues, score_parts=parts,
                                  review=r.review if (r := rev.clips.get(c.clip_id)) and r.review != "rejected"
                                  else "proposed",
                                  words_key=review.words_key(rev, c.start, c.end, tr_words),
                                  edit_key=review.edit_key(c.edit),
                                  platforms={n: videos[pl[n]["format"]] for n in chosen if pl[n]["format"] in videos},
                                  platform_issues=[i for f in formats for i in platforms.checks_for(
                                      pipeline or {}, f, length, (out_dir / Path(videos[f]).name).stat().st_size)],
                                  posts=posts, covers=covers))
        outputs.append(f"export/{base}.srt")

    kits = write_kits(out_dir, kit_items, kit_names, formats, pl) if kit_names else {}
    outputs += list(kits.values())

    best = None      # best-of video (stage collection), copied like the clips
    col = collection_stage.load(job) if collection_stage.enabled(pipeline or {}) else None
    if col:
        have = [f for f in formats if f in col.videos and job.path(col.videos[f]).exists()]
        if have:
            vids = {}
            for f in have:
                name = "best_of.mp4" if len(have) == 1 else f"best_of_{f}.mp4"
                place(job.path(col.videos[f]), out_dir / name)
                vids[f] = f"export/{name}"
                outputs.append(f"export/{name}")
            best = {"title": col.title, "video": vids[have[0]], "videos": vids, "duration_s": col.duration_s,
                    "llm": col.llm, "chapters": [{"clip_id": ch.clip_id, "title": ch.title} for ch in col.chapters]}

    # overview page with every moment, rendered or not
    # mode b: only moments inside a downloaded section get a picture, the page shows a placeholder for the others
    thumbs = set()
    for c in [*cands.candidates, *cands.stories]:
        t = (c.start + c.end) / 2
        found = sources.locate(job, t)
        if found is not None:
            overview.thumbnail(found[0], max(0.0, t - found[1]), out_dir / "thumbs" / f"{c.id}.jpg")
            thumbs.add(c.id)
    page = overview.render_html(src.title or Path(src.original).name, probe.duration_s, cands.candidates, rendered,
                                probe.heatmap, render_min_score, tr.language, cands.stories, series_files,
                                checked, thumbs)
    (out_dir / "overview.html").write_text(page, encoding="utf-8")

    job.save_model("results.json", Results(job_id=job.manifest.job_id, source=src.original, language=tr.language,
                                           profile=profile_name, clips=results, moments=len(cands.candidates),
                                           overview="export/overview.html", warnings=warnings,
                                           kits=kits, collection=best))
    return {"outputs": outputs}


_STATE: dict[tuple[str, str], tuple[float, dict]] = {}     # (folder, job) -> (time, state): Drive folders are slow


def storage_state(job, pipeline: dict, fresh: bool = False) -> dict:
    """For the review page: is a storage folder set, is it there (Drive running), and the copy of this job.
    Kept [storage] state_cache_s seconds (the page asks every few seconds); fresh=True looks again."""
    st = pipeline.get("storage") or {}
    target = str(st.get("copy_to") or "").strip()
    if not target:
        return {"configured": False, "ready": False, "folder": None, "copied_at": None}
    jid = job.manifest.job_id
    key = (target, jid)
    hit = _STATE.get(key)
    if hit and not fresh and time.monotonic() - hit[0] < st.get("state_cache_s", 10.0):
        return hit[1]
    root = Path(target).expanduser()
    found = [d for d in root.glob(f"{jid[:8]}_*_{jid[-6:]}") if d.is_dir()] if root.is_dir() else []
    out = {"configured": True, "ready": root.is_dir(), "folder": str(found[0]) if found else None,
           "copied_at": found[0].stat().st_mtime if found else None}
    _STATE[key] = (time.monotonic(), out)
    return out


def _storage_ignore(folder: str, names: list[str]) -> set[str]:
    in_posting = Path(folder).parent.name == "posting"
    return {n for n in names if n.endswith(".zip") or (in_posting and n.endswith(".mp4"))}


def copy_out(job, pipeline: dict, log=print) -> Path | None:
    """[storage] copy_to (e.g. a Google Drive folder, set in config/local.toml [paths] copy_to): a copy of export/
    goes to <copy_to>/<date>_<title>_<job>/ after every run (replaced when the job is rendered again).
    Only a local folder copy: the Drive app uploads it, nothing here needs internet. Returns the folder or None."""
    target = str((pipeline.get("storage") or {}).get("copy_to") or "").strip()
    src = job.path("export")
    if not target or not src.is_dir():
        return None
    root = Path(target).expanduser()
    if not root.is_dir():
        log(f"WARNUNG: Ablage-Ordner nicht gefunden ({root}), Kopie übersprungen. Läuft Google Drive?")
        return None
    from .. import storage
    if storage.clips_away(job):        # the clips are only there now: that copy is complete, keep it as it is
        jid = job.manifest.job_id
        return next((d for d in root.glob(f"{jid[:8]}_*_{jid[-6:]}") if d.is_dir()), None)
    info = job.load_model("source.json", SourceInfo)
    jid = job.manifest.job_id
    name = f"{jid[:8]}_{slug(info.title or Path(info.original).stem)}_{jid[-6:]}"
    tmp = root / f".{name}.part"                  # copy first: a failed copy keeps the old one
    if tmp.exists():
        shutil.rmtree(tmp)
    # every video once: no ZIPs, the posting folders get only cover and post text (the video is in the main folder)
    shutil.copytree(src, tmp, ignore=_storage_ignore)
    for old in root.glob(f"*_{jid[-6:]}"):       # the same job again (title may have changed): replace
        if old.is_dir() and old.name.startswith(jid[:8]):
            shutil.rmtree(old)
    dest = root / name
    tmp.rename(dest)
    log(f"Kopie in der Ablage: {dest}")
    return dest
