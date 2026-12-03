"""Fast unit tests (no models, no video)."""

import numpy as np

from clipforge.jobs import make_cache_key
from clipforge.models import Face, FaceSample, LlmCandidate, LlmSelection, Segment, Tracks, Transcript, Word
from clipforge.stages import captions, reframe, select, transcribe
from clipforge.stages.boundaries import padded
from clipforge.stages.track import link_faces


def words_from(text: str, start: float = 0.0, step: float = 0.4) -> list[Word]:
    out, t = [], start
    for w in text.split():
        out.append(Word(w=w, start=round(t, 2), end=round(t + step - 0.05, 2)))
        t += step
    return out


def make_transcript(n_sentences: int = 40, words_each: int = 10) -> Transcript:
    words = []
    t = 0.0
    for i in range(n_sentences):
        ws = words_from(" ".join(f"w{i}_{j}" for j in range(words_each - 1)) + " end.", t)
        words += ws
        t = ws[-1].end + 0.3
    segs = transcribe.build_units(words, 0.8, 15)
    return Transcript(language="en", model="test", engine="test", device="CPU", segments=segs)


# --- transcribe -------------------------------------------------------------

def test_units_split_on_sentence_end_and_gap():
    words = words_from("Hello there. How are you") + words_from("again", start=5.0)
    segs = transcribe.build_units(words, split_gap_s=0.8, max_unit_s=15)
    assert [s.text for s in segs] == ["Hello there.", "How are you", "again"]
    assert [s.id for s in segs] == [0, 1, 2]


def test_units_split_when_too_long():
    words = words_from(" ".join(["word"] * 60))  # 24 s without punctuation
    segs = transcribe.build_units(words, 0.8, 15)
    assert len(segs) == 2
    assert all(s.end - s.start <= 15.5 for s in segs)


def test_quiet_cuts_finds_silence():
    sr = 16000
    rng = np.random.default_rng(0)
    audio = (rng.standard_normal(sr * 100) * 0.3).astype(np.float32)
    audio[sr * 52: sr * 53] = 0.0  # silence near the 50 s border
    cuts = transcribe.quiet_cuts(audio, chunk_s=50, search_s=10)
    assert cuts[0] == 0 and cuts[-1] == len(audio)
    assert sr * 52 <= cuts[1] <= sr * 53


# --- select -----------------------------------------------------------------

def test_fit_length_extends_short_picks():
    tr = make_transcript()
    c = LlmCandidate(start_seg=3, end_seg=3, title="t", reason="r", score=50)
    a, b = select.fit_length(c, tr.segments, 20, 60)
    d = tr.segments[b].end - tr.segments[a].start
    assert 20 <= d <= 60 and a == 3


def test_fit_length_trims_long_picks():
    tr = make_transcript()
    c = LlmCandidate(start_seg=0, end_seg=30, title="t", reason="r", score=50)
    a, b = select.fit_length(c, tr.segments, 20, 60)
    assert tr.segments[b].end - tr.segments[a].start <= 60 and a == 0


def test_resolve_drops_overlaps_and_bad_ids():
    tr = make_transcript()
    sel = LlmSelection(candidates=[
        LlmCandidate(start_seg=0, end_seg=6, title="a", reason="r", score=60),
        LlmCandidate(start_seg=4, end_seg=10, title="b", reason="r", score=90),   # overlaps a, higher score
        LlmCandidate(start_seg=999, end_seg=1000, title="c", reason="r", score=99),  # invalid ids
    ])
    out = select.resolve(sel, tr.segments, 20, 60)
    assert [c.title for c in out] == ["b"]


def test_select_with_mock_llm_and_fallback_fill():
    tr = make_transcript()
    answer = '{"candidates": [{"start_seg": 2, "end_seg": 8, "title": "Good", "reason": "r", "score": 80}]}'
    picked, warnings, fallback = select.select(tr, lambda p: answer, 3, 20, 60, select.prompt_text("select_v1"),
                                               "German", 100000, 0, log=lambda *_: None, min_fill=3)
    assert len(picked) == 3 and fallback
    spans = sorted((c.start, c.end) for c in picked)
    assert all(spans[i][1] <= spans[i + 1][0] for i in range(len(spans) - 1))
    assert all(20 <= c.end - c.start <= 60 for c in picked)


def test_select_survives_garbage_llm_output():
    tr = make_transcript()
    picked, warnings, fallback = select.select(tr, lambda p: "not json", 3, 20, 60, select.prompt_text("select_v1"),
                                               "German", 100000, 1, log=lambda *_: None, min_fill=3)
    assert len(picked) == 3 and fallback and any("invalid LLM answer" in w for w in warnings)


