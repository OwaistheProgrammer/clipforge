"""Packaging: headline for the hook, highlight words, translated captions."""

import json

from clipforge.config import load_settings
from clipforge.jobs import Job
from clipforge.models import PlannedClip, Segment, SourceInfo, SourceRef, Transcript, Word
from clipforge.stages import captions, packaging


def clip(cid="c01", start=10.0, end=30.0, title="Ein Titel"):
    return PlannedClip(clip_id=cid, candidate_id="m1", start=start, end=end, title=title, reason="r", score=90)


def make_job(tmp_path):
    job = Job.create(tmp_path / "jobs", SourceRef(kind="file", value="x.mp4"), "fast")
    w1 = [Word(w=x, start=11 + i * 0.5, end=11.4 + i * 0.5) for i, x in enumerate("Wir haben 300 Franken verloren".split())]
    w2 = [Word(w=x, start=15 + i * 0.5, end=15.4 + i * 0.5) for i, x in enumerate("Das war bitter".split())]
    job.save_model("transcript.json", Transcript(language="de", model="t", engine="t", device="CPU", segments=[
        Segment(id=0, start=11, end=13.4, text="Wir haben 300 Franken verloren", words=w1),
        Segment(id=1, start=15, end=16.4, text="Das war bitter", words=w2)]))
    job.save_model("source.json", SourceInfo(path="x.mp4", original="x.mp4", title="Video"))
    return job


def test_headline_and_highlights_are_validated(tmp_path):
    job = make_job(tmp_path)
    s = load_settings("fast", tmp_path)

    def llm(prompt):
        assert "[1]" in prompt and "Franken" in prompt
        return json.dumps({"items": [{"id": 1, "headline": ["300 Franken weg", "x" * 60, "third"],
                                      "highlights": ["Franken", "erfunden", "franken", "300"]}]})

    info = packaging.run(job, s, [clip()], llm, log=lambda *_: None)
    assert not info["retry"]
    pk = packaging.pack_for(job, clip())
    assert pk.headline[0] == "300 Franken weg" and len(pk.headline) == 2 and len(pk.headline[1]) <= 28
    assert pk.highlights == ["Franken", "300"]          # invented word and duplicate dropped
    assert packaging.headline_text(s.pipeline, job, clip()).startswith("300 Franken weg")
    words = captions.clip_words(job.load_model("transcript.json", Transcript), 10, 30)
    picked = captions.pick_keywords(words, "x", {"max_share": 0.5, "min_len": 99}, "de", pk.highlights)
    assert {words[i].w for i in picked} >= {"Franken"}


def test_bad_answer_keeps_title_and_retries(tmp_path):
    job = make_job(tmp_path)
    s = load_settings("fast", tmp_path)
    info = packaging.run(job, s, [clip()], lambda p: "no json", log=lambda *_: None)
    assert info["retry"] and info["warnings"]
    assert packaging.headline_text(s.pipeline, job, clip()) is None


def test_translation_words_share_segment_time(tmp_path):
    job = make_job(tmp_path)
    s = load_settings("fast", tmp_path)
    s.pipeline["captions"]["translate_to"] = "en"

    def llm(prompt):
        assert "into en" in prompt
        return json.dumps({"lines": [{"id": 0, "text": "We lost 300 francs"}, {"id": 1, "text": "That hurt"}]})

    assert not packaging.translate(job, s, [clip()], llm, log=lambda *_: None)["retry"]
    tr = job.load_model("transcript.json", Transcript)
    words = packaging.translated_words(tr, packaging.load_translations(job)["en"], 10, 30)
    assert [w.w for w in words] == ["We", "lost", "300", "francs", "That", "hurt"]
    assert words[0].start == 1.0 and abs(words[3].end - 3.4) < 1e-6      # first segment 11.0-13.4 s
    assert all(a.end <= b.start + 1e-6 for a, b in zip(words, words[1:]))
    # a second run sends nothing new
    assert packaging.translate(job, s, [clip()], lambda p: 1 / 0, log=lambda *_: None)["retry"] is False
