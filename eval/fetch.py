"""Download the golden-set videos (once) and save their heatmaps.

  uv run python eval/fetch.py

Files go to data/golden/<id>.mp4 and data/golden/<id>.json. Videos already downloaded
elsewhere (data/downloads, data/bench) are reused instead of downloaded again.
"""

from __future__ import annotations

import json
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from clipforge.stages.ingest import download  # noqa: E402

GOLDEN_DIR = ROOT / "data" / "golden"


def existing_copy(vid: str) -> Path | None:
    for p in (ROOT / "data" / "downloads" / f"youtube_{vid}.mp4", ROOT / "data" / "bench" / f"{vid}.mp4"):
        if p.exists():
            return p
    return None


def download_audio(url: str, target_dir: Path, vid: str) -> tuple[Path, dict]:
    """Audio only (enough for select-only evaluation, about 10x smaller than video)."""
    import yt_dlp

    opts = {"format": "ba[ext=m4a]/ba", "outtmpl": str(target_dir / f"{vid}.%(ext)s"), "noplaylist": True,
            "quiet": True, "no_warnings": True, "noprogress": True, "socket_timeout": 30, "retries": 10,
            "fragment_retries": 10}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))
    meta = {"id": vid, "title": info.get("title"), "duration": info.get("duration"),
            "heatmap": info.get("heatmap") or []}
    return path, meta


def download_motion(url: str, target_dir: Path, vid: str) -> Path:
    """Picture only, small (for motion / scene-cut studies of audio-only golden videos)."""
    import yt_dlp

    opts = {"format": "bv*[height<=360][ext=mp4]/bv*[height<=360]/wv*", "outtmpl": str(target_dir / f"{vid}.motion.%(ext)s"),
            "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True, "socket_timeout": 30,
            "retries": 10, "fragment_retries": 10}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--skip", nargs="*", default=[], help="video ids to skip this time")
    ap.add_argument("--motion", action="store_true", help="also fetch a 360p picture-only file for audio-only videos")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for v in cfg["video"]:
        vid = v["id"]
        if vid in args.skip:
            continue
        if args.motion and v.get("audio_only") and not list(GOLDEN_DIR.glob(f"{vid}.motion.*")):
            try:
                p = download_motion(f"https://www.youtube.com/watch?v={vid}", GOLDEN_DIR, vid)
                print(f"{vid}: {p.stat().st_size / 1e6:.0f} MB picture (360p)", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"{vid}: picture FAILED {str(e)[:200]}", flush=True)
        meta_path = GOLDEN_DIR / f"{vid}.json"
        if meta_path.exists():
            print(f"{vid}: already there")
            continue
        url = f"https://www.youtube.com/watch?v={vid}"
        local = existing_copy(vid)
        if v.get("audio_only") and not local:
            try:
                path, meta = download_audio(url, GOLDEN_DIR, vid)
            except Exception as e:  # noqa: BLE001 - one missing video must not stop the others
                print(f"{vid}: FAILED {str(e)[:200]}", flush=True)
                continue
            max_s = cfg["settings"].get("max_minutes", 45) * 60
            if (meta.get("duration") or 0) > max_s:
                print(f"{vid}: longer than the golden-set limit, remove it from golden.toml", flush=True)
            meta["file"] = str(path)
            meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{vid}: {path.stat().st_size / 1e6:.0f} MB audio, heatmap points {len(meta['heatmap'])}, "
                  f"{meta['title']}", flush=True)
            continue
        if local:
            # reuse the video file, only fetch metadata (heatmap)
            import yt_dlp
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            meta = {"id": vid, "title": info.get("title"), "heatmap": info.get("heatmap") or []}
            path = local
        else:
            tmp_dir = GOLDEN_DIR / "_dl"
            path, meta = download(url, tmp_dir, max_height=cfg["settings"]["max_height"])
            target = GOLDEN_DIR / f"{vid}.mp4"
            shutil.move(str(path), target)
            path = target
        meta["file"] = str(path)
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{vid}: {path.stat().st_size / 1e6:.0f} MB, heatmap points {len(meta['heatmap'])}, {meta['title']}",
              flush=True)


if __name__ == "__main__":
    main()
