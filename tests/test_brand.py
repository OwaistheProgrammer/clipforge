"""Brand kit: logo overlay and outro, both optional (off by default)."""

import json
import shutil
import subprocess

import pytest
from PIL import Image

from clipforge import brand, options, tools
from clipforge.config import load_settings


def test_off_by_default_and_switchable(tmp_path):
    s = load_settings("fast", tmp_path)
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (40, 20), (255, 0, 0, 200)).save(logo)
    s.pipeline["brand"]["logo"] = str(logo)
    assert brand.logo_file(s.pipeline) is None and brand.key(s.pipeline) == {}
    options.apply(s, {"brand": "on"})
    assert brand.logo_file(s.pipeline) == logo and brand.key(s.pipeline)["logo"]
    options.apply(s, {"brand_logo": False})
    assert brand.logo_file(s.pipeline) is None
    s.pipeline["brand"]["outro"] = "missing.mp4"
    assert brand.missing(s.pipeline) == ["brand outro not found: missing.mp4"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_logo_and_silent_outro_render(tmp_path):
    logo = tmp_path / "brand" / "logo.png"
    logo.parent.mkdir()
    Image.new("RGBA", (40, 20), (255, 0, 0, 255)).save(logo)
    clip_dir = tmp_path / "clips" / "c01"
    clip_dir.mkdir(parents=True)
    p = {"brand": {"enabled": True, "logo_pos": "top_left", "logo_width": 0.25, "logo_margin": 0.0, "logo_opacity": 1.0}}
    vf = "null" + brand.logo_filter("../../brand/logo.png", 160, p)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:size=160x120:rate=25",
                    "-f", "lavfi", "-i", "sine", "-t", "2", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "clip.mp4"], cwd=clip_dir, check=True)
    frame = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "clip.mp4", "-frames:v", "1",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], cwd=clip_dir, capture_output=True, check=True).stdout
    assert frame[0] > 150 and frame[(60 * 160 + 120) * 3] < 30      # logo top left, black elsewhere
    outro = tmp_path / "outro.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=white:size=320x320:rate=30",
                    "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(outro)], check=True)
    args = brand.outro_args("clip.mp4", outro, "out.mp4", 160, 120, 25, 48000, ["-c:v", "libx264"], "128k", False, 1.0)
    tools.ffmpeg(args, cwd=clip_dir)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
                                      str(clip_dir / "out.mp4")], capture_output=True, check=True).stdout)
    assert float(info["format"]["duration"]) == pytest.approx(3.0, abs=0.15)
