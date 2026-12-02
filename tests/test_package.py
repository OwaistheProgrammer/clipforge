"""Posting kit: post texts per platform, cover image, ZIP per platform."""

import json
import zipfile

import numpy as np
from PIL import Image

from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import PlannedClip, Segment, SourceInfo, SourceRef, Transcript, Word
from clipforge.stages import cover, export, postcopy


def clip(cid="c01", start=10.0, end=40.0, title="Der beste Moment"):
    return PlannedClip(clip_id=cid, candidate_id="m1", start=start, end=end, title=title, reason="r", score=90)


def settings(tmp_path, platforms=""):
    s = load_settings("fast", tmp_path)
    s.pipeline.setdefault("output", {})["platforms"] = platforms
    return s


def make_job(tmp_path):
    job = Job.create(tmp_path / "jobs", SourceRef(kind="file", value="x.mp4"), "fast")
    words = [Word(w=w, start=12 + i, end=12.5 + i) for i, w in enumerate(
        "Training ist wichtig sagt der Trainer . Training Mannschaft".split())]
    job.save_model("transcript.json", Transcript(language="de", model="t", engine="t", device="CPU", segments=[
        Segment(id=0, start=12, end=21, text="Training ist wichtig, sagt der Trainer. Training Mannschaft", words=words)]))
    job.save_model("source.json", SourceInfo(path="x.mp4", original="x.mp4", title="Video"))
    return job


def test_cut_keeps_words_whole():
    assert postcopy.cut("kurz", 10) == "kurz"
    out = postcopy.cut("Das ist ein sehr langer Satz", 14)
    assert len(out) <= 14 and out.endswith("…") and not out.endswith(" …")
    assert postcopy.cut("egal", 0) == ""


def test_tags_cleaned_limited_and_filled():
    assert postcopy.fix_tags(["#Fussball Liga", "x" * 30, "fussballliga"], ["Training"], 3, 5, 20) == \
        ["FussballLiga", "x" * 20, "Training"]
    assert len(postcopy.fix_tags([f"t{i}" for i in range(9)], [], 3, 5, 20)) == 5


def test_targets_default_and_chosen(tmp_path):
    assert postcopy.targets(settings(tmp_path).pipeline) == ["tiktok", "shorts", "reels"]
    assert postcopy.targets(settings(tmp_path, "x,linkedin").pipeline) == ["x", "linkedin"]


def test_run_with_llm_enforces_limits(tmp_path):
    job = make_job(tmp_path)
    s = settings(tmp_path, "x,tiktok")

    def llm(prompt):
        assert "x: title max 0" in prompt and "clip title: Der beste Moment" in prompt
        return json.dumps({"posts": [
            {"id": 1, "platform": "x", "title": "Weg damit", "description": "A " * 300 + "#tag", "tags": ["a", "b", "c"]},
            {"id": 1, "platform": "tiktok", "title": "Titel", "description": "Text #mehr", "tags": ["#eins"]},
            {"id": 7, "platform": "tiktok", "title": "falsche id"}]})

    info = postcopy.run(job, s, [clip()], llm, log=lambda *_: None)
    assert not info["retry"]
    posts = postcopy.posts_for(job, clip())
    assert posts["x"].title == "" and len(posts["x"].description) <= 240 and "#" not in posts["x"].description
    assert len(posts["x"].tags) == 2                       # x allows 1-2
    assert posts["tiktok"].description == "Text"
    assert posts["tiktok"].tags[0] == "eins" and len(posts["tiktok"].tags) == 3   # filled from the transcript
    assert "Training" in posts["tiktok"].tags
    assert postcopy.posts_for(job, clip(title="anders")) == {}     # stale after a title change


def test_run_without_llm_uses_fallback_and_retries(tmp_path):
    job = make_job(tmp_path)
    info = postcopy.run(job, settings(tmp_path), [clip()], lambda p: "kein json", log=lambda *_: None)
    assert info["retry"] and info["warnings"]
    post = postcopy.posts_for(job, clip())["tiktok"]
    assert post.source == "fallback" and post.title == "Der beste Moment"
    assert "#Training" in postcopy.as_text(post)


def test_cover_picks_sharp_frame_and_draws_title(tmp_path):
    flat = np.full((64, 36, 3), 120, np.uint8)
    noisy = np.random.default_rng(1).integers(0, 255, (64, 36, 3), dtype=np.uint8)
    assert cover.frame_score(noisy) > cover.frame_score(flat)
    img = Image.new("RGB", (360, 640), (120, 120, 120))
    out = cover.draw_title(img, "Ein sehr langer Titel mit vielen Wörtern für zwei Zeilen und mehr",
                           cover.load_style("default"), {"cover_title_band": 0.24}, "de")
    top = np.asarray(out)[:150].astype(int)
    assert top.min() < 60          # dark fade and black outline at the top
    assert (np.asarray(out)[400:] == 120).all()    # the rest stays untouched


def test_write_kits_zip(tmp_path):
    out = tmp_path / "export"
    out.mkdir()
    folder = tmp_path / "clip"
    folder.mkdir()
    (out / "01_a.mp4").write_bytes(b"video")
    Image.new("RGB", (9, 16)).save(folder / "cover_9x16.jpg")
    post = postcopy.PostCopy(title="T", description="D", tags=["x"])
    items = [{"base": "01_a", "folder": folder, "videos": {"9x16": "export/01_a.mp4"}, "posts": {"tiktok": post}}]
    kits = export.write_kits(out, items, ["tiktok"], ["9x16"], {"tiktok": {"format": "9x16"}})
    assert kits == {"tiktok": "export/posting/tiktok"} and not list(out.glob("*.zip"))
    video = out / "posting" / "tiktok" / "01_a.mp4"
    assert video.read_bytes() == b"video" and video.stat().st_nlink == 2      # a hard link, no second copy
    with zipfile.ZipFile(export.zip_kit(out / "posting" / "tiktok", tmp_path / "kit.zip")) as z:
        assert sorted(z.namelist()) == ["01_a.mp4", "01_a.txt", "01_a_cover.jpg"]
        assert z.read("01_a.txt").decode("utf-8") == "T\n\nD\n\n#x\n"
