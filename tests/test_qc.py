"""M8: technical quality checks (stages/qc.py)."""

import shutil
import subprocess

import pytest

from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import (Face, FaceSample, FormatPlan, Keyframe, Panel, PlannedClip, ProbeInfo, QcTech,
                              Reframe, Segment, SourceRef, Tracks, Transcript, Word)
from clipforge.stages import captions, qc

LOG = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'clip_9x16.mp4':
  Duration: 00:00:04.00, start: 0.000000, bitrate: 47 kb/s
  Stream #0:0[0x1](und): Video: h264 (Constrained Baseline), yuv420p(progressive), 320x240, 25 fps
Stream mapping:
  Stream #0:0 -> #0:0 (h264 (native) -> wrapped_avframe (native))
[Parsed_blackdetect_0 @ 0000016be5d32540] black_start:0 black_end:1 black_duration:1
[Parsed_silencedetect_0 @ 0000016be5abeb40] silence_start: 1
[Parsed_silencedetect_0 @ 0000016be5abeb40] silence_end: 3.000021 | silence_duration: 2.000021
[Parsed_silencedetect_0 @ 0000016be5abeb40] silence_start: 3.6
[Parsed_ebur128_1 @ 0000016be5abec40] Summary:

  Integrated loudness:
    I:         -14.9 LUFS
    Threshold: -25.1 LUFS

  Loudness range:
    LRA:         0.0 LU
    Threshold: -38.9 LUFS
    LRA low:   -18.9 LUFS
    LRA high:  -18.9 LUFS

  True peak:
    Peak:      -10.1 dBFS
