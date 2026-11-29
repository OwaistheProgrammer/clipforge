"""Fetch sections (mode b): download only the video around the planned clips, in full quality.

Each clip gets [start - pad_s, end + pad_s] (clamped to the video), close ranges are merged, and a clip that
an earlier section already covers is not downloaded again. Files: source/sec_<n>.mp4, list: sections.json.

Time axis. yt-dlp cuts with FFmpeg: "-ss <start> -t <len> -i <url> ... -c copy" (no re-encode, keyframes
are not forced). Measured 2026-11-29 with FFmpeg 9.1 and yt-dlp 2026.11.23 on YouTube k9LRyn0sMGQ, asked
for 300.5-420.5 s (format 399+251, AV1 + Opus): the file has start_time 0 for both streams and is 120.02 s long;
the audio match against the job's audio.wav gave 300.500 s (correlation 1.00), against the separate bench
copy 300.536 s (0.96, other audio encoding), and video frames match the bench copy within one frame (40 ms).
A local cut with the same FFmpeg arguments shows why: stream copy keeps the video from the keyframe before
the cut (299.68 s) but marks those packets as "discard" in the MP4 edit list, so the file starts exactly at
the requested time. We do not rely on that: other FFmpeg versions,
HLS sources (Twitch) or a forced re-encode can start at the keyframe instead. The real start is measured:
the first match_seconds of the section's sound are matched (normalized cross-correlation) against
audio.wav (the whole source's sound, from ingest) from match_before_s before to match_after_s after the
requested start (a keyframe cut can only start earlier). The best peak must be clear (min_match, and
min_peak_margin above the best peak more than 0.1 s away), otherwise the result is not trusted. That
gives the source time of the section's first audio sample; minus the audio stream's start inside the file
(ffprobe start_time of the audio stream minus the container start_time) it is the source time at file
time 0 = offset_s. Without a clear match (silence, music loops, repeated jingles), offset_s falls back to
the requested start plus the container start_time from ffprobe, with a loud warning.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from .. import sources, tools
from ..models import PlannedClip, ProbeInfo, Section, Sections, SourceInfo
from .audio import read_wav_range
from .ingest import platform_of, video_opts

VERSION = "2"
SR = 16000


# --- planning ------------------------------------------------------------------------------------

def plan_ranges(spans: list[tuple[float, float]], pad: float, duration: float,
                merge_gap: float = 0.0) -> list[tuple[float, float]]:
    """Padded, clamped and merged download ranges for clip spans (source time)."""
    rs = sorted((max(0.0, s - pad), min(duration, e + pad) if duration > 0 else e + pad) for s, e in spans)
    out: list[list[float]] = []
    for s, e in rs:
        if out and s <= out[-1][1] + merge_gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(round(s, 3), round(e, 3)) for s, e in out]


class FetchError(sources.VideoUnavailable):
    """Mode b: more video was needed but could not be downloaded (network, yt-dlp, a broken file)."""


def missing_spans(sections: list[Section], spans: list[tuple[float, float]], margin: float,
                  duration: float = 0.0) -> list[tuple[float, float]]:
    """Clip spans that no section holds with `margin` to spare (the margin never reaches past the video)."""
    out = []
    for s, e in spans:
        a, b = max(0.0, s - margin), e + margin
        if duration > 0:
            b = max(e, min(b, duration))
        if sources.covering(sections, a, b, duration=duration or None) is None:
            out.append((s, e))
    return out


# --- download and measure ------------------------------------------------------------------------

VIDEO_EXTS = (".mp4", ".mkv", ".webm")


def pick_download(out: Path) -> Path | None:
    """The finished file yt-dlp wrote for outtmpl <stem>.%(ext)s: exactly <stem>.mp4/.mkv/.webm.
    Never a part file (<stem>.f399.mp4 before merging, .part, .ytdl)."""
    for ext in VIDEO_EXTS:
        f = out.with_name(out.stem + ext)
        if f.exists():
            return f
    return None


def check_streams(path: Path) -> dict:
    info = tools.ffprobe_json(path)
    kinds = {st.get("codec_type") for st in info.get("streams", [])}
    if not {"video", "audio"} <= kinds:
        raise FetchError(f"{path.name}: the download has no {'video' if 'video' not in kinds else 'sound'}")
    return info


def download_section(url: str, start: float, end: float, out: Path, max_height: int,
                     format_id: str | None = None, cookies_from_browser: str | None = None) -> Path:
    """Download source time [start, end] with the yt-dlp Python API (video + sound, mp4)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    out.parent.mkdir(parents=True, exist_ok=True)
    for old in out.parent.glob(out.stem + ".*"):   # leftovers of an aborted download (our own files)
        old.unlink()
    opts = video_opts(platform_of(url), max_height, cookies_from_browser)
    if format_id:   # the format the metadata chose (probe.json size), the generic rule if it is gone
        opts["format"] = f"{format_id}/{opts['format']}"
    opts.update({"outtmpl": str(out.parent / f"{out.stem}.%(ext)s"),
                 "download_ranges": download_range_func(None, [(start, end)]),
                 "force_keyframes_at_cuts": False})
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)
    got = pick_download(out)
    if got is None:
        left = sorted(f.name for f in out.parent.glob(out.stem + ".*"))
        raise FetchError(f"section download finished but no complete file was found for {out.name} ({left})")
    check_streams(got)
    if got != out:     # mkv/webm: same streams in an mp4 container
        tools.ffmpeg(["-i", str(got), "-map", "0", "-c", "copy", str(out)])
        got.unlink()
    return out


