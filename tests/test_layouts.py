"""Output formats and layouts (crop / blur / black / auto)."""

import numpy as np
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


def _two(n: int) -> list[list[Face]]:
    return [[Face(x=0.2, y=0.2, w=0.1, h=0.2, score=0.9, track_id=0),
             Face(x=0.7, y=0.2, w=0.09, h=0.19, score=0.9, track_id=1)]] * n


def _one_right(n: int) -> list[list[Face]]:
    return [[Face(x=0.7, y=0.2, w=0.09, h=0.19, score=0.9, track_id=1)]] * n


def test_chosen_split_needs_less_than_auto():
    # 2 s with both people, 4 s with only the right one: the left is seen in a third of the frames
    t = tracks_with(_two(10) + _one_right(20), dominant=1)
    assert reframe.two_speakers(t, reframe.DEFAULTS) is None                  # auto: too rare
    assert reframe.two_speakers(t, reframe.DEFAULTS, chosen=True) is not None
    assert reframe.plan(t, 1920, 1080, 1080, 1920, layout="auto", layout_cfg=CFG).layout != "split"


def test_chosen_split_uses_the_two_people_seen_most():
    third = Face(x=0.45, y=0.1, w=0.05, h=0.1, score=0.9, track_id=2)
    t = tracks_with([f + [third] for f in _two(6)] + _two(14))
    (lx, _), (rx, _) = reframe.two_speakers(t, reframe.DEFAULTS, chosen=True)
    assert abs(lx - 0.25) < 0.01 and abs(rx - 0.745) < 0.01


def test_split_per_shot_switches_to_alt_layout():
    # 4 s both, 4 s only the right person (a cut), 4 s both again
    t = tracks_with(_two(20) + _one_right(20) + _two(20), dominant=1)
    fp = reframe.plan(t, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG, clip_start=0.0, clip_end=12.0)
    assert fp.layout == "split" and fp.alt is not None and fp.alt.layout == "face_center"
    assert fp.split_ranges == [(0.0, 3.9), (7.9, 12.0)]
    vf = render.picture_filter(fp, 1920, 1080, {})
    assert vf.startswith("split=2[mix_s][mix_a];[mix_s]split=2[pin0][pin1];")
    assert "overlay=0:0:enable='between(t,0.000,3.900)+between(t,7.900,12.000)'" in vf
    # the person never stands next to the other one for long: no split, the editor gets a reason
    blink = tracks_with((_two(2) + _one_right(8)) * 6, dominant=1)
    fp2 = reframe.plan(blink, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG, clip_start=0.0, clip_end=12.0)
    assert not fp2.panels and fp2.note and "gleichzeitig" in fp2.note
    # both visible almost all the time: stacked the whole clip, no alt
    full = reframe.plan(TWO, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG)
    assert full.panels and full.alt is None and not full.split_ranges and full.note is None


def test_split_note_when_only_one_person():
    fp = reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG)
    assert fp.note == "Es ist meistens nur eine Person zu sehen."
    assert reframe.plan(ONE, 1920, 1080, 1080, 1920, layout="auto", layout_cfg=CFG).note is None


def test_split_per_shot_caption_heights():
    t = tracks_with(_two(20) + _one_right(20), dominant=1)
    fp = reframe.plan(t, 1920, 1080, 1080, 1920, layout="split", layout_cfg=CFG, clip_start=0.0, clip_end=8.0)
    from clipforge.models import PlannedClip, Word
    style = captions.load_style("default")
    words = [Word(w=f"w{i}", start=i * 0.5, end=i * 0.5 + 0.4, p=0.9) for i in range(16)]
    clip = PlannedClip.model_construct(clip_id="c01", start=0.0, end=8.0)
    cs = captions.split_centres(words, style, fp, 0.5, None, (0.14, 0.8), {}, None, None, clip, 8.0,
                                None, None, None, 2.5)
    lines = [(ln[0].start, ln[-1].end) for ln in captions.group_lines(
        words, *[captions.scaled_style(style, 1080, 1920, 0.5)[k] for k in ("words_per_line", "max_line_chars",
                                                                              "break_gap_s")])]
    for (a, b), c in zip(lines, cs):
        assert c == (0.5 if (a + b) / 2 <= fp.split_ranges[0][1] else fp.alt.caption_center_y)


