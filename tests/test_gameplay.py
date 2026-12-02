"""M21 gameplay: detection, changed settings, moments without sentences, layout, motion signal."""

import shutil
import subprocess

import pytest

from clipforge import gameplay, options
from clipforge.config import load_settings
from clipforge.models import Candidate, Face, FaceSample, Segment, SourceInfo, Tracks, Transcript, Word
from clipforge.stages import reframe, select, signals


def pipeline() -> dict:
    return load_settings().pipeline


def transcript(words_per_min: float, minutes: float) -> Transcript:
    n = int(words_per_min * minutes)
    step = minutes * 60 / max(n, 1)
    words = [Word(w=f"w{i}", start=i * step, end=i * step + step / 2) for i in range(n)]
    return Transcript(language="en", model="t", engine="t", device="CPU",
                      segments=[Segment(id=0, start=0, end=minutes * 60, text=" ".join(w.w for w in words), words=words)]
                      if words else [])


def src(title: str) -> SourceInfo:
    return SourceInfo(path="x.mp4", original="x.mp4", title=title)


def test_detect_by_title_speech_and_choice():
    p = pipeline()
    talk = transcript(150, 10)
    c = gameplay.detect(src("Roblox but every jump is higher"), talk, 600, True, p)
    assert c.kind == "gameplay" and not c.silent and "roblox" in c.why
    # a game word in the title, but talk-show speed: a challenge show, not gameplay
    assert gameplay.detect(src("If You Steal a Car in GTA 6"), transcript(215, 10), 600, True, p).kind == "talk"
    # ambiguous words were removed, word boundaries count
    assert gameplay.detect(src("LOL this is funny"), talk, 600, True, p).kind == "talk"
    assert gameplay.detect(src("Trustworthy advice"), talk, 600, True, p).kind == "talk"
    # almost no speech with a picture: silent gameplay; without a picture (podcast audio): talk
    quiet = transcript(5, 10)
    assert gameplay.detect(src("my video"), quiet, 600, True, p).silent
    assert gameplay.detect(src("my video"), quiet, 600, False, p).kind == "talk"
    # the person's choice wins
    p["gameplay"]["content"] = "talk"
    assert gameplay.detect(src("Minecraft speedrun"), talk, 600, True, p).kind == "talk"
    p["gameplay"]["content"] = "gameplay"
    assert gameplay.detect(src("Cooking show"), talk, 600, True, p).kind == "gameplay"


def test_adjust_changes_a_copy_only_for_gameplay():
    p = pipeline()
    talk = gameplay.detect(src("Interview"), transcript(150, 10), 600, True, p)
    assert gameplay.adjust(p, talk) is p
    silent = gameplay.detect(src("x"), transcript(2, 10), 600, True, p)
    g = gameplay.adjust(p, silent)
    assert g is not p and "skip_llm" not in p["select"] and not p["layout"].get("gameplay")
    assert g["select"]["skip_llm"] and g["layout"]["gameplay"] and g["signals"]["motion"]
    assert g["signals"]["time_moments"] and g["signals"]["fill_peaks"] == p["gameplay"]["silent_moments"]
    assert g["signals"]["weights"]["motion"] == p["gameplay"]["weights"]["motion"]
    loud = gameplay.adjust(p, gameplay.detect(src("Fortnite win"), transcript(150, 10), 600, True, p))
    assert "skip_llm" not in loud["select"] and loud["signals"]["fill_peaks"] == p["gameplay"]["fill_peaks"]


def test_peak_without_sentences_becomes_a_moment():
    cfg = {"weight": 0.4, "neutral": 30, "fill_peaks": 1, "fill_llm_score": 60}
    segs = [Segment(id=0, start=0, end=5, text="hello.", words=[Word(w="hello", start=0, end=1)])]
    series = [0.1] * 300
    series[200:240] = [1.0] * 40              # game action, nobody talks
    out, added = select.apply_signals([], segs, series, cfg, 20, 60)
    assert added == 0 and out == []           # talk videos: no sentence, no clip
    out, added = select.apply_signals([], segs, series, {**cfg, "time_moments": True}, 20, 60)
    assert added == 1 and out[0].title == "Highlight 1"
    assert out[0].start <= 200 and out[0].end >= 230 and out[0].signal_score == 100


def test_gameplay_layout_facecam_or_blur():
    def tracks(faces):
        return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=faces[0][-1].track_id,
                      samples=[FaceSample(t=i * 0.2, faces=f) for i, f in enumerate(faces)])

    cam = Face(x=0.84, y=0.72, w=0.08, h=0.14, score=0.9, track_id=0)       # webcam bottom right
    hero = Face(x=0.45, y=0.3, w=0.12, h=0.25, score=0.9, track_id=1)       # a game character in the middle
    cfg = {"gameplay": True}
    assert reframe.choose_layout("auto", tracks([[cam, hero]] * 10), 1920, 1080, 1080, 1920, cfg) == "facecam"
    assert reframe.choose_layout("auto", tracks([[hero]] * 10), 1920, 1080, 1080, 1920, cfg) == "blur"
    assert reframe.choose_layout("auto", tracks([[hero]] * 10), 1920, 1080, 1080, 1920, {}) == "crop"
    assert reframe.choose_layout("crop", tracks([[hero]] * 10), 1920, 1080, 1080, 1920, cfg) == "crop"


def test_content_option():
    assert options.clean({"content": "gameplay"})["content"] == "gameplay"
    with pytest.raises(ValueError):
        options.check({"content": "movie"})
    s = options.apply(load_settings(), {"content": "talk"})
    assert s.pipeline["gameplay"]["content"] == "talk"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg")
def test_motion_series(tmp_path):
    # 2 s still grey, then 2 s of a moving test pattern
    still, moving = tmp_path / "still.mp4", tmp_path / "moving.mp4"
    base = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i"]
    subprocess.run(base + ["color=c=gray:s=160x90:d=2:r=10", str(still)], check=True)
    subprocess.run(base + ["testsrc2=s=160x90:d=2:r=10", str(moving)], check=True)
    both = tmp_path / "both.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(still), "-i", str(moving), "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", str(both)], check=True)
    m = signals.motion_series(both, 4.0)
    assert len(m) == 4 and m[0] < 1.0 and max(m[2:]) > m[0] + 1.0
