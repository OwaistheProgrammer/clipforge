"""Best-of collection: LLM choice validation, fallback order, chapter card, FFmpeg concat arguments."""

import json

import numpy as np
import pytest

from clipforge.config import load_settings
from clipforge.models import PlannedClip
from clipforge.stages import collection
from clipforge.stages.captions import load_style

CFG = {"min_clips": 3, "max_clips": 4, "chapter_chars": 20, "title_chars": 30, "fallback_title": "Best of"}


def clips(n=5):
    return [PlannedClip(clip_id=f"c{i:02d}", candidate_id=f"m{i}", start=i * 100.0, end=i * 100.0 + 30,
                        title=f"Moment {i}", reason="r", score=70 + i * 3) for i in range(1, n + 1)]


def test_parse_keeps_order_drops_bad_ids():
    raw = json.dumps({"title": "Die besten Stellen", "chapters": [
        {"id": 3, "title": "Der Anfang"}, {"id": 3, "title": "doppelt"}, {"id": 9, "title": "gibt es nicht"},
        {"id": 1, "title": ""}, {"id": 5, "title": "Ein sehr langer Kapiteltitel der zu lang ist"}]})
    col = collection.parse(raw, clips(), CFG)
    assert [c.clip_id for c in col.chapters] == ["c03", "c01", "c05"]
    assert col.chapters[1].title == "Moment 1"            # empty title -> clip title
    assert len(col.chapters[2].title) <= 20 and col.chapters[2].title.endswith("…")
    assert col.chapters[0].start == 300.0


def test_parse_too_few_and_cut_to_max():
    with pytest.raises(ValueError):
        collection.parse(json.dumps({"title": "x", "chapters": [{"id": 1, "title": "a"}]}), clips(), CFG)
    many = json.dumps({"title": "x", "chapters": [{"id": i, "title": "a"} for i in range(1, 6)]})
    assert len(collection.parse(many, clips(), CFG).chapters) == 4
    # only two clips exist: two are enough
    assert len(collection.parse(json.dumps({"title": "x", "chapters": [{"id": 2}, {"id": 1}]}), clips(2), CFG).chapters) == 2


def test_parse_code_fence():
    raw = "```json\n" + json.dumps({"title": "T", "chapters": [{"id": i} for i in (1, 2, 3)]}) + "\n```"
    assert collection.parse(raw, clips(), CFG).title == "T"


def test_fallback_best_in_source_order():
    col = collection.fallback(clips(6), CFG)
    assert not col.llm and col.title == "Best of"
    assert [c.clip_id for c in col.chapters] == ["c03", "c04", "c05", "c06"]   # 4 best, source order


def test_card_size_and_text():
    frame = np.full((360, 640, 3), 200, np.uint8)
    style = load_style("default")
    img = collection.card(frame, (540, 960), "2/5", "Der Trainer lacht", "Best of", style, {}, "de")
    assert img.size == (540, 960)
    arr = np.asarray(img)
    assert arr.mean() < 200 * 0.6              # darkened
    assert (arr[:, :, 0] > 230).any()          # white or yellow text drawn
    blank = collection.card(None, (300, 400), "1/3", "", "", style, {}, None)
    assert blank.size == (300, 400)


def test_concat_args_inputs_and_graph():
    parts = [("card", "card_01.png", 1.5), ("video", "../clips/c01/clip_9x16.mp4", 20.0),
             ("card", "card_02.png", 1.5), ("video", "../clips/c02/clip_9x16.mp4", 12.5)]
    args = collection.concat_args(parts, 1080, 1920, 30.0, 48000, ["-c:v", "libx264"], "160k", "best_of_9x16.mp4")
    assert args.count("-i") == 6                       # 2 cards x (image + silence) + 2 videos
    graph = args[args.index("-filter_complex") + 1]
    assert "concat=n=4:v=1:a=1" in graph
    assert "[2:v]" in graph and "[2:a]" in graph       # first video: picture and sound from the same input
    assert "[1:a]" in graph                            # silence of the first card
    assert args[-1] == "best_of_9x16.mp4"
    k = args.index("../clips/c01/clip_9x16.mp4")
    assert args[k - 3:k - 1] == ["-t", "20.000"]       # brand outro inside the clip is cut off


def test_option_switches_stage(tmp_path):
    from clipforge import options
    s = load_settings("fast", tmp_path)
    assert not collection.enabled(s.pipeline)
    options.apply(s, options.clean({"collection": "on"}))
    assert collection.enabled(s.pipeline)
