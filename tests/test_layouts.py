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
    assert reframe.choose_layout("auto", TWO, 1920, 1080, 1080, 1920, CFG) == "split"   # two people side by side
    assert reframe.choose_layout("auto", TWO, 1920, 1080, 1080, 1920, {**CFG, "auto_split": False}) == "blur"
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


FOLLOW = {**CFG, "follow": True, "follow_deadzone": 0.15, "follow_smooth_s": 0.6, "follow_max_speed": 0.35,
          "follow_jump": 0.25, "follow_tolerance": 0.002}


def moving(xs: list[float], start: float = 100.0) -> Tracks:
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0,
                  samples=[FaceSample(t=start + i * 0.2, faces=[Face(x=x - 0.05, y=0.2, w=0.1, h=0.2, score=0.9,
                                                                       track_id=0)]) for i, x in enumerate(xs)])


def eval_expr(expr: str, t: float) -> float:
    """Evaluate the FFmpeg crop expression in Python (if/lt only)."""
    return eval(expr.replace("if(", "_if(").replace("lt(", "_lt("),
                {"_if": lambda c, a, b: a if c else b, "_lt": lambda a, b: a < b, "t": t})


def test_follow_stands_still_for_small_moves():
    tr = moving([0.5 + 0.02 * ((i % 4) - 2) for i in range(50)])      # jitter of +-4 % of the width
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=FOLLOW, clip_start=100.0)
    assert len(fp.keyframes) == 1


def test_follow_pans_softly_and_jumps_on_cuts():
    walk = [0.3 + 0.4 * min(i / 25, 1) for i in range(50)]           # walks from left to right in 5 s
    fp = reframe.plan(moving(walk), 1920, 1080, 1080, 1920, layout="crop", layout_cfg=FOLLOW, clip_start=100.0)
    assert len(fp.keyframes) > 2 and fp.keyframes[0].t >= 0
    xs = [k.cx for k in fp.keyframes]
    assert xs == sorted(xs) and xs[-1] > xs[0] + 0.2                   # follows to the right, never back
    speed = max((b.cx - a.cx) / (b.t - a.t) for a, b in zip(fp.keyframes, fp.keyframes[1:]) if b.t > a.t)
    assert speed <= 0.35 * (608 / 1920) + 1e-6                          # limited pan speed
    cut = moving([0.25] * 20 + [0.75] * 20)
    fp = reframe.plan(cut, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=FOLLOW, clip_start=100.0)
    before = [k for k in fp.keyframes if k.t < 3.9]
    after = [k for k in fp.keyframes if k.t >= 4.0]
    assert before[-1].cx < 0.35 and after[0].cx > 0.65                 # no slow pan across the cut


def test_crop_expression_matches_keyframes():
    walk = [0.3 + 0.4 * min(i / 25, 1) for i in range(50)]
    fp = reframe.plan(moving(walk), 1920, 1080, 1080, 1920, layout="crop", layout_cfg=FOLLOW, clip_start=100.0)
    expr = reframe.crop_x_expr(fp, 1920, 1080)
    for k in fp.keyframes:
        assert abs(eval_expr(expr, k.t) - reframe.crop_xy(fp, 1920, 1080, k)[0]) <= 1
    assert all(0 <= eval_expr(expr, t / 10) <= 1920 - 608 for t in range(0, 120))
    f = render.layout_filter(fp, expr, 0, {})
    assert f.startswith("crop=608:1080:'if(") and "scale=1080:1920" in f


CAM = tracks_with([[Face(x=0.84, y=0.72, w=0.08, h=0.14, score=0.9, track_id=0)]] * 10)   # webcam bottom right


def test_split_two_speakers():
    fp = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="auto", layout_cfg=CFG)
    assert fp.layout == "split" and len(fp.panels) == 2 and fp.caption_center_y == 0.5
    top, bottom = fp.panels
    assert top.out_h + bottom.out_h == 1920
    assert top.x + top.w / 2 < bottom.x + bottom.w / 2          # left person on top
    for p in fp.panels:
        assert 0 <= p.x and p.x + p.w <= 1920 and 0 <= p.y and p.y + p.h <= 1080
        assert abs(p.w / p.h - 1080 / p.out_h) < 0.01            # no stretching
    f = render.layout_filter(fp, 0, 0, {})
    assert f.startswith("split=2[pin0][pin1];") and f.endswith("vstack=inputs=2,setsar=1")