def test_blocks_map_back_to_sentence_borders():
    tr = make_transcript()  # sentences of about 4 s
    blocks, mapping = select.make_blocks(tr.segments, 8.0)
    assert len(blocks) < len(tr.segments)
    assert all(b.end - b.start < 13 for b in blocks)
    # every segment belongs to exactly one block, in order
    covered = [i for a, b in mapping.values() for i in range(a, b + 1)]
    assert covered == [s.id for s in tr.segments]
    sel = select.to_segment_ids(LlmSelection(candidates=[
        LlmCandidate(start_seg=2, end_seg=4, title="t", reason="r", score=5),
        LlmCandidate(start_seg=2, end_seg=999, title="x", reason="r", score=5)]), mapping)
    assert len(sel.candidates) == 1
    assert sel.candidates[0].start_seg == mapping[2][0] and sel.candidates[0].end_seg == mapping[4][1]


def test_select_v2_with_blocks_and_mock_llm():
    tr = make_transcript()
    answer = '{"candidates": [{"start_seg": 1, "end_seg": 4, "title": "Good", "reason": "r", "score": 80}]}'
    prompts = []
    picked, _, _ = select.select(tr, lambda p: prompts.append(p) or answer, 3, 20, 60, select.prompt_text("select_v2"),
                                 "German", 100000, 0, log=lambda *_: None, block_s=8.0)
    assert "[1] (" in prompts[0] and "00:" not in prompts[0]
    assert any(c.title == "Good" and 20 <= c.end - c.start <= 60 for c in picked)


def test_prompt_formats():
    tr = make_transcript(3)
    p = select.build_prompt(select.prompt_text("select_v1"), tr.segments, 3, 20, 60, "en", "German")
    assert "[0] 00:00" in p and "{" in p and "between 20 and 60" in p


# --- boundaries -------------------------------------------------------------

def test_pads_do_not_cut_into_neighbour_words():
    ws = [Word(w="a", start=0.0, end=1.0), Word(w="b", start=1.05, end=2.0),
          Word(w="c", start=2.1, end=3.0), Word(w="d", start=3.1, end=4.0)]
    s, e = padded(1.05, 3.0, ws, 0.15, 0.3, 10.0)
    assert s == 1.0 and e == 3.1


# --- track / reframe --------------------------------------------------------

def test_dominant_track_is_big_steady_face():
    big = Face(x=0.6, y=0.2, w=0.2, h=0.3, score=0.9)
    small = Face(x=0.1, y=0.1, w=0.05, h=0.08, score=0.9)
    samples = [FaceSample(t=i * 0.2, faces=[big.model_copy(), small.model_copy()]) for i in range(10)]
    dom = link_faces(samples, FACES)
    assert {f.track_id for s in samples for f in s.faces if f.w == 0.2} == {dom}


FACES = {"score_threshold": 0.6, "max_gap_s": 2.0, "match_dist": 1.5, "match_dist_per_s": 1.0,
         "predict_max_s": 0.6, "max_size_ratio": 1.6, "look_max": 0.5}


def _ids(samples):
    return {f.track_id for s in samples for f in s.faces}


def test_small_shaking_face_stays_one_track():
    # 0.025 wide face that jitters by most of its width: the old overlap rule made a new track nearly every sample
    jit = [0.0, 0.015, -0.01, 0.02, -0.015, 0.01, 0.0, -0.02, 0.015, 0.005]
    samples = [FaceSample(t=i * 0.2, faces=[Face(x=0.4 + d, y=0.2 - d / 2, w=0.025, h=0.045, score=0.9)])
               for i, d in enumerate(jit)]
    link_faces(samples, FACES)
    assert len(_ids(samples)) == 1


def test_face_moving_at_constant_speed_stays_one_track():
    # a camera pan: the face moves 1.5 face widths per sample, its boxes never overlap
    samples = [FaceSample(t=i * 0.2, faces=[Face(x=0.05 + 0.06 * i, y=0.3, w=0.04, h=0.07, score=0.9)])
               for i in range(12)]
    link_faces(samples, FACES)
    assert len(_ids(samples)) == 1


def test_two_people_side_by_side_keep_their_ids():
    samples = [FaceSample(t=i * 0.2, faces=[Face(x=0.25 + 0.005 * (i % 2), y=0.3, w=0.08, h=0.14, score=0.9),
                                             Face(x=0.65 - 0.005 * (i % 2), y=0.3, w=0.08, h=0.14, score=0.9)])
               for i in range(10)]
    link_faces(samples, FACES)
    left = {s.faces[0].track_id for s in samples}
    right = {s.faces[1].track_id for s in samples}
    assert len(left) == 1 and len(right) == 1 and left != right


