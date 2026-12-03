"""M9 mode b: metadata + audio first, video only in sections. No network: yt-dlp calls are mocked and the
"downloaded" sections are cut with FFmpeg from a generated (or the bench) video, starting earlier than asked
so that the measured offset is not the requested start."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipforge import pipeline, sources, tools
from clipforge.config import ROOT, load_settings
from clipforge.jobs import Job
from clipforge.models import MODE_B_FIELDS, PlannedClip, ProbeInfo, Results, Section, Sections, SourceInfo, SourceRef
from clipforge.stages import fetch_sections, ingest, render

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


# --- pure logic --------------------------------------------------------------------------------------

def test_plan_ranges_pads_clamps_and_merges():
    spans = [(100, 130), (150, 170), (500, 530), (5, 25), (590, 600)]
    got = fetch_sections.plan_ranges(spans, pad=60, duration=610, merge_gap=30)
    # 5-25 -> 0-85 and 100-130 -> 40-190 overlap; 150-170 inside; 500-530 -> 440-590, 590-600 -> 530-610 merge
    assert got == [(0.0, 230.0), (440.0, 610.0)]
    assert fetch_sections.plan_ranges([(100, 130), (300, 330)], 60, 1000, merge_gap=0) == [(40.0, 190.0), (240.0, 390.0)]
    assert fetch_sections.plan_ranges([(100, 130), (300, 330)], 60, 1000, merge_gap=60) == [(40.0, 390.0)]


def test_missing_spans_and_covering():
    secs = [Section(file="sec_01.mp4", offset_s=39.2, duration_s=151.0, requested=(40, 190))]
    assert sources.covering(secs, 100, 130).file == "sec_01.mp4"
    assert sources.covering(secs, 30, 60) is None
    assert fetch_sections.missing_spans(secs, [(100, 130), (185, 200), (39.5, 60)], margin=0.5) == [(185, 200), (39.5, 60)]
    # the margin never asks for more than the video has
    end = [Section(file="sec_02.mp4", offset_s=500, duration_s=100.0, requested=(500, 600))]
    assert fetch_sections.missing_spans(end, [(570, 600)], margin=0.5, duration=600) == []


def test_mode_decision():
    d = ingest.decide_mode
    assert d("auto", "youtube", 3600, 45) == ("b", None)
    assert d("auto", "youtube", 600, 45) == ("a", None)
    assert d("a", "youtube", 3600, 45) == ("a", None)
    assert d("b", "youtube", 60, 45) == ("b", None)
    mode, warn = d("b", None, None, 45)            # local file
    assert mode == "a" and "local file" in warn
    assert d("auto", None, None, 45) == ("a", None)
    mode, warn = d("b", "tiktok", 60, 45)          # short-video platform
    assert mode == "a" and warn
    mode, warn = d("b", "kick", None, 45)          # no known length
    assert mode == "a" and warn
    assert d("auto", "twitch", None, 45) == ("a", None)


def test_platform_of_uses_the_host():
    p = ingest.platform_of
    assert p("https://www.youtube.com/watch?v=x") == "youtube" and p("https://youtu.be/x") == "youtube"
    assert p("https://www.kickstarter.com/projects/x") == "other"
    assert p("https://kick.com/vod/1") == "kick" and p("https://twitter.com/a/status/1") == "x"
    assert p("https://vm.tiktok.com/abc") == "tiktok" and p("https://www.instagram.com/reel/x") == "instagram"
    assert p("https://www.twitch.tv/videos/1") == "twitch"


def test_video_format_rules():
    assert ingest.video_format("youtube") == "bv*+ba/b"
    assert "format_id!=download" in ingest.video_format("tiktok")
    assert ingest.video_opts("youtube", 1080, None)["format_sort"] == ["res:1080"]


def test_old_source_json_is_mode_a_and_mode_a_files_stay_unchanged():
    old = '{"schema_version": 1, "path": "C:/v.mp4", "original": "v.mp4", "video_id": null, "title": "v", ' \
          '"converted_to_cfr": false}'
    info = SourceInfo.model_validate_json(old)
    assert info.mode == "a" and info.url is None
    dumped = json.loads(info.model_dump_json(exclude=MODE_B_FIELDS))
    assert set(dumped) == set(json.loads(old))     # same keys as before M9 -> same cache keys


def test_source_for_mode_a_and_b(tmp_path):
    job = Job.create(tmp_path, SourceRef(kind="url", value="https://youtube.com/watch?v=x"), "fast")
    job.save_model("source.json", SourceInfo(path=str(tmp_path / "v.mp4"), original="v.mp4"))
    assert sources.source_for(job, 10, 20) == (tmp_path / "v.mp4", 0.0)
    assert sources.locate(job, 5) == (tmp_path / "v.mp4", 0.0)
    job.save_model("source.json", SourceInfo(path=str(tmp_path / "a.m4a"), original="u", mode="b", url="u"))
    job.path("source").mkdir()
    for f in ("sec_01.mp4", "sec_02.mp4"):
        job.path(f"source/{f}").write_bytes(b"x")
    job.save_model("sections.json", Sections(url="u", items=[
        Section(file="sec_01.mp4", offset_s=98.6, duration_s=60, requested=(99, 159)),
        Section(file="sec_02.mp4", offset_s=120, duration_s=80, requested=(120, 200))]))
    path, off = sources.source_for(job, 125, 150)
    assert path.name == "sec_01.mp4" and off == 98.6      # the oldest covering section wins (stable cache)
    assert sources.source_for(job, 170, 190)[0].name == "sec_02.mp4"
    with pytest.raises(sources.SectionMissing):
        sources.source_for(job, 10, 30)
    assert sources.locate(job, 10) is None


def test_build_args_seek_in_file_time():
    clip = PlannedClip(clip_id="c1", candidate_id="c1", start=812.34, end=851.02, title="t", reason="r", score=80)
    cfg = {"loudnorm": "I=-14", "audio_rate": 48000, "audio_bitrate": "160k", "libx264_preset": "veryfast",
           "libx264_crf": 20}
    a = render.build_args(Path("v.mp4"), clip, "scale=1080:1920", "c.ass", "o.mp4", "libx264", {}, cfg, None)
    b = render.build_args(Path("s.mp4"), clip, "scale=1080:1920", "c.ass", "o.mp4", "libx264", {}, cfg, None,
                          offset=751.87)
    assert a[a.index("-ss") + 1] == "812.340" and b[b.index("-ss") + 1] == "60.470"
    assert a[a.index("-t") + 1] == b[b.index("-t") + 1] == "38.680"   # same length, ASS stays clip-relative


# --- with FFmpeg: generated source and a section that starts earlier than asked --------------------------

@pytest.fixture(scope="module")
def gen(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    d = tmp_path_factory.mktemp("modeb")
    full = d / "full.mp4"
    # moving picture with a frame counter + pink noise (unique sound, good for the audio match)
    ff("-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=60", "-f", "lavfi",
       "-i", "anoisesrc=d=60:c=pink:r=48000:seed=7:a=0.3", "-c:v", "libx264", "-preset", "ultrafast", "-g", "50",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", full)
    wav = d / "audio.wav"
    ff("-i", full, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav)
    return d, full, wav


def cut(full: Path, real_start: float, length: float, out: Path) -> Path:
    """A fake downloaded section that really starts at real_start (re-encoded, so exactly there)."""
    ff("-ss", f"{real_start:.3f}", "-i", full, "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "ultrafast",
       "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", out)
    return out


def test_measure_offset_finds_the_real_start(gen):
    d, full, wav = gen
    sec = cut(full, 20.0, 25, d / "sec_a.mp4")
    cfg = {"match_before_s": 5, "match_after_s": 0.5, "match_seconds": 8, "min_match": 0.5, "min_peak_margin": 0.15}
    off, method, match, _ = fetch_sections.measure_offset(sec, 20.7, wav, cfg)    # asked for 20.7, got 20.0
    assert method == "xcorr" and match > 0.9 and abs(off - 20.0) < 0.03, (off, match)
    off2, method2, _, _ = fetch_sections.measure_offset(sec, 20.7, None, cfg)     # no sound to compare
    assert method2 == "ffprobe" and abs(off2 - 20.7) < 0.05


def test_frames_from_section_match_the_full_file(gen):
    d, full, _ = gen
    sec = cut(full, 30.0, 12, d / "sec_b.mp4")
    a = [(round(t, 2), f.astype(float)) for t, f in tools.read_frames(full, 33.0, 2.0, 5, 160, 90)]
    b = [(round(t, 2), f.astype(float)) for t, f in tools.read_frames(sec, 33.0, 2.0, 5, 160, 90, offset=30.0)]
    assert [t for t, _ in a] == [t for t, _ in b] and len(a) == 10       # times stay in source time
    assert max(np.abs(x - y).mean() for (_, x), (_, y) in zip(a, b)) < 3
    wrong = [f.astype(float) for _, f in tools.read_frames(sec, 33.0, 2.0, 5, 160, 90, offset=29.0)]
    assert np.abs(wrong[0] - a[0][1]).mean() > 3 * max(np.abs(x - y).mean() for (_, x), (_, y) in zip(a, b)) + 1


def test_render_args_from_section_match_full_render(gen, tmp_path):
    d, full, _ = gen
    sec = cut(full, 40.0, 15, d / "sec_c.mp4")
    clip = PlannedClip(clip_id="c1", candidate_id="c1", start=43.2, end=46.2, title="t", reason="r", score=80)
    cfg = {"loudnorm": "I=-14", "audio_rate": 48000, "audio_bitrate": "160k", "libx264_preset": "ultrafast",
           "libx264_crf": 12}
    for name, src, off in (("a.mp4", full, 0.0), ("b.mp4", sec, 40.0)):
        tools.ffmpeg(render.build_args(src, clip, "scale=160:90", "none.ass", name, "libx264", {}, cfg, None,
                                       add_captions=False, offset=off), cwd=tmp_path)
    fa = [f.astype(float) for _, f in tools.read_frames(tmp_path / "a.mp4", 0, 3, 2, 160, 90)]
    fb = [f.astype(float) for _, f in tools.read_frames(tmp_path / "b.mp4", 0, 3, 2, 160, 90)]
    assert len(fa) == len(fb) >= 5
    assert max(np.abs(x - y).mean() for x, y in zip(fa, fb)) < 3


def test_fetch_downloads_once_and_loads_more(gen, tmp_path, monkeypatch):
    d, full, wav = gen
    settings = load_settings("fast", tmp_path)
    settings.pipeline["mode_b"].update({"pad_s": 5, "merge_gap_s": 2, "match_before_s": 5, "match_seconds": 6})
    job = Job.create(settings.jobs_dir, SourceRef(kind="url", value="https://youtube.com/watch?v=x"), "fast")
    job.save_model("source.json", SourceInfo(path=str(wav), original="u", mode="b", url="u", duration_s=60,
                                             width=320, height=180, fps=25, has_video=True))
    job.save_model("probe.json", ProbeInfo(duration_s=60, width=320, height=180, fps=25, has_audio=True))
    shutil.copy(wav, job.path("audio.wav"))
    calls = []

    def fake_download(url, start, end, out, max_height, format_id=None, cookies=None):
        calls.append((start, end))
        return cut(full, max(0.0, start - 1.3), end - start + 1.3, out)   # keyframe 1.3 s before the ask

    monkeypatch.setattr(fetch_sections, "download_section", fake_download)
    clip = lambda cid, s, e: PlannedClip(clip_id=cid, candidate_id=cid, start=s, end=e, title="t", reason="r", score=80)
    clips = [clip("c1", 10, 20), clip("c2", 24, 30), clip("c3", 45, 52)]
    fetch_sections.run(job, settings, clips, log=lambda *_: None)
    secs = sources.load_sections(job).items
    assert calls == [(5.0, 35.0), (40.0, 57.0)]                        # padded, the first two merged
    assert [round(s.offset_s, 2) for s in secs] == [3.7, 38.7] and all(s.method == "xcorr" for s in secs)
    fetch_sections.run(job, settings, clips, log=lambda *_: None)
    assert len(calls) == 2                                              # nothing downloaded twice
    assert fetch_sections.ensure(job, settings, clip("c2", 25, 33), log=lambda *_: None) == []
    assert len(calls) == 2                                              # still inside the first section
    fetch_sections.ensure(job, settings, clip("c3", 45, 59.5), log=lambda *_: None)   # moved past the end
    assert len(calls) == 3 and sources.source_for(job, 45, 59.5)[0].name == "sec_03.mp4"


def test_xcorr_is_checked(gen):
    d, full, wav = gen
    cfg = {"match_before_s": 5, "match_after_s": 0.5, "match_seconds": 8, "min_match": 0.5, "min_peak_margin": 0.15}
    late = cut(full, 23.0, 15, d / "sec_late.mp4")     # starts 2 s AFTER the ask: outside the search window
    assert fetch_sections.measure_offset(late, 21.0, wav, cfg)[1] == "ffprobe"
    # a sound that repeats every second has many equal peaks: not trusted
    loop = d / "loop.mp4"
    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=25:duration=40", "-f", "lavfi",
       "-i", "aevalsrc=sin(2*PI*440*t)*lt(mod(t\\,1)\\,0.3):s=48000:d=40", "-c:v", "libx264",
       "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", loop)
    loop_wav = d / "loop.wav"
    ff("-i", loop, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", loop_wav)
    loop_sec = cut(loop, 20.0, 12, d / "sec_loop.mp4")
    assert fetch_sections.measure_offset(loop_sec, 20.0, loop_wav, cfg)[1] == "ffprobe"
    # silence never scores
    _, best, _ = fetch_sections.best_lag(np.zeros(16000 * 10, np.float32), np.zeros(16000 * 3, np.float32))
    assert best == 0.0
    ref = np.random.default_rng(1).standard_normal(16000 * 10).astype(np.float32)
    k, best, second = fetch_sections.best_lag(ref, ref[32000:32000 + 48000] * 0.5)
    assert k == 32000 and 0.99 < best <= 1.0 and second < 0.2


def _job_b(tmp_path, duration=60.0, w=320, h=180, fmt=None):
    job = Job.create(tmp_path, SourceRef(kind="url", value="https://youtube.com/watch?v=x"), "fast")
    job.save_model("source.json", SourceInfo(path="a.m4a", original="u", mode="b", url="u", duration_s=duration,
                                             width=w, height=h, fps=25, has_video=True, format_id=fmt))
    job.save_model("probe.json", ProbeInfo(duration_s=duration, width=w, height=h, fps=25, has_audio=True))
    job.path("source").mkdir()
    return job


def _sec(job, name, off, dur, req, w=320, h=180, fmt=None):
    job.path(f"source/{name}").write_bytes(b"x")
    return Section(file=name, offset_s=off, duration_s=dur, requested=req, width=w, height=h, format_id=fmt)


def test_video_edges_count_as_covered(tmp_path):
    job = _job_b(tmp_path, duration=100.0)
    first = _sec(job, "sec_01.mp4", 0.001, 69.9, (0.0, 70.0))          # xcorr says 1 ms late
    last = _sec(job, "sec_02.mp4", 59.96, 39.7, (60.0, 100.0))         # ends 0.34 s before the audio ends
    job.save_model("sections.json", Sections(url="u", items=[first, last]))
    assert sources.source_for(job, 0.0, 30.0)[0].name == "sec_01.mp4"
    assert sources.source_for(job, 70.0, 100.0)[0].name == "sec_02.mp4"
    mid = _sec(job, "sec_03.mp4", 20.0, 10.0, (20.0, 30.0))            # not at an edge: strict
    assert sources.covering([mid], 19.99, 25, duration=100.0) is None
    assert fetch_sections.missing_spans([first, last], [(0.0, 30.0), (80.0, 100.0)], 0.5, 100.0) == []


def test_same_range_is_not_downloaded_again(tmp_path, monkeypatch):
    settings = load_settings("fast", tmp_path)
    settings.pipeline["mode_b"].update({"pad_s": 5, "merge_gap_s": 0})
    job = _job_b(tmp_path)
    calls = []

    def fake_download(url, start, end, out, max_height, format_id=None, cookies=None):
        calls.append((start, end))
        out.write_bytes(b"x")
        return out

    info = {"format": {"duration": "12"},
            "streams": [{"codec_type": "video", "width": 320, "height": 180}, {"codec_type": "audio"}]}
    monkeypatch.setattr(fetch_sections, "download_section", fake_download)
    # the "download" always comes back 8 s too short at the end
    monkeypatch.setattr(fetch_sections, "measure_offset", lambda path, start, wav, cfg: (start, "xcorr", 1.0, info))
    span = [(20.0, 30.0)]
    fetch_sections.fetch(job, settings, span, log=lambda *_: None)
    _, w2 = fetch_sections.fetch(job, settings, span, log=lambda *_: None)
    assert calls == [(15.0, 35.0)]
    assert any("not downloading it again" in w for w in w2)


def test_sections_that_do_not_fit_are_ignored(tmp_path):
    job = _job_b(tmp_path, fmt="399+251")
    ok = _sec(job, "sec_01.mp4", 0, 60, (0, 60), fmt="399+251")
    small = _sec(job, "sec_02.mp4", 0, 60, (0, 60), w=160, h=90, fmt="399+251")
    other = _sec(job, "sec_03.mp4", 0, 60, (0, 60), fmt="137+140")
    gone = _sec(job, "sec_04.mp4", 0, 60, (0, 60), fmt="399+251")
    job.path("source/sec_04.mp4").unlink()
    job.save_model("sections.json", Sections(url="u", items=[gone, other, small, ok]))
    assert [s.file for s in sources.load_sections(job).items] == ["sec_01.mp4"]
    job.path("source/sec_01.mp4").unlink()
    with pytest.raises(sources.SectionMissing):
        sources.source_for(job, 10, 20)


def test_pick_download_ignores_part_files(tmp_path, gen):
    out = tmp_path / "sec_01.mp4"
    for name in ("sec_01.f399.mp4", "sec_01.mp4.part", "sec_01.f251.webm"):
        (tmp_path / name).write_bytes(b"x")
    assert fetch_sections.pick_download(out) is None
    (tmp_path / "sec_01.mkv").write_bytes(b"x")
    assert fetch_sections.pick_download(out) == tmp_path / "sec_01.mkv"
    _, full, _ = gen
    audio_only = tmp_path / "audio_only.mp4"
    ff("-i", full, "-vn", "-c:a", "copy", audio_only)
    with pytest.raises(fetch_sections.FetchError):
        fetch_sections.check_streams(audio_only)
    assert fetch_sections.check_streams(full)["streams"]


def _rounds(job, c, render_clip, checks_for):
    from clipforge.models import ClipScore, Critique, QcTech
    from clipforge.stages import quality

    return quality.run_rounds(job, load_settings("fast"), [c], render_clip,
                              lambda x: QcTech(clip_id=x.clip_id, fmt="9x16", start=x.start, end=x.end,
                                               checks=checks_for(x)),
                              lambda n, items: {x.clip_id: Critique(verdict="ok") for x, _ in items},
                              lambda x, cr, ch: ClipScore(total=50, weights_version="w1", parts={}),
                              log=lambda *_: None, duration=100.0)


def test_download_error_in_quality_round_keeps_the_clip(tmp_path):
    from clipforge.models import QcCheck, QcFixes
    from clipforge.stages import quality

    job = Job.create(tmp_path, SourceRef(kind="url", value="u"), "fast")
    c = PlannedClip(clip_id="c01", candidate_id="m1", start=10.0, end=40.0, title="T", reason="r", score=80)
    sil = QcCheck(name="silence", passed=False, fix="trim_start", fix_s=12.0)

    def render_clip(clip):
        raise fetch_sections.FetchError("network down")

    q = _rounds(job, c, render_clip, lambda x: [sil])["c01"]
    assert q.status == "needs_review" and (q.start, q.end) == (10.0, 40.0) and q.rounds[-1].status == "needs_review"
    assert not job.path(quality.FIXES).exists() or not job.load_model(quality.FIXES, QcFixes).fixes


def test_quality_fix_never_goes_past_the_video(tmp_path):
    from clipforge.models import QcCheck

    job = Job.create(tmp_path, SourceRef(kind="url", value="u"), "fast")
    c = PlannedClip(clip_id="c01", candidate_id="m1", start=70.0, end=99.5, title="T", reason="r", score=80)
    ext = QcCheck(name="end_mid_word", passed=False, fix="extend_end", fix_s=101.0)
    rendered = []
    _rounds(job, c, rendered.append, lambda x: [ext] if x.end < 100 else [])
    assert rendered and rendered[0].end == 100.0


def test_ingest_key_of_mode_a_urls_is_unchanged(tmp_path):
    job = Job.create(tmp_path, SourceRef(kind="url", value="u"), "fast")
    ref = SourceRef(kind="url", value="u")
    assert pipeline._ingest_mode_key(job, ref, "auto", {}) == {}
    assert pipeline._ingest_mode_key(job, ref, "a", {}) == {}
    assert pipeline._ingest_mode_key(job, ref, "b", {"max_height": 1080})["mode"] == "b"
    job.save_model("source.json", SourceInfo(path="a.m4a", original="u", mode="b", url="u"))
    assert pipeline._ingest_mode_key(job, ref, "a", {}) == {"mode": "a"}    # b job asked for a: download whole
    assert pipeline._ingest_mode_key(job, SourceRef(kind="file", value="f"), "b", {}) == {}


# --- whole pipeline in mode b (real Whisper, mocked LLM and yt-dlp), compared with mode a ------------------

BENCH = ROOT / "data" / "bench" / "k9LRyn0sMGQ.mp4"


@pytest.mark.slow
def test_pipeline_mode_b_matches_mode_a(tmp_path, monkeypatch):
    if not BENCH.exists() or not shutil.which("ffmpeg"):
        pytest.skip("bench video or ffmpeg missing")
    from test_e2e import mock_llm

    short = tmp_path / "short.mp4"
    ff("-ss", "60", "-t", "150", "-i", BENCH, "-c", "copy", short)
    url = "https://www.youtube.com/watch?v=k9LRyn0sMGQ"
    dl = tmp_path / "dl"
    dl.mkdir()
    calls = []

    def fake_meta(u, cookies=None, max_height=1080):
        return {"id": "k9LRyn0sMGQ", "title": "Bench", "heatmap": [], "extractor": "youtube", "duration": 150.0,
                "width": 1920, "height": 1080, "fps": 25.0, "format_id": "137+140", "has_video": True}

    def fake_audio(u, downloads_dir, cookies=None):
        out = dl / "youtube_k9LRyn0sMGQ.audio.m4a"
        if not out.exists():
            ff("-i", short, "-vn", "-c:a", "copy", out)
        return out

    def fake_section(u, start, end, out, max_height, format_id=None, cookies=None):
        calls.append((start, end))
        real = max(0.0, start - 0.84)       # like a keyframe before the ask, but really in the file
        ff("-ss", f"{real:.3f}", "-i", short, "-t", f"{end - real:.3f}", "-c:v", "libx264", "-preset", "ultrafast",
           "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", out)
        return out

    def fail_full(*a, **k):
        raise AssertionError("mode b must not download the whole video")

    monkeypatch.setattr(ingest, "fetch_metadata", fake_meta)
    monkeypatch.setattr(ingest, "download_audio", fake_audio)
    monkeypatch.setattr(ingest, "download", fail_full)
    monkeypatch.setattr(fetch_sections, "download_section", fake_section)

    settings = load_settings("fast", tmp_path / "b")
    settings.pipeline["mode_b"]["mode"] = "b"
    settings.pipeline["mode_b"]["pad_s"] = 10
    settings.pipeline["speakers"]["enabled"] = False
    job_b = pipeline.run(url, settings, llm_fn=mock_llm, log=lambda *_: None)
    res_b = Results.model_validate_json((job_b / "results.json").read_text(encoding="utf-8"))
    secs = Sections.model_validate_json((job_b / "sections.json").read_text(encoding="utf-8")).items
    assert secs and calls and all(s.method == "xcorr" for s in secs)
    assert all(abs(s.offset_s - max(0.0, s.requested[0] - 0.84)) < 0.03 for s in secs), secs
    assert json.loads((job_b / "manifest.json").read_text(encoding="utf-8"))["mode"] == "B"

    settings_a = load_settings("fast", tmp_path / "a")
    settings_a.pipeline["speakers"]["enabled"] = False   # M18 speaker crops follow faces closely: re-encoded
    # sections move the crop a few % (not a mode b bug, the speaker switches match); see test_speakers
    job_a = pipeline.run(str(short), settings_a, llm_fn=mock_llm, log=lambda *_: None)
    res_a = Results.model_validate_json((job_a / "results.json").read_text(encoding="utf-8"))
    assert [(c.start, c.end) for c in res_b.clips] == [(c.start, c.end) for c in res_a.clips]
    for ca, cb in zip(res_a.clips, res_b.clips):
        fa = [f.astype(float) for _, f in tools.read_frames(job_a / ca.video, 0.5, 8, 1, 180, 320)]
        fb = [f.astype(float) for _, f in tools.read_frames(job_b / cb.video, 0.5, 8, 1, 180, 320)]
        assert len(fa) == len(fb) and max(np.abs(x - y).mean() for x, y in zip(fa, fb)) < 6, ca.clip_id

    # thumbnails only where a section is, and the page still works without the others
    from clipforge.models import Candidates
    jb = Job(job_b)
    moments = jb.load_model("moments.json", Candidates).candidates
    thumbs = {p.stem for p in (job_b / "export" / "thumbs").glob("*.jpg")}
    assert thumbs == {c.id for c in moments if sources.locate(jb, (c.start + c.end) / 2)}
    page = (job_b / "export" / "overview.html").read_text(encoding="utf-8")
    assert page.count("nothumb\"") == len(moments) - len(thumbs)

    # second run: everything from the cache, nothing downloaded again
    n = len(calls)
    logs: list[str] = []
    pipeline.run(url, settings, llm_fn=mock_llm, log=logs.append)
    assert len(calls) == n
    assert not any("[run]" in ln and "export" not in ln for ln in logs), logs


@needs_ffmpeg
def test_read_frames_raises_when_ffmpeg_fails(tmp_path, gen):
    # a failed FFmpeg (missing file, or Windows could not start it) must not look like "a video without frames":
    # the face, subtitle and motion stages would cache an empty result for good
    with pytest.raises(tools.ToolError):
        list(tools.read_frames(tmp_path / "missing.mp4", 0.0, 2.0, 5, 160, 90))
    _, full, _ = gen
    it = tools.read_frames(full, 0.0, 30.0, 5, 160, 90)
    next(it)
    it.close()                                         # stopping early is no error
