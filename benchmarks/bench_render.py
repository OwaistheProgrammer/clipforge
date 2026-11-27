"""Benchmark the final render step with different H.264 encoders.

Renders a 45 s 1080x1920 clip: cut -> crop -> scale -> burn ASS -> loudnorm.
FFmpeg runs with cwd = output folder and relative paths (Windows-safe subtitles filter).

Usage:
  uv run python benchmarks/bench_render.py --video data/bench/k9LRyn0sMGQ.mp4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,78,&H00FFFFFF,&H0000D4FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,90,90,520,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

ENCODERS = {
    "h264_qsv": ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "23"],
    "libx264_veryfast": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"],
    "libx264_medium": ["-c:v", "libx264", "-preset", "medium", "-crf", "21"],
}


def write_ass(path: Path, seconds: int) -> None:
    lines = [ASS]
    for i in range(0, seconds * 2):  # one "word" every 0.5 s, like word-by-word captions
        s, e = i * 0.5, i * 0.5 + 0.5
        fmt = lambda t: f"0:{int(t // 60):02d}:{t % 60:05.2f}"
        lines.append(f"Dialogue: 0,{fmt(s)},{fmt(e)},Default,,0,0,0,,WORD {i}\n")
    path.write_text("".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--start", type=float, default=300)
    ap.add_argument("--seconds", type=int, default=45)
    ap.add_argument("--outdir", type=Path, default=Path("benchmarks/results/render"))
    args = ap.parse_args()

    args.outdir.mkdir(parents=True, exist_ok=True)
    write_ass(args.outdir / "captions.ass", args.seconds)
    src = str(args.video.resolve())
    # 16:9 1080p -> 9:16 crop of 608x1080 centered, then scale to 1080x1920
    vf = "crop=608:1080:656:0,scale=1080:1920:flags=lanczos,subtitles=captions.ass"
    results = []
    for name, enc in ENCODERS.items():
        out = f"clip_{name}.mp4"
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-ss", str(args.start), "-t", str(args.seconds), "-i", src,
               "-vf", vf, *enc, "-pix_fmt", "nv12" if "qsv" in name else "yuv420p",
               "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "160k",
               "-movflags", "+faststart", out]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, cwd=args.outdir, capture_output=True, text=True)
        dt = time.perf_counter() - t0
        size = (args.outdir / out).stat().st_size / 2**20 if p.returncode == 0 else None
        r = {"encoder": name, "ok": p.returncode == 0, "render_s": round(dt, 1),
             "speed_x": round(args.seconds / dt, 2), "size_mb": round(size, 1) if size else None,
             "error": p.stderr[-300:] if p.returncode else None}
        print(json.dumps(r))
        results.append(r)
    (args.outdir / "render.json").write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
