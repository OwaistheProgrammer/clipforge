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