def test_facecam_layout():
    assert reframe.choose_layout("auto", CAM, 1920, 1080, 1080, 1920, CFG) == "facecam"
    fp = reframe.plan(CAM, 1920, 1080, 1080, 1920, layout="auto", layout_cfg=CFG)
    cam, game = fp.panels
    assert cam.out_h == 768 and game.out_h == 1152
    assert cam.x <= 0.84 * 1920 and cam.x + cam.w >= 0.92 * 1920   # the webcam face is inside the top panel
    assert abs(game.w / game.h - 1080 / 1152) < 0.01
    # a big face in the middle is a person, not a webcam
    assert reframe.facecam_box(ONE, reframe.DEFAULTS) is None


def test_split_falls_back_when_not_possible():
    fp = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG)
    assert fp.layout == "face_center" and not fp.panels
    wide = reframe.plan(TWO, 1920, 1080, 1920, 1080, layout="auto", layout_cfg=CFG)
    assert wide.layout != "split"                                 # stacking only for tall formats


ZOOM = {**CFG, "peak_zoom": 1.12, "peak_zoom_before_s": 0.3, "peak_zoom_hold_s": 2.0, "peak_zoom_anchor_y": 0.4}


def test_peak_zoom_window():
    fp = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=ZOOM, clip_start=100.0,
                      peak=110.0, clip_end=140.0)
    assert fp.zoom == [(9.7, 11.7)] and fp.zoom_factor == 1.12
    assert "eval=frame" in render.zoom_filter(fp) and "crop=1080:1920" in render.zoom_filter(fp)
    end = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=ZOOM, clip_start=100.0,
                       peak=139.0, clip_end=140.0)
    assert end.zoom == [(38.7, 40.0)]                      # cut at the clip end
    assert not reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=ZOOM).zoom   # no peak
    blur = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="blur", layout_cfg=ZOOM, peak=110.0)
    assert not blur.zoom and render.zoom_filter(blur) == ""
    off = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="crop", layout_cfg={**ZOOM, "peak_zoom": 1.0},
                       peak=110.0, clip_start=100.0)
    assert not off.zoom


def test_peak_zoom_renders_with_ffmpeg(tmp_path):
    import json
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    fp = reframe.plan(ONE, 1920, 1080, 216, 384, layout="crop", layout_cfg=ZOOM, clip_start=0.0, peak=0.8,
                      clip_end=2.0)
    out = tmp_path / "z.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=s=216x384:r=10:d=2", "-vf", "null" + render.zoom_filter(fp),
                    "-c:v", "libx264", "-preset", "ultrafast", str(out)], check=True)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json",
                                      str(out)], capture_output=True, check=True).stdout)["streams"][0]
    assert (info["width"], info["height"], int(info["nb_read_frames"])) == (216, 384, 20)


def test_moving_crop_renders_with_ffmpeg(tmp_path):
    import json
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    walk = [0.3 + 0.4 * min(i / 10, 1) for i in range(15)]           # 3 s at 5 fps
    fp = reframe.plan(moving(walk, start=0.0), 960, 540, 270, 480, layout="crop", layout_cfg=FOLLOW)
    assert len(fp.keyframes) > 1
    vf = render.layout_filter(fp, reframe.crop_x_expr(fp, 960, 540), 0, {})
    out = tmp_path / "m.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=s=960x540:r=10:d=3", "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast",
                    str(out)], check=True)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)],
                                     capture_output=True, check=True).stdout)["streams"][0]
    assert (info["width"], info["height"]) == (270, 480)


def F(x, y, w, h, tid):
    return Face(x=x, y=y, w=w, h=h, score=0.9, track_id=tid)


def test_facecam_split_into_two_tracks_is_one_webcam():
    # measured 2026-11-28: the tracker lost the webcam face once, so 59 % + 41 % in two tracks
    cam = tracks_with([[F(0.06, 0.82, 0.06, 0.08, 0 if i < 6 else 1)] for i in range(10)])
    assert reframe.facecam_box(cam, {**reframe.DEFAULTS}) is not None


def test_split_with_cuts_on_one_side():
    # right: the same person all the time; left: a different person after every cut (many short tracks)
    rows = [[F(0.2, 0.25, 0.1, 0.18, 10 + i // 3), F(0.72, 0.25, 0.09, 0.17, 1)] for i in range(12)]
    pair = reframe.two_speakers(tracks_with(rows, dominant=1), reframe.DEFAULTS)
    assert pair and pair[0][0] < 0.5 < pair[1][0]


def test_three_people_are_not_split():
    rows = [[F(0.1, 0.25, 0.1, 0.18, 0), F(0.45, 0.25, 0.1, 0.18, 1), F(0.8, 0.25, 0.1, 0.18, 2)]] * 10
    assert reframe.two_speakers(tracks_with(rows), reframe.DEFAULTS) is None
