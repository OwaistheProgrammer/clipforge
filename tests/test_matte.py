"""Depth look: matte size, smoothing, render filter, hook split into the back file."""

import numpy as np
import pytest

from clipforge import options
from clipforge.config import load_settings
from clipforge.stages import captions, matte


def test_matte_size_keeps_aspect():
    assert matte.matte_size(1080, 1920, 480) == (270, 480)
    assert matte.matte_size(1920, 1080, 480) == (480, 270)
    w, h = matte.matte_size(1080, 1080, 480)
    assert w == h == 480


def test_split_ass():
    ass = ("[Script Info]\nStyle: Hook,x\n\n[Events]\nFormat: Layer\n"
           "Dialogue: 2,0:00:00.00,0:00:03.00,Hook,,0,0,0,,{\\fad(1,1)}TITLE\n"
           "Dialogue: 0,0:00:00.50,0:00:01.00,Default,,0,0,0,,hallo\n")
    front, back = matte.split_ass(ass)
    assert "TITLE" in back and "hallo" not in back
    assert "hallo" in front and "TITLE" not in front
    assert "Style: Hook,x" in front and "Style: Hook,x" in back


def test_render_filter(tmp_path):
    p = load_settings("fast", tmp_path).pipeline
    assert matte.render_filter(p, tmp_path, "9x16", 1080, 1920, None) == ""          # off
    p["depth"]["mode"] = "blur"
    assert matte.render_filter(p, tmp_path, "9x16", 1080, 1920, None) == ""          # no matte yet
    (tmp_path / "matte_9x16.mkv").write_bytes(b"x")
    f = matte.render_filter(p, tmp_path, "9x16", 1080, 1920, "../../fonts")
    assert f.startswith(",split[dp_a][dp_b];movie=matte_9x16.mkv,scale=1080:1920")
    assert "gblur=sigma=16" in f and "alphamerge" in f and "subtitles" not in f
    p["depth"]["mode"] = "title"
    assert matte.render_filter(p, tmp_path, "9x16", 1080, 1920, None) == ""          # no back file
    (tmp_path / "captions_back_9x16.ass").write_text("x")
    f = matte.render_filter(p, tmp_path, "9x16", 1080, 1920, "../../fonts")
    assert "subtitles=captions_back_9x16.ass:fontsdir=../../fonts" in f and "gblur" not in f
    p["depth"]["mode"] = "both"
    f = matte.render_filter(p, tmp_path, "9x16", 1080, 1920, None)
    assert "gblur" in f and "subtitles=captions_back_9x16.ass" in f


def test_title_mode_makes_hook_big(tmp_path):
    p = load_settings("fast", tmp_path).pipeline
    base = captions.style_for(p)["hook"]
    p["depth"]["mode"] = "title"
    big = captions.style_for(p)
    assert big["hook"]["font_size"] == 150 and big["hook"]["color"] == big["highlight"]
    assert big["hook"]["font_size"] > base["font_size"]


@pytest.mark.skipif(not matte.available(load_settings("fast").pipeline), reason="matte model missing")
def test_matter_finds_center_blob():
    m = matte.Matter(matte.model_file(load_settings("fast").pipeline), {"smooth": 0.0})
    img = np.zeros((480, 270, 3), np.uint8)
    out = m(img)
    assert out.shape == (480, 270) and out.dtype == np.uint8


def test_option(tmp_path):
    s = options.apply(load_settings("fast", tmp_path), {"depth": "both"})
    assert matte.mode(s.pipeline) == "both"
    with pytest.raises(ValueError):
        options.apply(load_settings("fast", tmp_path), {"depth": "deep"})
