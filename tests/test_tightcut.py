"""Tight Cut: pauses between words are cut out, speech stays."""

import json
import shutil
import subprocess

import pytest

from clipforge import tightcut
from clipforge.models import Word


def words(*spans):
    return [Word(w=f"w{i}", start=a, end=b) for i, (a, b) in enumerate(spans)]


CFG = {"enabled": True, "min_gap_s": 0.7, "keep_s": 0.15, "min_cut_s": 0.3}


def test_cuts_only_long_inner_pauses():
    ws = words((10.0, 11.0), (11.2, 12.0), (14.0, 15.0), (15.5, 16.0))
    assert tightcut.cuts(ws, 10.0, 17.0, CFG) == [(2.15, 3.85)]          # 2 s pause -> 0.3 s left
    assert tightcut.cuts(ws, 10.0, 17.0, {**CFG, "enabled": False}) == []
    assert tightcut.cuts(ws, 10.0, 17.0, {**CFG, "min_gap_s": 3.0}) == []


def test_remap_and_srt():
    cuts = [(2.0, 3.0), (5.0, 5.5)]
    assert tightcut.remap(1.0, cuts) == 1.0
    assert tightcut.remap(2.5, cuts) == 2.0           # inside a cut: its start
    assert tightcut.remap(4.0, cuts) == 3.0
    assert tightcut.remap(6.0, cuts) == pytest.approx(4.5)
    srt = "1\n00:00:04,000 --> 00:00:06,000\nhallo\n"
    assert tightcut.remap_srt(srt, cuts) == "1\n00:00:03,000 --> 00:00:04,500\nhallo\n"
    assert tightcut.removed(cuts) == 1.5


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_filters_shorten_video_and_audio(tmp_path):
    src = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "6", "-c:v", "libx264", "-c:a", "aac", "-shortest",
                    str(src)], check=True)
    cuts = [(1.0, 2.0), (3.0, 4.5)]
    out = tmp_path / "out.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-vf", "null" + tightcut.video_filter(cuts), "-af", tightcut.audio_filter(cuts), str(out)], check=True)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
                                      "-of", "json", str(out)], capture_output=True, check=True).stdout)
    for s in info["streams"]:
        assert float(s["duration"]) == pytest.approx(3.5, abs=0.15), s
