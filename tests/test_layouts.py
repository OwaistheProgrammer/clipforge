"""Output formats and layouts (crop / blur / black / auto)."""

import pytest

from clipforge.config import load_settings
from clipforge.models import Face, FaceSample, Tracks
from clipforge.stages import captions, reframe, render

CFG = {"blur_zoom": 1.0, "auto_face_share": 0.5, "auto_second_face": 0.5, "auto_same_aspect": 0.2,
       "caption_in_video": 0.8}


def tracks_with(faces_per_sample: list[list[Face]], dominant: int | None = 0) -> Tracks:
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=dominant,
                  samples=[FaceSample(t=i * 0.2, faces=f) for i, f in enumerate(faces_per_sample)])


ONE = tracks_with([[Face(x=0.45, y=0.2, w=0.1, h=0.2, score=0.9, track_id=0)]] * 10)
TWO = tracks_with([[Face(x=0.2, y=0.2, w=0.1, h=0.2, score=0.9, track_id=0),
                    Face(x=0.7, y=0.2, w=0.09, h=0.19, score=0.9, track_id=1)]] * 10)
NONE = tracks_with([[]] * 10, dominant=None)


def test_auto_layout():
    assert reframe.choose_layout("auto", ONE, 1920, 1080, 1080, 1920, CFG) == "crop"
    assert reframe.choose_layout("auto", TWO, 1920, 1080, 1080, 1920, CFG) == "blur"
    assert reframe.choose_layout("auto", NONE, 1920, 1080, 1080, 1920, CFG) == "blur"
    # 16:9 source into 16:9 output: always crop (nothing to lose)
    assert reframe.choose_layout("auto", TWO, 1920, 1080, 1920, 1080, CFG) == "crop"


def test_blur_fits_whole_picture_and_places_captions_inside():
    fp = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="blur", layout_cfg=CFG)
    assert fp.layout == "blur" and (fp.crop_w, fp.crop_h) == (1920, 1080)
    assert reframe.fitted_box(1920, 1080, 1080, 1920) == (0, 656, 1080, 606)
    assert fp.caption_center_y == pytest.approx((656 + 0.8 * 606) / 1920, abs=0.002)


def test_blur_zoom_cuts_the_sides():
    fp = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="blur", layout_cfg={**CFG, "blur_zoom": 1.5})
    assert fp.crop_w == 1280 and fp.crop_h == 1080


@pytest.mark.parametrize("w,h", [(1080, 1920), (1080, 1350), (1080, 1080), (1920, 1080), (2520, 1080)])
def test_every_format_gives_valid_crop(w, h):
    for layout in ("crop", "blur", "black"):
        fp = reframe.plan(ONE, 1920, 1080, w, h, layout=layout, layout_cfg=CFG)
        x, y = reframe.crop_xy(fp, 1920, 1080)
        assert 0 <= x and x + fp.crop_w <= 1920 and 0 <= y and y + fp.crop_h <= 1080
        assert 0.05 <= fp.caption_center_y <= 0.95
        if layout == "crop":
            assert abs(fp.crop_w / fp.crop_h - w / h) < 0.01


def test_layout_filters():
    blur = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="blur", layout_cfg=CFG)
    f = render.layout_filter(blur, 0, 0, {"blur_sigma": 30, "blur_brightness": -0.08})
    assert "split[bgsrc][fgsrc]" in f and "overlay=0:656" in f and "boxblur" in f
    black = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="black", layout_cfg=CFG)
    assert "pad=1080:1920:0:656:black" in render.layout_filter(black, 0, 0, {})
    crop = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=CFG)
    assert render.layout_filter(crop, 656, 0, {}).startswith("crop=608:1080:656:0,scale=1080:1920")


def test_caption_style_scales_with_format():
    style = captions.load_style("default")
    tall = captions.scaled_style(style, 1080, 1920, None)
    wide = captions.scaled_style(style, 1920, 1080, None)
    assert tall["font_size"] == wide["font_size"]          # same shorter side
    assert wide["max_line_chars"] > tall["max_line_chars"]  # more words per line when wide
    assert 0 < wide["margin_v"] < 1080


def test_all_formats_in_config():
    s = load_settings()
    assert {"9x16", "4x5", "1x1", "16x9"} <= set(s.pipeline["format_sizes"])
    assert s.pipeline["output"]["layout"] == "auto"
