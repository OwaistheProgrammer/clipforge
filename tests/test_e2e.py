"""End-to-end test on a 2.5-minute cut of the bench video, with a mocked LLM.

Uses the real Whisper (fast profile), face detection and FFmpeg. Skipped when the
bench video is missing. Takes about one minute.
"""

import json
import subprocess
import shutil
from pathlib import Path

import pytest

from clipforge import pipeline
from clipforge.config import ROOT, load_settings
from clipforge.models import Results

BENCH = ROOT / "data" / "bench" / "k9LRyn0sMGQ.mp4"


@pytest.fixture(scope="module")
def short_video(tmp_path_factory) -> Path:
    if not BENCH.exists() or not shutil.which("ffmpeg"):
        pytest.skip("bench video or ffmpeg missing")
    out = tmp_path_factory.mktemp("src") / "short.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "60", "-t", "150",
                    "-i", str(BENCH), "-c", "copy", str(out)], check=True)
    return out


def mock_llm(prompt: str) -> str:
    if '"titles"' in prompt:   # titles stage (moments added by signals)
        n = prompt.count("\n[")
        return json.dumps({"titles": [{"id": i, "title": f"Added {i}", "reason": "Test"} for i in range(1, n + 2)]})
    # pick two ranges by segment ids that exist in any transcript of 2.5 min
    return json.dumps({"candidates": [
        {"start_seg": 0, "end_seg": 1, "title": "First moment", "reason": "Test", "score": 70},
        {"start_seg": 12, "end_seg": 14, "title": "Second moment", "reason": "Test", "score": 85},
    ]})


@pytest.mark.slow
def test_full_pipeline(short_video, tmp_path):
    settings = load_settings("fast", tmp_path)
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    assert 1 <= len(res.clips) <= 3
    assert res.language == "en"
    for c in res.clips:
        assert 20 <= c.duration_s <= 61
        video = job_dir / c.video
        assert video.exists() and video.stat().st_size > 100_000
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-i", str(video)],
            capture_output=True, check=True).stdout)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        assert (v["width"], v["height"]) == (1080, 1920)
        assert (job_dir / c.srt).read_text(encoding="utf-8").strip()
    assert res.moments and (job_dir / "export" / "overview.html").exists()

    # second run: everything up to export must come from the cache
    logs: list[str] = []
    pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=logs.append)
    assert not any("[run]" in ln and "export" not in ln for ln in logs), logs