def test_split_per_shot_renders_with_ffmpeg(tmp_path):
    import json
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    t = tracks_with(_two(15) + _one_right(15), dominant=1)
    fp = reframe.plan(t, 960, 540, 270, 480, layout="split", layout_cfg=CFG, clip_start=0.0, clip_end=6.0)
    assert fp.alt is not None
    out = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=s=960x540:r=10:d=6", "-vf", render.picture_filter(fp, 960, 540, {}),
                    "-c:v", "libx264", "-preset", "ultrafast", str(out)], check=True)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json",
                                      str(out)], capture_output=True, check=True).stdout)["streams"][0]
    assert (info["width"], info["height"], int(info["nb_read_frames"])) == (270, 480, 60)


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


def _talk_tracks(pattern):
    """Two people (left x=0.2, right x=0.8); pattern: per sample which one talks ('L', 'R' or '-')."""
    from clipforge.models import Face, FaceSample, Tracks
    samples = []
    for k, who in enumerate(pattern):
        faces = [Face(x=0.15, y=0.3, w=0.1, h=0.2, score=0.9, track_id=0, mouth=8.0 if who == "L" else 0.0),
                 Face(x=0.75, y=0.3, w=0.1, h=0.2, score=0.9, track_id=1, mouth=8.0 if who == "R" else 0.0)]
        samples.append(FaceSample(t=10 + k / 5, faces=faces))
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=samples)


def test_speaker_follow_switches_to_the_talking_person():
    cfg = {**reframe.DEFAULTS, "speaker_follow": True}
    pts = reframe.speaker_points(_talk_tracks("L" * 15 + "R" * 15), 10, cfg)
    assert pts is not None
    assert pts[0][1] == pytest.approx(0.2) and pts[-1][1] == pytest.approx(0.8)
    switch = next(t for t, x in pts if x > 0.5)
    assert 3.0 < switch < 4.2            # starts talking at 3 s, needs window + hold


def test_speaker_follow_ignores_short_noise_and_single_person():
    cfg = {**reframe.DEFAULTS, "speaker_follow": True}
    assert reframe.speaker_points(_talk_tracks("L" * 10 + "R" + "L" * 10), 10, cfg) is None
    assert reframe.speaker_points(_talk_tracks("L" * 20), 10, cfg) is None
    assert reframe.speaker_points(_talk_tracks("L" * 15 + "R" * 15), 10, {**cfg, "speaker_follow": False}) is None


# --- no face cut in half (2026-12-03) ----------------------------------------

LAY = {**reframe.DEFAULTS, **load_settings(None, None, use_local=False).pipeline["layout"]}


def _two_close(n: int = 20, gap: float = 0.03) -> Tracks:
    """Speaker at 0.50-0.55, a neighbour right next to them on the left, steady."""
    rows = [FaceSample(t=k / 5, faces=[Face(x=0.50, y=0.3, w=0.05, h=0.09, score=0.9, track_id=0),
                                       Face(x=0.50 - gap - 0.05, y=0.3, w=0.05, h=0.09, score=0.9, track_id=1)])
            for k in range(n)]
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=rows)


def test_no_cut_x_shows_a_neighbour_fully_or_not_at_all():
    cfg = reframe.DEFAULTS
    main = Face(x=0.50, y=0.3, w=0.05, h=0.09, score=0.9)
    side = Face(x=0.40, y=0.3, w=0.06, h=0.09, score=0.9)
    half = 0.11                                   # crop 0.415-0.635 cuts the neighbour (0.40-0.46) in half
    x = reframe.no_cut_x(0.525, [main, side], half, cfg)
    a, b = x - half, x + half
    assert a <= main.x and main.x + main.w <= b                     # the speaker stays fully in
    assert b <= side.x + 1e-9 or a >= side.x + side.w - 1e-9 or (a <= side.x and side.x + side.w <= b)
    assert abs(x - 0.525) <= 0.03                                   # with the smallest move
    tiny = Face(x=0.40, y=0.3, w=0.01, h=0.02, score=0.9)           # a tiny face far back does not count
    assert reframe.no_cut_x(0.525, [main, tiny], half, cfg) == 0.525


