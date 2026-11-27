"""Probe: read duration, size, fps and audio presence with ffprobe."""

from __future__ import annotations

import json
from pathlib import Path

from .. import tools
from ..models import HeatPoint, ProbeInfo, SourceInfo

VERSION = "2"


def _rate(x: str) -> float:
    n, d = (x or "0/1").split("/")
    return float(n) / float(d) if float(d) else 0.0


def probe_file(path: Path) -> ProbeInfo:
    data = tools.ffprobe_json(path)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and
              not (s.get("disposition") or {}).get("attached_pic")), None)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    if v is None:
        # audio only (e.g. golden-set audio): transcript and selection work, rendering does not
        duration = float(data.get("format", {}).get("duration") or 0)
        return ProbeInfo(duration_s=duration, width=0, height=0, fps=0.0, has_audio=has_audio, has_video=False)
    w, h = int(v["width"]), int(v["height"])
    # Respect rotation metadata (phone videos): swap width/height for 90/270 degrees.
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(float(sd["rotation"]))) % 360
    if rot in (90, 270):
        w, h = h, w
    duration = float(data.get("format", {}).get("duration") or v.get("duration") or 0)
    return ProbeInfo(duration_s=duration, width=w, height=h,
                     fps=_rate(v.get("avg_frame_rate")) or _rate(v.get("r_frame_rate")),
                     has_audio=any(s.get("codec_type") == "audio" for s in streams))


def run(job) -> dict:
    src = job.load_model("source.json", SourceInfo)
    info = probe_file(Path(src.path))
    hm = job.path("heatmap.json")
    if hm.exists():
        info.heatmap = [HeatPoint(**h) for h in json.loads(hm.read_text(encoding="utf-8"))]
    if not info.has_audio:
        raise RuntimeError("the video has no audio track, nothing to transcribe")
    job.save_model("probe.json", info)
    return {"outputs": ["probe.json"]}
