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


def mock_critic(prompt: str) -> str:
    """M8 critic: every clip is fine."""
    return json.dumps({"clips": [{"id": i, "verdict": "ok", "issues": [], "hook": 7, "emotion": 6, "standalone": 7,
                                  "payoff": 6, "trend": 5} for i in range(1, 21)]})


def mock_llm(prompt: str) -> str:
    if '"chapters"' in prompt:   # best-of collection: all clips, reversed
        n = prompt.count("\n[")
        return json.dumps({"title": "Best of test", "chapters": [{"id": i, "title": f"Chapter {i}"}
                                                                  for i in range(n, 0, -1)]})
    if '{"clips"' in prompt:
        return mock_critic(prompt)
    if '"headline"' in prompt:   # packaging: headline + highlights
        n = prompt.count(") title:")
        return json.dumps({"items": [{"id": i, "headline": ["Big line", "second"], "highlights": ["the"]}
                                     for i in range(1, n + 1)]})
    if '{"posts"' in prompt:   # posting kit: one post per clip and platform
        names = [ln[2:].split(":")[0] for ln in prompt.splitlines() if ln.startswith("- ") and "title max" in ln]
        n = prompt.count("clip title:")
        return json.dumps({"posts": [{"id": i, "platform": p, "title": f"Post {i}", "description": "Watch this.",
                                      "tags": ["test", "clip", "#funny"]} for i in range(1, n + 1) for p in names]})
    if '"titles"' in prompt:   # titles stage (moments added by signals)
        n = prompt.count("\n[")
        return json.dumps({"titles": [{"id": i, "title": f"Added {i}", "reason": "Test"} for i in range(1, n + 2)]})
    # pick two ranges by block ids that exist in any transcript of 2.5 min (select_v4 answer: peak + rubric)
    rubric = {"hook": 6, "payoff": 7, "standalone": 6, "emotion": 5}
    return json.dumps({"candidates": [
        {"start_seg": 0, "peak_seg": 2, "end_seg": 4, "title": "First moment", "reason": "Test", **rubric, "score": 92},
        {"start_seg": 7, "peak_seg": 8, "end_seg": 10, "title": "Second moment", "reason": "Test", **rubric,
         "score": 95},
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
    assert not any("[run]" in ln and "export" not in ln for ln in logs), [ln for ln in logs if "[run]" in ln or "warn" in ln]


def mock_llm_v5(prompt: str) -> str:
    if '"titles"' in prompt or '{"clips"' in prompt:
        return mock_llm(prompt)
    return json.dumps({
        "candidates": [{"start_seg": 1, "peak_seg": 2, "end_seg": 4, "title": "A clip", "reason": "Test",
                        "hook": 6, "payoff": 7, "standalone": 6, "emotion": 5, "score": 80}],
        "stories": [{"start_seg": 0, "end_seg": 13, "title": "A story", "reason": "Test", "score": 85}]})


@pytest.mark.slow
def test_story_becomes_parts(short_video, tmp_path):
    settings = load_settings("fast", tmp_path)
    settings.pipeline["select"]["prompt"] = "select_v5"
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm_v5, log=lambda *_: None)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    parts = sorted((c for c in res.clips if c.series_id), key=lambda c: c.part)
    assert len(parts) >= 2 and [c.part for c in parts] == list(range(1, len(parts) + 1))
    assert all(c.parts == len(parts) and 20 <= c.duration_s <= 61 for c in parts), \
        [(c.clip_id, c.part, c.parts, c.duration_s) for c in res.clips]
    assert all("_p" in c.video and (job_dir / c.video).exists() for c in parts)
    ass = (job_dir / "clips" / parts[0].clip_id / "captions_9x16.ass").read_text(encoding="utf-8")
    assert f"PART 1/{len(parts)}" in ass
    assert "Serien" in (job_dir / "export" / "overview.html").read_text(encoding="utf-8")


@pytest.mark.slow
def test_review_rerender_only_changed(short_video, tmp_path):
    """M10: a word correction renders only that clip again, a rejected clip leaves the export."""
    from clipforge import review
    from clipforge.models import Plan, Transcript

    settings = load_settings("fast", tmp_path)
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None, options={})
    assert (job_dir / "options.json").exists()
    from clipforge.jobs import Job

    job = Job(job_dir)
    plan = job.load_model("plan.json", Plan)
    if len(plan.clips) < 2:
        pytest.skip("mock plan has only one clip")
    keep, drop = plan.clips[0], plan.clips[1]
    tr = job.load_model("transcript.json", Transcript)
    word = next(w for s in tr.segments for w in s.words if keep.start + 2 < w.start < keep.end - 2)
    rev = review.load(job)
    rev.words[review.wkey(word.start)] = "Zebrastreifen"
    rev.clips[drop.clip_id] = review.ClipReview(candidate_id=drop.candidate_id, review="rejected")
    review.save(job, rev)

    logs: list[str] = []
    pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=logs.append, job_dir=job_dir, options={})
    ran = [ln.split()[1] for ln in logs if "[run]" in ln]
    assert f"captions:{keep.clip_id}" in ran and f"render:{keep.clip_id}:9x16" in ran, ran
    assert not any(r.startswith(("transcribe", "select", "track", "reframe")) for r in ran), ran
    assert not any(drop.clip_id in r for r in ran), ran
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    ids = [c.clip_id for c in res.clips]
    assert keep.clip_id in ids and drop.clip_id not in ids and len(ids) == len(plan.clips) - 1
    kept = next(c for c in res.clips if c.clip_id == keep.clip_id)
    assert "Zebrastreifen" in (job_dir / kept.srt).read_text(encoding="utf-8")
    assert kept.words_key

    # M13: editor settings for the kept clip: only its captions and render run again, then the plate
    rev = review.load(job)
    r = rev.clips.get(keep.clip_id) or review.ClipReview(candidate_id=keep.candidate_id, ai_start=keep.start,
                                                         ai_end=keep.end)
    rev.clips[keep.clip_id] = r.model_copy(update={"edit": review.ClipEdit(
        style_overrides={"font_size": 140, "position_y": 0.5})})
    review.save(job, rev)
    logs.clear()
    pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=logs.append, job_dir=job_dir, options={})
    ran = [ln.split()[1] for ln in logs if "[run]" in ln]
    assert f"captions:{keep.clip_id}" in ran and f"render:{keep.clip_id}:9x16" in ran, ran
    assert not any(r.startswith(("transcribe", "select", "track", "critic")) for r in ran), ran   # same text: no LLM
    ass = (job_dir / f"clips/{keep.clip_id}/captions_9x16.ass").read_text(encoding="utf-8")
    assert ",140," in ass
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    assert next(c for c in res.clips if c.clip_id == keep.clip_id).edit_key
    plate = pipeline.plate(job_dir, keep.clip_id, settings, log=lambda *_: None)
    assert plate.name == "plate_9x16.mp4" and plate.stat().st_size > 1000