def test_crop_moves_so_the_neighbour_is_not_cut():
    tr = _two_close(gap=0.11)                    # neighbour 0.34-0.39: the 0.32 wide crop round 0.525 cuts it
    nx0, nx1 = 0.34, 0.39

    def seen(fp, k):
        half = fp.crop_w / 1920 / 2
        return max(0.0, min(k.cx + half, nx1) - max(k.cx - half, nx0)) / (nx1 - nx0)
    off = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg={**LAY, "avoid_cut": False},
                       clip_start=0.0, clip_end=4.0)
    assert 0.1 < seen(off, off.keyframes[0]) < 0.999                       # without the rule: cut in half
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920, layout="crop", layout_cfg=LAY, clip_start=0.0, clip_end=4.0)
    assert all(seen(fp, k) <= 0.1 or seen(fp, k) >= 0.999 for k in fp.keyframes)
    half = fp.crop_w / 1920 / 2
    assert all(k.cx - half <= 0.50 and 0.55 <= k.cx + half for k in fp.keyframes)   # the speaker stays in


def test_webcam_grid_is_no_facecam():
    # measured 2026-12-03 (a quiz show over a video call): the host's small webcam at the edge all the time,
    # five players in their own small boxes, each on screen half of the time (else the boxes show drawings).
    # Every player stays under the "another face most of the time" limit, yet it is a group, not a gamer
    # over a game. A reaction stream (one webcam that changes its place, big faces in the clips) stays facecam.
    host = (0.72, 0.15, 0.07, 0.17)
    players = [(0.42, 0.53), (0.81, 0.50), (0.81, 0.80), (0.13, 0.75), (0.15, 0.48)]
    rows = []
    for i in range(21):                                # players in 10 of 21 frames: under 50 %
        faces = [F(*host, 0)]
        if i % 2:
            faces += [F(x, y, 0.04, 0.09, 1 + k) for k, (x, y) in enumerate(players)]
        rows.append(faces)
    assert reframe.facecam_box(tracks_with(rows), {**reframe.DEFAULTS}) is None
    assert reframe.facecam_box(tracks_with(rows), {**reframe.DEFAULTS, "facecam_grid_spots": 99}) is not None
    react = [[F(*host, 0)] + ([F(0.08, 0.75, 0.035, 0.07, 1)] if i % 3 == 0 else [])
             + ([F(0.45, 0.4, 0.14, 0.25, 2)] if i % 3 == 1 else []) for i in range(20)]
    assert reframe.facecam_box(tracks_with(react), {**reframe.DEFAULTS, "split_min_share": 0.5}) is not None


def _away(change: float) -> Tracks:
    """A face at the right for 2 s, then 2 s without any face, then the face again. change: how much the
    picture changes at the first empty sample (0.38 measured 2026-12-03 for a zoom into a webcam grid)."""
    rows = []
    for k in range(30):
        t = k / 5
        empty = 2.0 <= t < 4.0
        rows.append(FaceSample(t=t, faces=[] if empty else [Face(x=0.78, y=0.3, w=0.06, h=0.1, score=0.9, track_id=0)],
                               change=change if abs(t - 2.0) < 1e-6 else 0.02))
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=rows)


def test_crop_goes_to_the_middle_in_a_shot_without_people():
    def x_at(fp, t):
        return float(np.interp(t, [k.t for k in fp.keyframes], [k.cx for k in fp.keyframes]))
    shot = reframe.plan(_away(0.38), 1920, 1080, 1080, 1920, layout="crop", layout_cfg=LAY, clip_start=0.0, clip_end=6.0)
    assert abs(x_at(shot, 3.0) - 0.5) < 0.01                    # a new shot without people: show its middle
    assert x_at(shot, 1.0) > 0.7 and x_at(shot, 5.0) > 0.7      # with the face before and after: at the face
    look = reframe.plan(_away(0.03), 1920, 1080, 1080, 1920, layout="crop", layout_cfg=LAY, clip_start=0.0, clip_end=6.0)
    assert x_at(look, 3.0) > 0.7                                # the person only looked away: the crop stays
    off = reframe.plan(_away(0.38), 1920, 1080, 1080, 1920, layout="crop",
                       layout_cfg={**LAY, "empty_center": False}, clip_start=0.0, clip_end=6.0)
    assert x_at(off, 3.0) > 0.7
