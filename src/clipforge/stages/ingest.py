"""Ingest: use a local file as-is or download a URL with yt-dlp, then make sure it is CFR."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

from .. import tools
from ..models import MODE_B_FIELDS, HeatPoint, SourceInfo

VERSION = "1"

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def is_url(value: str) -> bool:
    return bool(_URL_RE.match(value.strip()))


# host suffix -> platform name (exact host or a subdomain of it)
_PLATFORMS = {
    "youtube.com": "youtube", "youtu.be": "youtube", "youtube-nocookie.com": "youtube",
    "twitch.tv": "twitch", "kick.com": "kick",
    "x.com": "x", "twitter.com": "x", "t.co": "x",
    "instagram.com": "instagram", "instagr.am": "instagram",
    "tiktok.com": "tiktok",
}
# only long VODs on these platforms are worth mode b (short-video platforms are always mode a)
MODE_B_PLATFORMS = ("youtube", "twitch", "kick")


def platform_of(url: str) -> str:
    host = (urlparse(url.strip()).hostname or "").lower()
    for suffix, name in _PLATFORMS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return "other"


def video_format(platform: str) -> str:
    """yt-dlp format string. The size limit comes from format_sort res:<max> (short side), so portrait
    videos (TikTok 1080x1920) are not cut down to 1080 px height."""
    flt = {"tiktok": "[format_id!=download]",       # "download" carries a watermark
           "twitch": "[format_id!*=portrait]"}.get(platform, "")   # Twitch clips: landscape first
    return f"bv*{flt}+ba/b{flt}/bv*+ba/b" if flt else "bv*+ba/b"


def _base_opts(cookies_from_browser: str | None) -> dict:
    opts: dict = {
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
    return opts


def video_opts(platform: str, max_height: int, cookies_from_browser: str | None) -> dict:
    return {**_base_opts(cookies_from_browser), "format": video_format(platform),
            "format_sort": [f"res:{max_height}"], "merge_output_format": "mp4"}


def check_live(info: dict) -> None:
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise RuntimeError("this is a live stream (or not started yet); use the recording (VOD) after it ended")


def download(url: str, downloads_dir: Path, cookies_from_browser: str | None = None,
             max_height: int = 1080) -> tuple[Path, dict]:
    """Download with the yt-dlp Python API (no shell). Reuses an earlier download of the same video."""
    import yt_dlp

    downloads_dir.mkdir(parents=True, exist_ok=True)
    opts = {**video_opts(platform_of(url), max_height, cookies_from_browser),
            "outtmpl": str(downloads_dir / "%(extractor)s_%(id)s.%(ext)s")}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        check_live(info)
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


# --- mode b: metadata and audio first -------------------------------------------------------------

def fetch_metadata(url: str, cookies_from_browser: str | None = None, max_height: int = 1080) -> dict:
    """Metadata only (nothing downloaded). Format selection runs, so width/height/fps/format_id are
    those of the video format the sections will use."""
    import yt_dlp

    with yt_dlp.YoutubeDL(video_opts(platform_of(url), max_height, cookies_from_browser)) as ydl:
        info = ydl.extract_info(url, download=False)
    check_live(info)
    return {
        "id": info.get("id"), "title": info.get("title"), "heatmap": info.get("heatmap") or [],
        "extractor": info.get("extractor"), "duration": info.get("duration"),
        "width": info.get("width"), "height": info.get("height"), "fps": info.get("fps"),
        "format_id": info.get("format_id"),
        "has_video": info.get("vcodec") not in (None, "none") or bool(info.get("width")),
    }


def download_audio(url: str, downloads_dir: Path, cookies_from_browser: str | None = None) -> Path:
    """Audio only. Kick has no audio-only format: then the smallest video with sound (the audio stage
    takes the sound out of it)."""
    import yt_dlp

    downloads_dir.mkdir(parents=True, exist_ok=True)
    opts = {**_base_opts(cookies_from_browser), "format": "ba/worst*[acodec!=none]/worst",
            "outtmpl": str(downloads_dir / "%(extractor)s_%(id)s.audio.%(ext)s")}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        path = Path(ydl.prepare_filename(info))
        if not path.exists():
            info = ydl.extract_info(url, download=True)
            path = Path(ydl.prepare_filename(info))
    if not path.exists():
        raise RuntimeError(f"audio download finished but file not found: {path}")
    return path


def decide_mode(requested: str, platform: str | None, duration_s: float | None,
                above_minutes: float | None) -> tuple[str, str | None]:
    """("a"|"b", warning). requested: auto | a | b. platform None = local file (always a)."""
    requested = (requested or "auto").lower()
    if requested == "a":
        return "a", None
    if platform is None:
        return "a", ("mode b only works for links, a local file is always used whole (mode a)"
                     if requested == "b" else None)
    if platform not in MODE_B_PLATFORMS:
        return "a", (f"mode b is only for long videos on {', '.join(MODE_B_PLATFORMS)}, using mode a"
                     if requested == "b" else None)
    if not duration_s:
        return "a", ("the link has no known length, mode b needs it: using mode a"
                     if requested == "b" else None)
    if requested == "b":
        return "b", None
    return ("b" if above_minutes is not None and duration_s > above_minutes * 60 else "a"), None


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
        heatmap: list[dict] | None = None, title: str | None = None, mode: str = "a",
        above_minutes: float | None = None, max_height: int = 1080) -> dict:
    """heatmap/title: known metadata for a local file (e.g. the golden set); URLs bring their own.
    mode: auto | a | b (see [mode_b] in config/pipeline.toml); local files are always mode a."""
    warnings: list[str] = []
    meta: dict = {}
    if is_url(original):
        plat = platform_of(original)
        if (mode or "auto").lower() != "a" and plat in MODE_B_PLATFORMS:
            meta = fetch_metadata(original, cookies_from_browser, max_height)
            chosen, warn = decide_mode(mode, plat, meta.get("duration"), above_minutes)
        else:
            chosen, warn = decide_mode(mode, plat, None, above_minutes)
        warnings += [warn] if warn else []
        if chosen == "b":
            return _run_mode_b(job, original, meta, cookies_from_browser, downloads_dir, warnings)
        path, meta = download(original, downloads_dir, cookies_from_browser, max_height)
    else:
        _, warn = decide_mode(mode, None, None, above_minutes)
        warnings += [warn] if warn else []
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
    # mode a: without the mode b fields, so the file (and every cache key that hashes it) stays as before M9
    job.path("source.json").write_text(info.model_dump_json(indent=1, exclude=MODE_B_FIELDS), encoding="utf-8")
    _save_heat(job, meta.get("heatmap") or heatmap or [])
    return {"outputs": ["source.json", "heatmap.json"], "warnings": warnings}


def _save_heat(job, raw: list[dict]) -> None:
    heat = heat_points(raw)
    job.path("heatmap.json").write_text(json.dumps([h.model_dump() for h in heat]), encoding="utf-8")


def _run_mode_b(job, url: str, meta: dict, cookies_from_browser: str | None, downloads_dir: Path,
                warnings: list[str]) -> dict:
    """Mode b: keep the metadata, download only the sound. The video comes later in sections
    (stage fetch_sections), after the clips are chosen."""
    if meta.get("has_video") and not (meta.get("width") and meta.get("height")):
        warnings.append("the link does not tell the video size, it is taken from the first downloaded section")
    audio = download_audio(url, downloads_dir, cookies_from_browser)
    info = SourceInfo(path=str(audio), original=url, video_id=meta.get("id"), title=meta.get("title"),
                      mode="b", url=url, duration_s=meta.get("duration"), width=meta.get("width"),
                      height=meta.get("height"), fps=meta.get("fps"), has_video=meta.get("has_video"),
                      format_id=meta.get("format_id"))
    job.save_model("source.json", info)
    _save_heat(job, meta.get("heatmap") or [])
    return {"outputs": ["source.json", "heatmap.json"], "warnings": warnings}
