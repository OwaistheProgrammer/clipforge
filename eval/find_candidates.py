"""Find golden-set candidates on YouTube: right length and a "most replayed" heatmap.

Example:
  uv run python eval/find_candidates.py "deutscher podcast folge" "twitch stream highlights" --min 8 --max 30
Prints one line per hit; copy good ones into eval/golden.toml.
"""

from __future__ import annotations

import argparse

import yt_dlp


def search(query: str, n: int) -> list[dict]:
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True}) as ydl:
        return ydl.extract_info(f"ytsearch{n}:{query}", download=False).get("entries") or []


def details(video_id: str) -> dict:
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
        return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="+")
    ap.add_argument("--min", type=float, default=8, help="min minutes")
    ap.add_argument("--max", type=float, default=30, help="max minutes")
    ap.add_argument("-n", type=int, default=8, help="search results per query")
    ap.add_argument("--take", type=int, default=2, help="hits per query")
    args = ap.parse_args()
    for q in args.queries:
        taken = 0
        for e in search(q, args.n):
            d = (e.get("duration") or 0) / 60
            if not (args.min <= d <= args.max):
                continue
            try:
                info = details(e["id"])
            except yt_dlp.utils.DownloadError:
                continue
            if not info.get("heatmap"):
                continue
            print(f"{q} | {e['id']} | {d:.1f} min | {info.get('language')} | {info.get('view_count')} views | {info.get('title')}",
                  flush=True)
            taken += 1
            if taken >= args.take:
                break


if __name__ == "__main__":
    main()
