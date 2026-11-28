"""M7: caption styles, hook title, keywords, pop."""

import re

import pytest

from clipforge.config import STYLES_DIR, load_settings
from clipforge.models import PlannedClip, Word
from clipforge.stages import captions


def words(text: str, step: float = 0.4) -> list[Word]:
    return [Word(w=w, start=i * step, end=i * step + step * 0.9) for i, w in enumerate(text.split())]


@pytest.mark.parametrize("name", sorted(p.stem for p in STYLES_DIR.glob("*.json")))
def test_every_style_builds(name):
    style = captions.load_style(name)
    ws = words("Wir haben 2016 die Europameisterschaft gewonnen und das war unglaublich schön")
    kws = captions.pick_keywords(ws, "Europameisterschaft 2016", style.get("keywords"), "de")
    ass = captions.build_ass(ws, style, 1080, 1920, 10.0, language="de", label="Teil 1/2", hook="Der Titel", keywords=kws)
    assert "Style: Default," in ass and "Style: Hook," in ass and "Style: Part," in ass
    assert ass.count("Dialogue: 0,") == len(ws)


def test_keywords_numbers_title_words_and_long_words():
    ws = words("Und dann kam 2016 die Europameisterschaft , das war ein Riesenerlebnis für alle")
    cfg = {"max_share": 0.3, "min_len": 8}
    picked = {ws[i].w for i in captions.pick_keywords(ws, "Die Europameisterschaft", cfg, "de")}
    assert {"2016", "Europameisterschaft", "Riesenerlebnis"} <= picked
    assert captions.pick_keywords(ws, "x", None) == set()                  # style without keywords
    few = captions.pick_keywords(ws, "x", {"max_share": 0.1, "min_len": 8}, "de")
    assert len(few) == 1                                                  # budget: 10 % of 13 words


def test_keywords_never_two_in_a_row():
    ws = words("Weltmeisterschaft Europameisterschaft Bundesligasaison")
    picked = captions.pick_keywords(ws, "", {"max_share": 1.0, "min_len": 8}, "de")
    assert picked == {1}                                   # the longest wins, its neighbours stay plain


def test_keyword_colour_and_active_word_win():
    style = captions.load_style("default")
    ws = words("so riesiges Tor")
    ass = captions.build_ass(ws, style, 1080, 1920, 5.0, keywords={1})
    kw = captions.ass_color(style["keywords"]["color"])
    hi = captions.ass_color(style["highlight"])
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")]
    assert kw in lines[0] and kw in lines[2]          # keyword coloured while another word is spoken
    assert kw not in lines[1] and hi in lines[1]      # while it is spoken it gets the highlight colour


