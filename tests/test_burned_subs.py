"""Burned-in subtitle detection and handling (no OCR model needed)."""

import pytest

from clipforge.models import BurnedSubs, Face, FaceSample, Segment, Tracks, Transcript, Word
from clipforge.stages import captions, reframe, render, subs

CFG = {"window_s": 4.0, "min_match_ratio": 0.6, "min_frames_ratio": 0.3, "pad": 0.0}


def transcript_of(text: str, start: float = 0.0, step: float = 0.4) -> Transcript:
    words, t = [], start
    for w in text.split():
        words.append(Word(w=w, start=round(t, 2), end=round(t + step - 0.05, 2)))
        t += step
    return Transcript(language="en", model="t", engine="t", device="CPU",
                      segments=[Segment(id=0, start=words[0].start, end=words[-1].end, text=text, words=words)])


TR = transcript_of("but I always remind her there's a difference between revenue and profit and nothing puts "
                   "a smile on my face more than walking down King's Road or Pavilion Road")


def test_match_ratio_ignores_spaces_and_case():
    assert subs.match_ratio("butIalwaysremindher", "but I always remind her there's") > 0.9
    assert subs.match_ratio("OPEN 24 HOURS", "but I always remind her") < 0.3


def test_detects_subtitles_matching_speech():
    samples = [(t, [("butIalwaysremindher", 0.86, 0.90, 0.37, 0.63), ("EXIT", 0.10, 0.13, 0.8, 0.9)])
               for t in (1.0, 2.0, 3.0)]
    samples += [(7.0, [("King'sRoadorPavilionRoad", 0.85, 0.90, 0.35, 0.66)]), (9.0, [])]
    bs = subs.decide(samples, TR, CFG)
    assert bs.detected and bs.frames_with_subs == 4
    assert bs.y0 == 0.85 and bs.y1 == 0.90 and bs.x0 == 0.35


def test_big_logo_matching_a_spoken_word_is_ignored():
    samples = [(t, [("butIalwaysremindher", 0.86, 0.90, 0.37, 0.63)]) for t in (1.0, 2.0, 3.0)]
    samples.append((2.5, [("REMIND", 0.25, 0.72, 0.2, 0.56)]))  # huge logo, word is also spoken
    bs = subs.decide(samples, TR, CFG)
    assert bs.detected and bs.y0 == 0.86


def test_sign_is_not_a_subtitle():
    samples = [(t, [("Pavilion Coffee Bar", 0.30, 0.35, 0.1, 0.4)]) for t in (1.0, 3.0, 5.0, 7.0)]
    tr = transcript_of("something completely different is said here all the time")
    assert not subs.decide(samples, tr, CFG).detected


def test_foreign_language_subtitles_by_changing_text():
    samples = [(1.0, [("Aber ich erinnere sie immer", 0.86, 0.90, 0.3, 0.7)]),
               (3.0, [("es gibt einen Unterschied", 0.86, 0.90, 0.3, 0.7)]),
               (5.0, [("zwischen Umsatz und Gewinn", 0.86, 0.90, 0.3, 0.7)]), (7.0, [])]
    assert subs.decide(samples, TR, CFG).detected


def test_channel_logo_with_ocr_typos_is_not_a_subtitle():
    # measured 2026-11-28 on a Bloomberg panel: logo read 8 times, once as "Bleamherg", plus a name tag
    texts = ["Bloomberg"] * 5 + ["Bleamherg", "Bloomberg", "Chief of Advanced Technology"]
    samples = [(i * 5.5, [(x, 0.05, 0.14, 0.73, 0.89)]) for i, x in enumerate(texts)]
    assert not subs.decide(samples, TR, CFG).detected
    assert subs.distinct_texts(["Bloomberg", "Bleamherg", "BLOOMBERG"]) == 1


def test_game_timer_is_not_a_subtitle():
    samples = [(t, [(txt, 0.02, 0.06, 0.45, 0.55)])
               for t, txt in ((1.0, "46:23"), (3.0, "46:19"), (5.0, "46:08"), (7.0, "0:00:00"))]
    assert not subs.decide(samples, TR, CFG).detected


def test_changing_game_text_in_the_middle_is_not_a_subtitle():
    samples = [(t, [(txt, 0.38, 0.41, 0.3, 0.7)])
               for t, txt in ((1.0, "Clear Getaway now"), (3.0, "Find the locker room"), (5.0, "Turn off the lights"))]
    assert not subs.decide(samples, TR, CFG).detected


def _tracks():
    face = Face(x=0.45, y=0.2, w=0.1, h=0.2, score=0.9, track_id=0)
    return Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0, samples=[FaceSample(t=0, faces=[face])])


BAND = BurnedSubs(detected=True, frames=8, frames_with_subs=6, y0=0.84, y1=0.91, x0=0.3, x1=0.7)


def test_keep_adds_no_captions():
    fp = reframe.plan(_tracks(), 1920, 1080, 1080, 1920, BAND, "keep")
    assert fp.burned_subs_action == "keep" and not fp.add_captions


def test_crop_keeps_band_outside_frame():
    fp = reframe.plan(_tracks(), 1920, 1080, 1080, 1920, BAND, "crop")
    x, y = reframe.crop_xy(fp, 1920, 1080)
    assert fp.burned_subs_action == "crop" and fp.add_captions
    assert y + fp.crop_h <= int(0.84 * 1080)
    assert abs(fp.crop_w / fp.crop_h - 9 / 16) < 0.01


def test_crop_falls_back_to_cover_when_band_is_in_the_middle():
    mid = BAND.model_copy(update={"y0": 0.45, "y1": 0.55})
    assert reframe.plan(_tracks(), 1920, 1080, 1080, 1920, mid, "crop").burned_subs_action == "cover"


def test_cover_places_our_captions_on_their_band():
    fp = reframe.plan(_tracks(), 1920, 1080, 1080, 1920, BAND, "cover")
    assert fp.caption_center_y == pytest.approx(0.875, abs=0.01)
    m = captions.margin_for_center(fp.caption_center_y, 1920, 110)
    assert 150 < m < 250


def test_not_detected_means_normal_clip():
    none = BurnedSubs(detected=False, frames=8, frames_with_subs=0)
    fp = reframe.plan(_tracks(), 1920, 1080, 1080, 1920, none, "keep")
    assert fp.add_captions and fp.burned_subs_action == "none"


def test_hide_filters():
    band = render.band_px(BAND, 1920, 1080)
    assert render.hide_filter("delogo", band, 25).startswith("delogo=x=576:y=907")
    cover = render.hide_filter("cover", band, 25)
    assert "luma_radius=25" in cover and "chroma_radius=" in cover and cover.endswith(",")
    assert render.hide_filter("keep", band, 25) == ""
    assert render.hide_filter("cover", None, 25) == ""
