"""Where to read the source video for a time range.

Mode a: the whole video file, offset 0. Mode b: a downloaded section (source/sec_<n>.mp4) that covers the
range; source time t is at file time t - offset. Every stage that reads video frames or cuts the video
(track, subs, render, export thumbnails) goes through source_for(), so JSON times stay in source time.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from .jobs import file_key
from .models import ProbeInfo, Section, Sections, SourceInfo

SECTIONS = "sections.json"
EDGE_SLACK_S = 0.5     # a section asked from 0 (or up to the end) covers the video edge even if it is a bit short
EDGE_EPS_S = 0.05


class VideoUnavailable(RuntimeError):
    """Mode b: the video for a time range is not there and could not be loaded (network, yt-dlp, ...)."""


class SectionMissing(VideoUnavailable):
    """Mode b: no downloaded section covers the asked time range (fetch_sections.ensure must run first)."""


def source_info(job) -> SourceInfo:
    return job.load_model("source.json", SourceInfo)


def is_mode_b(job) -> bool:
    return source_info(job).mode == "b"


def _probe(job) -> ProbeInfo | None:
    try:
        return job.load_model("probe.json", ProbeInfo) if job.path("probe.json").exists() else None
    except ValidationError:
        return None


def usable(job, sec: Section, src: SourceInfo, probe: ProbeInfo | None) -> bool:
    """A section only counts when its file is still there and it has the size/format the job uses now."""
    if not job.path(f"source/{sec.file}").exists():
        return False
    if probe is not None and probe.width and sec.width and (sec.width, sec.height) != (probe.width, probe.height):
        return False
    return not (src.format_id and sec.format_id and sec.format_id != src.format_id)


def load_sections(job) -> Sections:
    """sections.json without sections that are gone or do not fit (deleted file, other size or format)."""
    src = source_info(job)
    secs = Sections(url=src.url or src.original)
    if job.path(SECTIONS).exists():
        try:
            secs = job.load_model(SECTIONS, Sections)
        except ValidationError:
            pass
    probe = _probe(job)
    secs.items = [s for s in secs.items if usable(job, s, src, probe)]
    return secs


def span_of(sec: Section, duration: float | None = None) -> tuple[float, float]:
    """Source range a section can serve. Asked from 0 / up to the end of the video: the video edge counts
    as covered with EDGE_SLACK_S to spare (keyframe and rounding differences at the very start/end)."""
    lo, hi = sec.offset_s, sec.end_s
    if sec.requested[0] <= EDGE_EPS_S and sec.offset_s <= EDGE_SLACK_S:
        lo = min(lo, 0.0) - EDGE_SLACK_S
    if duration and sec.requested[1] >= duration - EDGE_EPS_S and sec.end_s >= duration - EDGE_SLACK_S:
        hi = max(hi, duration) + EDGE_SLACK_S
    return lo, hi


def covering(sections: list[Section], start: float, end: float, margin: float = 0.0,
             duration: float | None = None) -> Section | None:
    """First (oldest) section that holds [start - margin, end + margin]. The oldest wins so a clip keeps
    its section (and its cache keys) when more sections are added later."""
    for s in sections:
        lo, hi = span_of(s, duration)
        if lo <= start - margin + 1e-6 and hi >= end + margin - 1e-6:
            return s
    return None


def duration_of(job) -> float | None:
    p = _probe(job)
    return p.duration_s if p else None


def source_for(job, start: float, end: float) -> tuple[Path, float]:
    """(video file, offset) to read source time [start, end]. Seek to max(0, start - offset) in that file."""
    src = source_info(job)
    if src.mode != "b":
        return Path(src.path), 0.0
    sec = covering(load_sections(job).items, start, end, duration=duration_of(job))
    if sec is None:
        raise SectionMissing(f"no downloaded section covers {start:.1f}-{end:.1f} s")
    return job.path(f"source/{sec.file}"), sec.offset_s


def locate(job, t: float) -> tuple[Path, float] | None:
    """Like source_for for one moment, None when mode b has no section there."""
    try:
        return source_for(job, t, t)
    except SectionMissing:
        return None


def video_key(job, start: float, end: float) -> str:
    """Cache identity of the video behind [start, end]. Mode a: the same key as before M9."""
    path, offset = source_for(job, start, end)
    return file_key(path) if not is_mode_b(job) else f"{file_key(path)}@{offset:.3f}"