def test_pop_scales_only_the_current_word():
    ass = captions.build_ass(words("one two"), captions.load_style("pop"), 1080, 1920, 5.0)
    line = [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")][0]
    assert "\\fscx118\\fscy118}ONE{" in line and "\\fscx100\\fscy100}" in line


def test_hook_is_short_wrapped_and_below_the_label():
    style = captions.load_style("default")
    long_title = "Das ist ein sehr langer Titel, der viel zu lang ist für zwei Zeilen am Anfang vom Clip"
    ass = captions.build_ass([], style, 1080, 1920, 20.0, label="Teil 1/2", hook=long_title)
    hook = [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 2,")][0]
    assert hook.startswith("Dialogue: 2,0:00:00.00,0:00:03.00,Hook,") and "\\fad(" in hook
    text = re.sub(r"\{[^}]*\}", "", hook.split(",,", 1)[1].split(",", 4)[-1])
    assert text.endswith("…") and all(len(x) <= 24 for x in text.split("\\N"))
    top = {ln.split(",")[0].split(": ")[1]: int(ln.split(",")[-2]) for ln in ass.splitlines()
           if ln.startswith("Style: Part,") or ln.startswith("Style: Hook,")}
    assert top["Hook"] > top["Part"] + 84


def test_hook_switch():
    p = load_settings("fast").pipeline
    clip = PlannedClip(clip_id="c01", candidate_id="cand_01", start=0, end=20, title=" Ein Titel ", reason="r", score=80)
    assert captions.hook_text(p, clip) == "Ein Titel"
    p["output"]["hook"] = False
    assert captions.hook_text(p, clip) is None


def test_box_style_uses_border_style_3():
    ass = captions.build_ass(words("hallo"), captions.load_style("clean"), 1080, 1920, 5.0)
    default = [ln for ln in ass.splitlines() if ln.startswith("Style: Default,")][0].split(",")
    assert default[15] == "3"                         # BorderStyle


def test_caption_moves_below_a_face_and_stays_in_the_safe_zone():
    face = [(t / 5, 0.30, 0.70) for t in range(50)]               # big face from 30 % to 70 % of the height
    c = captions.caption_centres([(0.0, 2.0), (5.0, 6.0)], face, 0.68, 0.03, 0.14, 0.80)
    assert all(0.73 - 1e-9 <= x <= 0.77 for x in c)                # just below the chin, above the buttons
    assert captions.caption_centres([(0.0, 2.0)], [], 0.68, 0.03, 0.14, 0.80) == [0.68]   # no face: unchanged


def test_face_bands_follow_the_crop():
    from clipforge.models import Face, FaceSample, FormatPlan, Keyframe, Tracks
    tr = Tracks(sample_fps=5, analysis_height=720, dominant_track_id=0,
                samples=[FaceSample(t=100.0, faces=[Face(x=0.45, y=0.2, w=0.1, h=0.2, score=0.9, track_id=0),
                                                    Face(x=0.02, y=0.2, w=0.05, h=0.1, score=0.9, track_id=1)])])
    fp = FormatPlan(layout="face_center", out_w=1080, out_h=1920, crop_w=608, crop_h=1080,
                    keyframes=[Keyframe(t=0.0, cx=0.5, cy=0.5)])
    bands = captions.face_bands(tr, fp, 1920, 1080, 100.0, pad=0.0)
    assert len(bands) == 1                                          # the face at the left edge is cut away
    t, top, bottom = bands[0]
    assert t == 0.0 and abs(top - 0.2) < 1e-6 and abs(bottom - 0.42) < 1e-6
    assert captions.face_bands(tr, fp.model_copy(update={"layout": "blur"}), 1920, 1080, 100.0) == []


def test_moved_line_gets_its_own_margin():
    style = captions.load_style("default")
    ass = captions.build_ass(words("eins zwei drei vier"), style, 1080, 1920, 5.0, centres=[0.76, 0.68])
    ev = [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")]
    assert ev[0].split(",")[7] == str(captions.margin_for_center(0.76, 1920, 110)) and ev[-1].split(",")[7] == "0"


def test_face_filling_the_frame_keeps_eyes_and_mouth_free():
    big = [(1.0, 0.10, 0.95)]                    # extreme close-up: eyes ~0.31-0.52, mouth ~0.61-0.82
    c = captions.caption_centres([(0.5, 1.5)], big, 0.68, 0.03, 0.14, 0.80)[0]
    eyes, mouth = (0.10 + 0.25 * 0.85, 0.10 + 0.5 * 0.85), (0.10 + 0.6 * 0.85, 0.10 + 0.85 * 0.85)
    for a, b in (eyes, mouth):
        assert c + 0.03 <= a or c - 0.03 >= b


def test_lines_keep_away_from_hook_and_stay_steady():
    style = captions.load_style("default")
    top = captions.top_layout(style, 1080, 1920, 20.0, "Teil 1/2", "Ein Titel")
    (_, l_end, l_bottom), (_, h_end, h_bottom) = top["reserved"]
    assert l_end == 20.0 and h_bottom > l_bottom and 3.0 <= h_end <= 3.5
    face = [(t / 5, 0.45, 0.95) for t in range(100)]           # face fills the lower half: lines go up
    c = captions.caption_centres([(0.0, 1.0), (4.0, 5.0)], face, 0.68, 0.03, 0.14, 0.80,
                                 reserved=top["reserved"])
    assert c[0] - 0.03 >= h_bottom                             # below the hook while it shows
    assert c[1] - 0.03 >= l_bottom                             # later: only below the label
    steady = captions.caption_centres([(4.0, 5.0), (5.0, 6.0), (6.0, 7.0)], face, 0.68, 0.03, 0.14, 0.80)
    assert len(set(steady)) == 1
