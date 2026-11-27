"""Ingest: use a local file as-is or download a URL with yt-dlp, then make sure it is CFR."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import tools
from ..models import HeatPoint, SourceInfo

VERSION = "1"

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def is_url(value: str) -> bool:
    return bool(_URL_RE.match(value.strip()))


def platform_of(url: str) -> str:
    u = url.lower()
    for name in ("youtube", "youtu.be", "twitch", "kick"):
        if name in u:
            return "youtube" if name == "youtu.be" else name
    return "other"


def download(url: str, downloads_dir: Path, cookies_from_browser: str | None = None,
             max_height: int = 1080) -> tuple[Path, dict]:
    """Download with the yt-dlp Python API (no shell). Reuses an earlier download of the same video."""
    import yt_dlp

    downloads_dir.mkdir(parents=True, exist_ok=True)
    opts: dict = {
        "format": f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(downloads_dir / "%(extractor)s_%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,      # a stalled connection is retried instead of hanging forever
        "retries": 10,
        "fragment_retries": 10,
    }
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
        if not path.exists():
            info = ydl.extract_info(url, download=True)
            path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    if not path.exists():
        raise RuntimeError(f"download finished but file not found: {path}")
    meta = {
        "id": info.get("id"),
        "title": info.get("title"),
        "heatmap": info.get("heatmap") or [],
        "extractor": info.get("extractor"),
    }
    return path, meta


def _is_vfr(probe: dict) -> tuple[bool, str]:
    v = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        return False, "0/1"
    r, avg = v.get("r_frame_rate", "0/1"), v.get("avg_frame_rate", "0/1")

    def f(x: str) -> float:
        n, d = x.split("/")
        return float(n) / float(d) if float(d) else 0.0

    fr, fa = f(r), f(avg)
    vfr = fr > 0 and fa > 0 and abs(fr - fa) / fr > 0.01
    return vfr, r


def to_cfr(src: Path, dst: Path, rate: str, encoder: str) -> None:
    venc = ["-c:v", "h264_qsv", "-global_quality", "20"] if encoder == "h264_qsv" \
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
    tools.ffmpeg(["-i", str(src), "-fps_mode", "cfr", "-r", rate, *venc, "-c:a", "copy", str(dst)])


def heat_points(raw: list[dict]) -> list[HeatPoint]:
    """yt-dlp heatmap (start_time/end_time) or our own format (start/end) -> HeatPoints."""
    return [HeatPoint(start=h.get("start_time", h.get("start")), end=h.get("end_time", h.get("end")),
                      value=h["value"]) for h in raw if "value" in h]


def run(job, original: str, encoders: list[str], cookies_from_browser: str | None, downloads_dir: Path,
        heatmap: list[dict] | None = None, title: str | None = None) -> dict:
    """heatmap/title: known metadata for a local file (e.g. the golden set); URLs bring their own."""
    warnings: list[str] = []
    meta: dict = {}
    if is_url(original):
        path, meta = download(original, downloads_dir, cookies_from_browser)
    else:
        path = Path(original).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"file not found: {path}")

    vfr, rate = _is_vfr(tools.ffprobe_json(path))
    converted = False
    if vfr:
        dst = job.path("source_cfr.mp4")
        enc = next((e for e in encoders if e in tools.available_encoders()), "libx264")
        warnings.append(f"variable frame rate found, converting to constant {rate} fps")
        to_cfr(path, dst, rate, enc)
        path, converted = dst, True

    info = SourceInfo(path=str(path), original=original, video_id=meta.get("id"),
                      title=meta.get("title") or title or Path(original).stem, converted_to_cfr=converted)
    job.save_model("source.json", info)
    heat = heat_points(meta.get("heatmap") or heatmap or [])
    job.path("heatmap.json").write_text(json.dumps([h.model_dump() for h in heat]), encoding="utf-8")
    return {"outputs": ["source.json", "heatmap.json"], "warnings": warnings}