@pytest.mark.slow
def test_tight_cut_shortens_clips(short_video, tmp_path):
    from clipforge import options
    settings = options.apply(load_settings("fast", tmp_path), {"tight_cut": "on"})
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None,
                           options={"tight_cut": "on"})
    assert any((job_dir / "clips" / c / "cuts.json").read_text() != "[]"
               for c in [d.name for d in (job_dir / "clips").iterdir()])      # something was really cut
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    for c in res.clips:
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(job_dir / c.video)],
            capture_output=True, check=True).stdout)
        real = float(info["format"]["duration"])
        assert abs(real - c.duration_s) < 0.3, (real, c.duration_s)
        assert c.duration_s <= c.end - c.start


@pytest.mark.slow
def test_brand_logo_and_outro(short_video, tmp_path):
    from PIL import Image
    logo, outro = tmp_path / "logo.png", tmp_path / "outro.mp4"
    Image.new("RGBA", (200, 80), (255, 0, 0, 220)).save(logo)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=white:size=1080x1080:rate=30",
                    "-t", "1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(outro)], check=True)
    settings = load_settings("fast", tmp_path)
    settings.pipeline["brand"].update(logo=str(logo), outro=str(outro))
    from clipforge import options
    options.apply(settings, {"brand": "on"})
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None, options={"brand": "on"})
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    for c in res.clips:
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(job_dir / c.video)],
            capture_output=True, check=True).stdout)
        assert abs(float(info["format"]["duration"]) - c.duration_s) < 0.3
        assert c.duration_s >= c.end - c.start + 1.3


