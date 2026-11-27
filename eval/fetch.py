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


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--skip", nargs="*", default=[], help="video ids to skip this time")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for v in cfg["video"]:
        vid = v["id"]
        if vid in args.skip:
            continue
        meta_path = GOLDEN_DIR / f"{vid}.json"
        if meta_path.exists():
            print(f"{vid}: already there")
            continue
        url = f"https://www.youtube.com/watch?v={vid}"
        local = existing_copy(vid)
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