def test_unsure_face_continues_but_never_starts_a_track():
    face = lambda score: Face(x=0.4, y=0.2, w=0.1, h=0.18, score=score)
    ghost = Face(x=0.8, y=0.6, w=0.05, h=0.09, score=0.5)       # unsure and new: dropped
    samples = [FaceSample(t=0.0, faces=[face(0.9)]), FaceSample(t=0.2, faces=[face(0.5), ghost]),
               FaceSample(t=0.4, faces=[face(0.9)])]
    link_faces(samples, FACES)
    assert [len(s.faces) for s in samples] == [1, 1, 1]
    assert len(_ids(samples)) == 1


def test_after_a_cut_a_different_face_at_the_same_place_is_new():
    import numpy as np
    red, blue = np.zeros((16, 8), "float32"), np.zeros((16, 8), "float32")
    red[0, 5], blue[10, 5] = 1.0, 1.0
    f = lambda: Face(x=0.4, y=0.2, w=0.1, h=0.18, score=0.9)
    samples = [FaceSample(t=0.0, faces=[f()]), FaceSample(t=0.2, faces=[f()]),
               FaceSample(t=0.4, faces=[f()], cut=True), FaceSample(t=0.6, faces=[f()])]
    looks = [[red], [red], [blue], [blue]]
    link_faces(samples, FACES, looks)
    ids = [s.faces[0].track_id for s in samples]
    assert ids[0] == ids[1] and ids[2] == ids[3] and ids[1] != ids[2]
    # the same look after the cut (camera back on the same person) keeps the id
    samples = [FaceSample(t=0.0, faces=[f()]), FaceSample(t=0.4, faces=[f()], cut=True)]
    link_faces(samples, FACES, [[red], [red]])
    assert len(_ids(samples)) == 1


def test_reframe_centres_face_and_clamps():
    face = Face(x=0.9, y=0.3, w=0.08, h=0.15, score=0.9, track_id=0)
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0,
                samples=[FaceSample(t=0, faces=[face])])
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920)
    assert (fp.crop_w, fp.crop_h) == (608, 1080)
    x, y = reframe.crop_xy(fp, 1920, 1080)
    assert x == 1920 - 608 and y == 0  # clamped to the right edge


def test_reframe_center_without_faces():
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=None, samples=[])
    fp = reframe.plan(tr, 1920, 1080, 1080, 1920)
    assert fp.layout == "center" and reframe.crop_xy(fp, 1920, 1080) == (656, 0)


# --- captions ---------------------------------------------------------------

def test_ass_is_clip_relative_and_highlights():
    tr = Transcript(language="en", model="t", engine="t", device="CPU",
                    segments=[Segment(id=0, start=100.0, end=102.0, text="hi {you} there.",
                                      words=words_from("hi {you} there.", 100.0, 0.6))])
    style = captions.load_style("default")
    words = captions.clip_words(tr, 99.5, 103.0)
    ass = captions.build_ass(words, style, 1080, 1920, 3.5)
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue")]
    assert len(lines) == 3
    assert lines[0].startswith("Dialogue: 0,0:00:00.50,")
    assert "PlayResX: 1080" in ass and "(YOU)" in ass  # braces escaped, uppercase


def test_srt_time_format():
    assert captions.srt_time(3661.5) == "01:01:01,500"
    assert captions.ass_time(61.234) == "0:01:01.23"


def test_cache_key_changes_with_params():
    assert make_cache_key("x", "1", a=1) != make_cache_key("x", "1", a=2)
    assert make_cache_key("x", "1", a=1) == make_cache_key("x", "1", a=1)


def test_worker_output_finds_crashed_chunk():
    from clipforge.stages.transcribe import chunk_words, read_worker_output

    lines = ['{"start": 0}', '{"done": 0, "language": "en", "words": [["Hi", 0.5, 0.9]]}', '{"start": 1}']
    done, lang, running = read_worker_output(lines)
    assert done == {0: [["Hi", 0.5, 0.9]]} and lang == "en" and running == 1
    done[1] = [["Bye", 1.0, 1.5, 0.9]]  # filled by the fallback engine
    raw = chunk_words(done, {0: 0, 1: 16000 * 60})
    assert raw[0] == ("Hi", 0.5, 0.9, None) and raw[1] == ("Bye", 61.0, 61.5, 0.9)