@pytest.mark.slow
def test_own_subtitles_skip_whisper(short_video, tmp_path):
    from clipforge import options
    srt = tmp_path / "own.srt"
    srt.write_text("\n".join(f"{i + 1}\n00:{i * 5 // 60:02d}:{i * 5 % 60:02d},000 --> 00:{(i * 5 + 4) // 60:02d}:"
                             f"{(i * 5 + 4) % 60:02d},500\nSentence number {i} is here.\n" for i in range(29)),
                   encoding="utf-8")
    settings = options.apply(load_settings("fast", tmp_path), {"subs": str(srt), "language": "en"})
    logs: list[str] = []
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=logs.append,
                           options={"subs": str(srt), "language": "en"})
    tr = json.loads((job_dir / "transcript.json").read_text(encoding="utf-8"))
    assert tr["engine"] == "subtitle file"
    assert (job_dir / "results.json").exists()


@pytest.mark.slow
def test_collection_best_of(short_video, tmp_path):
    from clipforge import options
    settings = options.apply(load_settings("fast", tmp_path), {"collection": True})
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None,
                           options={"collection": True})
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    col = res.collection
    assert col and col["title"] == "Best of test" and col["llm"]
    assert [c["clip_id"] for c in col["chapters"]] == sorted((c.clip_id for c in res.clips), reverse=True)
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(job_dir / col["video"])],
        capture_output=True, check=True).stdout)
    real = float(info["format"]["duration"])
    assert abs(real - col["duration_s"]) < 0.5, (real, col["duration_s"])
    assert real >= sum(c.duration_s for c in res.clips)       # all clips plus the chapter cards


@pytest.mark.slow
def test_depth_look(short_video, tmp_path):
    from clipforge import options
    from clipforge.stages import matte
    settings = options.apply(load_settings("fast", tmp_path), {"depth": "both"})
    if not matte.available(settings.pipeline):
        pytest.skip("matte model missing")
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None,
                           options={"depth": "both"})
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    for c in res.clips:
        folder = job_dir / "clips" / c.clip_id
        assert (folder / "matte_9x16.mkv").stat().st_size > 1000
        assert "Hook" in (folder / "captions_back_9x16.ass").read_text(encoding="utf-8")
        assert ",Hook," not in (folder / "captions_9x16.ass").read_text(encoding="utf-8")
        assert (job_dir / c.video).stat().st_size > 100_000


@pytest.mark.slow
def test_whole_video_in_parts(short_video, tmp_path):
    settings = load_settings("fast", tmp_path)
    from clipforge import options
    opts = {"parts": 40, "parts_from": "0:10"}
    options.apply(settings, opts)
    asked: list[str] = []

    def llm(prompt):
        asked.append(prompt)
        return mock_llm(prompt)
    job_dir = pipeline.run(str(short_video), settings, llm_fn=llm, log=lambda *_: None, options=opts)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    got = sorted(res.clips, key=lambda c: c.part or 0)
    n = len(got)
    assert n >= 3 and all(c.series_id == "parts" and c.parts == n for c in got)
    assert [c.part for c in got] == list(range(1, n + 1))
    assert got[0].start >= 9.9 and got[-1].end >= 149.0                       # from 0:10 to the end
    assert all(a.end <= b.start + 1e-3 for a, b in zip(got, got[1:]))         # in order, no overlap
    assert all(25 <= c.duration_s <= 60 for c in got), [c.duration_s for c in got]
    assert not any('"candidates"' in p for p in asked)                        # no LLM selection
    ass = (job_dir / "clips" / got[0].clip_id / "captions_9x16.ass").read_text(encoding="utf-8")
    assert f"PART 1/{n}" in ass and "PART 2 COMING UP" in ass.upper()