[out#0/null @ 000001a25d07c9c0] video:41KiB audio:375KiB subtitle:0KiB
"""


def test_parse_media_log():
    m = qc.parse_media_log(LOG)
    assert m["duration"] == 4.0
    assert m["lufs"] == -14.9 and m["true_peak"] == -10.1
    assert m["blacks"] == [(0.0, 1.0)]
    assert m["silences"] == [(1.0, 3.0), (3.6, 4.0)]      # the open silence ends at the duration
    assert qc.parse_media_log(LOG, duration=3.8)["silences"][-1] == (3.6, 3.8)


def test_parse_media_log_silent_clip():
    text = LOG.replace("-14.9 LUFS", "-70.0 LUFS").replace("-10.1 dBFS", " -inf dBFS")
    m = qc.parse_media_log(text)
    assert m["lufs"] is None and m["true_peak"] is None
    assert qc.parse_media_log("nothing here", duration=2.0) == {
        "duration": 2.0, "lufs": None, "true_peak": None, "silences": [], "blacks": []}


def test_check_length():
    assert qc.check_length(10, 40, 20, 60).passed
    c = qc.check_length(10, 25, 20, 60)
    assert not c.passed and c.value == 15


def W(w, a, b):
    return Word(w=w, start=a, end=b)


def test_check_word_cuts():
    words = [W("eins", 9.5, 10.3), W("zwei", 10.4, 10.9), W("drei", 19.6, 20.4)]
    s, e = qc.check_word_cuts(words, 10.0, 20.0, 0.08)
    assert not s.passed and s.fix == "extend_start" and s.fix_s == 9.5
    assert not e.passed and e.fix == "extend_end" and e.fix_s == 20.4
    # a word that only touches the boundary within the tolerance is fine
    s, e = qc.check_word_cuts([W("a", 9.95, 10.5), W("b", 19.5, 20.05)], 10.0, 20.0, 0.08)
    assert s.passed and e.passed
    # also works with a whole transcript
    tr = Transcript(model="m", engine="e", device="CPU",
                    segments=[Segment(id=0, start=9.5, end=10.9, text="eins zwei", words=words[:2])])
    assert not qc.check_word_cuts(tr, 10.0, 10.9, 0.08)[0].passed


def test_check_silence():
    assert qc.check_silence([(5.0, 6.0)], 30.0, 2.5, 1.0, 100.0).passed
    inner = qc.check_silence([(5.0, 8.0)], 30.0, 2.5, 1.0, 100.0)
    assert not inner.passed and inner.fix is None and inner.value == 3.0
    lead = qc.check_silence([(0.0, 2.0), (28.5, 30.0)], 30.0, 2.5, 1.0, 100.0)
    assert not lead.passed and lead.fix == "trim_start" and lead.fix_s == pytest.approx(101.85)   # longest edge
    tail = qc.check_silence([(26.0, 30.0)], 30.0, 2.5, 1.0, 100.0)
    assert tail.fix == "trim_end" and tail.fix_s == pytest.approx(126.15)
    assert qc.check_silence([(0.0, 0.8)], 30.0, 2.5, 1.0, 100.0).passed      # short edge silence is ok
    dead = qc.check_silence([(0.0, 30.0)], 30.0, 2.5, 1.0, 100.0)
    assert not dead.passed and dead.detail == "silent clip"


def test_check_true_peak():
    assert qc.check_true_peak(-1.9, -1.0).passed
    assert not qc.check_true_peak(-0.2, -1.0).passed
    assert qc.check_true_peak(None, -1.0).passed


def test_check_loudness():
    assert qc.check_loudness(-14.6, -14.0, 2.0).passed
    assert not qc.check_loudness(-19.0, -14.0, 2.0).passed
    assert not qc.check_loudness(None, -14.0, 2.0).passed


def test_check_black():
    assert qc.check_black([(0.0, 0.2), (5.0, 5.2)], 0.5).passed
    c = qc.check_black([(0.0, 1.0)], 0.5)
    assert not c.passed and c.value == 1.0


def crop_plan(layout="face_center", panels=None) -> FormatPlan:
    return FormatPlan(layout=layout, out_w=1080, out_h=1920, crop_w=608, crop_h=1080,
                      keyframes=[Keyframe(t=0.0, cx=0.5, cy=0.5)], panels=panels or [])


def face_tracks(xs: list[float], dominant=0) -> Tracks:
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=dominant,
                  samples=[FaceSample(t=100 + i * 0.2, faces=[Face(x=x, y=0.3, w=0.1, h=0.2, score=0.9, track_id=0)])
                           for i, x in enumerate(xs)])


def test_check_face_in_frame():
    fp = crop_plan()     # source 1920x1080: shown x 656..1264 px
    assert qc.check_face_in_frame(face_tracks([0.45] * 10), fp, 1920, 1080, 100.0, 0.6).value == 1.0
    c = qc.check_face_in_frame(face_tracks([0.45] * 4 + [0.05] * 6), fp, 1920, 1080, 100.0, 0.6)
    assert not c.passed and c.value == 0.4
    none = qc.check_face_in_frame(face_tracks([]), fp, 1920, 1080, 100.0, 0.6)
    assert none.passed and none.detail == "no faces"
    assert qc.check_face_in_frame(None, fp, 1920, 1080, 100.0, 0.6).passed
    blur = qc.check_face_in_frame(face_tracks([0.05] * 10), crop_plan("blur"), 1920, 1080, 100.0, 0.6)
    assert blur.passed and blur.detail == "not a crop layout"
    split = crop_plan(panels=[Panel(x=0, y=0, w=10, h=10, out_h=960)])
    assert qc.check_face_in_frame(face_tracks([0.05] * 10), split, 1920, 1080, 100.0, 0.6).passed
    # moving crop: follows the face to the left, so the face stays inside
    moving = crop_plan()
    moving.keyframes = [Keyframe(t=0.0, cx=0.5, cy=0.5), Keyframe(t=1.0, cx=0.12, cy=0.5)]
    walk = [0.45 - 0.4 * min(i / 5, 1) for i in range(10)]
    assert qc.check_face_in_frame(face_tracks(walk), moving, 1920, 1080, 100.0, 0.6).value >= 0.8


def caption_words():
    return [Word(w=w, start=i * 0.4, end=i * 0.4 + 0.35) for i, w in enumerate(
        "das ist ein kleiner Test mit vielen Wörtern für die Untertitel heute".split())]


def test_caption_safe_zone_with_real_ass():
    style = captions.load_style("default")
    ws = caption_words()
    ok = captions.build_ass(ws, style, 1080, 1920, 6.0, hook="Ein Titel")
    assert qc.check_caption_safe_zone(ok, 1920, 0.14, 0.80).passed
    low = captions.build_ass(ws, style, 1080, 1920, 6.0, centres=[0.95] + [0.68] * 20)
    c = qc.check_caption_safe_zone(low, 1920, 0.14, 0.80)
    assert not c.passed and 0 < c.value < 1
    high = captions.build_ass(ws, style, 1080, 1920, 6.0, center_y=0.05)     # style default outside
    assert qc.check_caption_safe_zone(high, 1920, 0.14, 0.80).value == 1.0
    empty = captions.build_ass([], style, 1080, 1920, 6.0, hook="Nur der Titel")
    assert qc.check_caption_safe_zone(empty, 1920, 0.14, 0.80).detail == "no captions"


def make_clip(path, ffmpeg):
    """4 s: 1 s black then red picture; a tone with a 2 s silent gap (1-3 s)."""
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=black:s=108x192:r=25:d=1",
                    "-f", "lavfi", "-i", "color=c=red:s=108x192:r=25:d=3",
                    "-f", "lavfi", "-i", "aevalsrc='if(between(t,1,3),0,0.3*sin(2*PI*440*t))':s=48000:d=4",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]",
                    "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(path)], check=True)


def test_analyze_media_real_ffmpeg(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg missing")
    make_clip(tmp_path / "c.mp4", ffmpeg)
    m = qc.analyze_media(tmp_path / "c.mp4")
    assert m["duration"] == pytest.approx(4.0, abs=0.1)
    assert len(m["blacks"]) == 1 and m["blacks"][0][0] == pytest.approx(0.0, abs=0.05)
    assert m["blacks"][0][1] == pytest.approx(1.0, abs=0.1)
    assert any(a == pytest.approx(1.0, abs=0.1) and b == pytest.approx(3.0, abs=0.1) for a, b in m["silences"])
    assert m["lufs"] is not None and -30 < m["lufs"] < -5


def test_run_writes_qc_tech(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg missing")
    job = Job.create(tmp_path, SourceRef(kind="file", value="x.mp4"), "fast")
    clip = PlannedClip(clip_id="c1-medium", candidate_id="c1", start=100.0, end=104.0, title="T", reason="R",
                       score=80)
    words = [W("hallo", 99.8, 100.4), W("welt", 100.5, 100.9)]
    job.save_model("transcript.json", Transcript(model="m", engine="e", device="CPU", segments=[
        Segment(id=0, start=99.8, end=100.9, text="hallo welt", words=words)]))
    job.save_model("probe.json", ProbeInfo(duration_s=200, width=1920, height=1080, fps=25, has_audio=True))
    fp = crop_plan()
    fp.out_w, fp.out_h = 108, 192
    job.save_model("clips/c1-medium/reframe.json", Reframe(formats={"9x16": fp}))
    style = captions.load_style("default")
    (job.path("clips/c1-medium") / "captions_9x16.ass").write_text(
        captions.build_ass(captions.clip_words(job.load_model("transcript.json", Transcript), 100, 104),
                           style, 108, 192, 4.0), encoding="utf-8")
    make_clip(job.path("clips/c1-medium/clip_9x16.mp4"), ffmpeg)
    info = qc.run(job, clip, load_settings("fast").pipeline, "9x16")
    assert info["outputs"] == ["clips/c1-medium/qc_tech.json"]
    res = job.load_model("clips/c1-medium/qc_tech.json", QcTech)
    by = {c.name: c for c in res.checks}
    assert set(by) == {"length", "start_mid_word", "end_mid_word", "silence", "loudness", "true_peak", "black_frames",
                       "face_in_frame", "captions_safe_zone"}
    assert not by["length"].passed                      # 4 s < min_s
    assert not by["start_mid_word"].passed and by["start_mid_word"].fix_s == 99.8
    assert not by["black_frames"].passed
    assert by["face_in_frame"].detail == "no faces" and by["captions_safe_zone"].passed