def _stream_starts(info: dict) -> tuple[float, float | None, float, int, int]:
    """(container start, audio stream start, duration, width, height) from ffprobe json."""
    fmt = info.get("format", {})
    f0 = float(fmt.get("start_time") or 0.0)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {}) or {}
    a0 = float(a["start_time"]) if a and a.get("start_time") not in (None, "N/A") else None
    return f0, a0, float(fmt.get("duration") or 0.0), int(v.get("width") or 0), int(v.get("height") or 0)


def decode_audio(path: Path, seconds: float) -> np.ndarray:
    """First `seconds` of a file's sound as 16 kHz mono float32 (from the first audio sample)."""
    proc = tools.run([tools._exe("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", str(path),
                      "-map", "0:a:0", "-t", f"{seconds:.3f}", "-ac", "1", "-ar", str(SR),
                      "-f", "s16le", "pipe:1"])
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def correlate(ref: np.ndarray, probe: np.ndarray) -> np.ndarray:
    """Normalized cross-correlation (0-1) of probe at every start sample of ref."""
    n, m = len(probe), len(ref)
    if n < SR // 2 or m < n:
        return np.zeros(0)
    probe = probe.astype(np.float64) - probe.mean()
    pn = np.linalg.norm(probe)
    if pn < 1e-3 * np.sqrt(n):          # silence: nothing to match
        return np.zeros(m - n + 1)
    size = 1 << int(np.ceil(np.log2(m + n)))
    corr = np.fft.irfft(np.fft.rfft(ref, size) * np.conj(np.fft.rfft(probe, size)), size)[: m - n + 1]
    c1 = np.concatenate([[0.0], np.cumsum(ref.astype(np.float64))])
    c2 = np.concatenate([[0.0], np.cumsum(ref.astype(np.float64) ** 2)])
    s1, s2 = c1[n:] - c1[:-n], c2[n:] - c2[:-n]
    var = np.maximum(s2 - s1 * s1 / n, 1e-6 * n)    # energy floor: quiet ref windows cannot score high
    return np.clip(corr / (np.sqrt(var) * pn), -1.0, 1.0)


def best_lag(ref: np.ndarray, probe: np.ndarray, exclude_s: float = 0.1) -> tuple[int, float, float]:
    """(sample index in ref where probe fits best, its correlation, best correlation more than exclude_s away)."""
    norm = correlate(ref, probe)
    if norm.size == 0:
        return 0, 0.0, 0.0
    k = int(np.argmax(norm))
    w = int(exclude_s * SR)
    rest = np.concatenate([norm[: max(0, k - w)], norm[k + w + 1:]])
    return k, float(norm[k]), float(rest.max()) if rest.size else 0.0


def measure_offset(path: Path, requested_start: float, audio_wav: Path | None,
                   cfg: dict) -> tuple[float, str, float | None, dict]:
    """(offset_s, method, match, ffprobe info). offset_s = source time at the section's file time 0.
    method: "xcorr" (checked by sound) or "ffprobe" (not checked: requested start + container start)."""
    info = tools.ffprobe_json(path)
    f0, a0, _, _, _ = _stream_starts(info)
    fallback = round(requested_start + f0, 3)
    if audio_wav is None or not audio_wav.exists() or a0 is None:
        return fallback, "ffprobe", None, info
    before, after = float(cfg.get("match_before_s", 12)), float(cfg.get("match_after_s", 0.5))
    secs = float(cfg.get("match_seconds", 20))
    probe = decode_audio(path, secs)
    ref_start = max(0.0, requested_start - before)
    ref = read_wav_range(audio_wav, ref_start, (requested_start + after - ref_start) + len(probe) / SR)
    lag, match, second = best_lag(ref, probe)
    if match >= float(cfg.get("min_match", 0.5)) and match - second >= float(cfg.get("min_peak_margin", 0.15)):
        first_audio = ref_start + lag / SR          # source time of the section's first audio sample
        return round(first_audio - (a0 - f0), 3), "xcorr", round(match, 3), info
    return fallback, "ffprobe", round(match, 3), info


def _fit_size(path: Path, info: dict, width: int, height: int) -> bool:
    """Make the section exactly probe width x height (crops are in those pixels). True if it was scaled."""
    _, _, _, w, h = _stream_starts(info)
    if not width or not height or (w, h) == (width, height):
        return False
    tmp = path.with_name(path.stem + "_fit.mp4")
    tools.ffmpeg(["-i", str(path), "-vf", f"scale={width}:{height}", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "18", "-c:a", "copy", str(tmp)])
    tmp.replace(path)
    return True


def _size_from_section(job, probe: ProbeInfo, info: dict) -> ProbeInfo:
    """The metadata had no video size: take it (and fps) from the first section and keep it in probe.json."""
    v = next((st for st in info.get("streams", []) if st.get("codec_type") == "video"), {}) or {}
    n, d = (v.get("avg_frame_rate") or "0/1").split("/")
    fps = float(n) / float(d) if float(d) else 0.0
    probe = probe.model_copy(update={"width": int(v.get("width") or 0), "height": int(v.get("height") or 0),
                                     "fps": fps or probe.fps})
    job.save_model("probe.json", probe)
    return probe


def _free_name(job, items: list[Section]) -> str:
    n = 1
    while job.path(f"source/sec_{n:02d}.mp4").exists() or any(s.file == f"sec_{n:02d}.mp4" for s in items):
        n += 1
    return f"sec_{n:02d}.mp4"


def fetch(job, settings, spans: list[tuple[float, float]], cookies_from_browser: str | None = None,
          log=print) -> tuple[list[Section], list[str]]:
    """Download what is missing for these clip spans. Returns (new sections, warnings).
    Download/yt-dlp errors raise FetchError."""
    cfg = settings.pipeline["mode_b"]
    src: SourceInfo = sources.source_info(job)
    probe = job.load_model("probe.json", ProbeInfo)
    secs = sources.load_sections(job)        # without deleted files and sections of another size/format
    dur = probe.duration_s
    todo = missing_spans(secs.items, spans, float(cfg.get("cover_margin_s", 0.5)), dur)
    if not todo:
        return [], []
    new, warnings = [], []
    job.path("source").mkdir(exist_ok=True)
    for start, end in plan_ranges(todo, float(cfg["pad_s"]), dur, float(cfg.get("merge_gap_s", 0))):
        same = next((s for s in secs.items if abs(s.requested[0] - start) < 1e-3
                     and abs(s.requested[1] - end) < 1e-3), None)
        if same is not None:      # asked for exactly this before: another download gives the same file
            warnings.append(f"{same.file} was already downloaded for {start:.1f}-{end:.1f} s but does not reach "
                            f"far enough ({same.offset_s:.2f}-{same.end_s:.2f} s), not downloading it again")
            continue
        name = _free_name(job, secs.items)
        t0 = time.perf_counter()
        try:
            out = download_section(src.url or src.original, start, end, job.path(f"source/{name}"),
                                   int(cfg.get("max_height", 1080)), src.format_id, cookies_from_browser)
            offset, method, match, info = measure_offset(out, start, job.path("audio.wav"), cfg)
        except FetchError:
            raise
        except Exception as e:   # noqa: BLE001 - network, yt-dlp, FFmpeg: one clear error type for the caller
            raise FetchError(f"could not download {start:.1f}-{end:.1f} s: {type(e).__name__}: {str(e)[:300]}") from e
        if probe.has_video and not probe.width:
            probe = _size_from_section(job, probe, info)
            warnings.append(f"video size unknown from the metadata, using {probe.width}x{probe.height} "
                            f"from {name}")
        elif _fit_size(out, info, probe.width, probe.height):
            warnings.append(f"{name}: video size differed from the metadata, scaled to {probe.width}x{probe.height}")
            info = tools.ffprobe_json(out)
        _, _, duration, w, h = _stream_starts(info)
        if method != "xcorr":
            warnings.append(f"WARNING {name}: the start time could NOT be checked by sound (match {match}); "
                            f"assuming it starts at {offset:.2f} s, the picture may be shifted against the captions")
        sec = Section(file=name, offset_s=offset, duration_s=round(duration, 3), requested=(start, end),
                      method=method, match=match, width=w, height=h, format_id=src.format_id)
        log(f"  [b]     {name}: asked {start:.1f}-{end:.1f} s, got {sec.offset_s:.2f}-{sec.end_s:.2f} s "
            f"({method}, {out.stat().st_size / 1e6:.0f} MB, {time.perf_counter() - t0:.0f} s)")
        secs.items.append(sec)
        new.append(sec)
        job.save_model(sources.SECTIONS, secs)
    for s, e in todo:
        if sources.covering(secs.items, s, e, duration=dur) is None:
            warnings.append(f"the downloaded sections do not fully cover {s:.1f}-{e:.1f} s")
    return new, warnings


def run(job, settings, clips: list[PlannedClip], cookies_from_browser: str | None = None, log=print) -> dict:
    retry = False
    try:
        _, warnings = fetch(job, settings, [(c.start, c.end) for c in clips], cookies_from_browser, log)
    except FetchError as e:   # keep what was downloaded; clips without video are skipped, next run tries again
        warnings, retry = [str(e)], True
    if not job.path(sources.SECTIONS).exists():
        job.save_model(sources.SECTIONS, sources.load_sections(job))
    files = [f"source/{s.file}" for s in sources.load_sections(job).items]
    return {"outputs": [sources.SECTIONS, *files], "warnings": warnings, "retry": retry}


def ensure(job, settings, clip: PlannedClip, cookies_from_browser: str | None = None, log=print) -> list[str]:
    """Load more ("Nachladen") when a clip's times moved outside the downloaded sections (quality fixes,
    later the editor). Mode a: nothing to do. Raises FetchError when the video cannot be had; the caller
    keeps the clip as it was (see pipeline.render_clip and quality.run_rounds)."""
    if not sources.is_mode_b(job):
        return []
    dur = sources.duration_of(job)
    if sources.covering(sources.load_sections(job).items, clip.start, clip.end, duration=dur) is not None:
        return []
    log(f"  [b]     {clip.clip_id}: {clip.start:.1f}-{clip.end:.1f} s is outside the sections, loading more")
    _, warnings = fetch(job, settings, [(clip.start, clip.end)], cookies_from_browser, log)
    if sources.covering(sources.load_sections(job).items, clip.start, clip.end, duration=dur) is None:
        raise FetchError(f"{clip.clip_id}: no video for {clip.start:.1f}-{clip.end:.1f} s after loading more"
                         + (f" ({'; '.join(warnings)[:300]})" if warnings else ""))
    return warnings


__all__ = ["plan_ranges", "missing_spans", "download_section", "measure_offset", "fetch", "run", "ensure",
           "FetchError", "pick_download", "best_lag", "Sections"]