@pytest.mark.slow
def test_gameplay_run(short_video, tmp_path):
    """M21: content gameplay: content.json, motion signal, gameplay layout (facecam or blur, never crop)."""
    settings = load_settings("fast", tmp_path)
    from clipforge import options
    from clipforge.models import Content, Reframe
    opts = {"content": "gameplay"}
    settings = options.apply(settings, opts)
    job_dir = pipeline.run(str(short_video), settings, llm_fn=mock_llm, log=lambda *_: None, options=opts)
    content = Content.model_validate_json((job_dir / "content.json").read_text(encoding="utf-8"))
    assert content.kind == "gameplay"
    sig = json.loads((job_dir / "signals.json").read_text(encoding="utf-8"))
    assert "motion" in json.dumps(sig)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    assert res.clips
    for c in res.clips:
        rf = Reframe.model_validate_json((job_dir / "clips" / c.clip_id / "reframe.json").read_text(encoding="utf-8"))
        assert all(p.layout in ("facecam", "blur") for p in rf.formats.values()), [p.layout for p in rf.formats.values()]


@pytest.mark.slow
def test_clean_after_copy_and_render_again(short_video, tmp_path, monkeypatch):
    """Storage: clips once in the storage folder, then the source and audio.wav go; a new render downloads the
    source again and keeps Whisper and the LLM selection cached."""
    from clipforge.stages import ingest

    calls = []

    def fake_download(url, downloads_dir, cookies=None, max_height=1080):
        downloads_dir.mkdir(parents=True, exist_ok=True)
        dst = downloads_dir / "generic_test.mp4"
        shutil.copy2(short_video, dst)      # a new file: new modification time, like a real new download
        calls.append(url)
        return dst, {"id": "test", "title": "Test video", "heatmap": []}

    monkeypatch.setattr(ingest, "download", fake_download)
    drive = tmp_path / "drive"
    drive.mkdir()
    settings = load_settings("fast", tmp_path / "data")
    settings.pipeline["storage"]["copy_to"] = str(drive)
    url = "https://example.com/video.mp4"
    logs: list[str] = []
    job_dir = pipeline.run(url, settings, llm_fn=mock_llm, log=logs.append)
    res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
    assert res.clips and len(calls) == 1
    # cleaned: source download and audio.wav gone, recorded in cleaned.json
    assert not (tmp_path / "data" / "downloads" / "generic_test.mp4").exists()
    assert not (job_dir / "audio.wav").exists() and (job_dir / "cleaned.json").exists()
    # export: hard links, no ZIPs; storage folder: every video once
    assert not list((job_dir / "export").glob("*.zip"))
    copy = next(drive.iterdir())
    assert not list(copy.rglob("*.zip")) and not list((copy / "posting").rglob("*.mp4"))
    assert len(list(copy.glob("*.mp4"))) == len(res.clips)
    # clip videos only in the storage folder now ([storage] clean_clips_after_copy)
    assert not list(job_dir.rglob("clip_*.mp4")) and not list((job_dir / "export").rglob("*.mp4"))

    logs.clear()
    pipeline.run(url, settings, llm_fn=lambda p: pytest.fail("LLM asked again"), log=logs.append, job_dir=job_dir)
    assert len(calls) == 2                                           # the source was downloaded again
    text = "\n".join(logs)
    assert "[cache] transcribe" in text and "[cache] select" in text, text
    assert "Clips aus der Ablage zurückgeholt" in text and "[cache] render" in text, text   # not rendered again
    assert len(list(next(drive.iterdir()).glob("*.mp4"))) == len(res.clips)
