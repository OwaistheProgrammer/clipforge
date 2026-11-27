"""Automatic clip count and the overview page."""

from clipforge.models import Candidate, Candidates, HeatPoint, Segment, Transcript, Word
from clipforge.stages import boundaries, overview, select

CLIPS = {"moments_per_10min": 5, "min_moments": 3, "max_moments": 15}


def cand(i: int, score: int, start: float) -> Candidate:
    return Candidate(id=f"cand_{i:02d}", start_seg=i, end_seg=i, title=f"Moment {i} <b>", reason="weil & so",
                     score=score, start=start, end=start + 30)


def transcript_of_minutes(minutes: float) -> Transcript:
    w = Word(w="x.", start=0, end=minutes * 60)
    return Transcript(language="en", model="t", engine="t", device="CPU",
                      segments=[Segment(id=0, start=0, end=minutes * 60, text="x.", words=[w])])


def test_more_moments_for_longer_videos():
    assert select.max_moments(transcript_of_minutes(3), CLIPS) == 3       # minimum
    assert select.max_moments(transcript_of_minutes(18), CLIPS) == 9
    assert select.max_moments(transcript_of_minutes(120), CLIPS) == 15    # maximum


def test_render_only_good_moments():
    c = Candidates(prompt_version="v", model="m", candidates=[cand(1, 40, 0), cand(2, 85, 100), cand(3, 72, 200),
                                                               cand(4, 60, 300)])
    chosen = boundaries.to_render(c, 70, 10)
    assert [x.score for x in chosen] == [85, 72]          # in time order
    assert [x.score for x in boundaries.to_render(c, 70, 1)] == [85]


def test_best_moment_is_rendered_even_below_threshold():
    c = Candidates(prompt_version="v", model="m", candidates=[cand(1, 40, 0), cand(2, 55, 100)])
    assert [x.score for x in boundaries.to_render(c, 70, 10)] == [55]


def test_fallback_picks_are_all_rendered():
    c = Candidates(prompt_version="v", model="m", fallback_used=True,
                   candidates=[cand(1, 0, 0), cand(2, 0, 100), cand(3, 0, 200)])
    assert len(boundaries.to_render(c, 70, 10)) == 3


def test_overview_page():
    moments = [cand(1, 40, 0), cand(2, 85, 300), cand(3, 72, 500)]
    page = overview.render_html("My <Video>", 600, moments, {"cand_02": "01_x.mp4"},
                                [HeatPoint(start=0, end=6, value=0.2), HeatPoint(start=300, end=306, value=1.0)],
                                70, "en")
    assert "My &lt;Video&gt;" in page and "Moment 1 &lt;b&gt;" in page and "weil &amp; so" in page
    assert 'src="01_x.mp4"' in page and page.count("nicht gerendert") == 2
    assert 'href="#cand_02"' in page and "left:50.00%" in page
    assert "<polygon" in page and "3 Momente gefunden, 2 mit Score ab 70" in page
