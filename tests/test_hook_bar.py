"""Hook looks (box/card/impact) and the progress bar in the ASS file."""

from clipforge.config import load_settings
from clipforge.models import Word
from clipforge.stages import captions


def cfg(tmp_path, **kw):
    s = load_settings("fast", tmp_path)
    s.pipeline["captions"].update(kw)
    return s.pipeline


def test_hook_style_presets(tmp_path):
    p = cfg(tmp_path)
    base = captions.style_for(p)
    assert base["hook"]["box"] == "#000000"                       # box: the style's own look
    card = captions.style_for(cfg(tmp_path, hook_style="card"))
    assert card["hook"]["box"] == "#FFFFFF" and card["hook"]["color"] == "#111111"
    imp = captions.style_for(cfg(tmp_path, hook_style="impact"))
    assert imp["hook"]["box"] == "" and imp["hook"]["color"] == base["highlight"]
    assert imp["hook"]["duration_s"] == base["hook"]["duration_s"]  # untouched keys stay
    assert captions.style_for(cfg(tmp_path, hook_style="nope"))["hook"] == base["hook"]


def test_impact_hook_pops_in(tmp_path):
    style = captions.style_for(cfg(tmp_path, hook_style="impact"))
    ass = captions.build_ass([], style, 1080, 1920, 20.0, hook="Das ist der Hook")
    line = next(x for x in ass.splitlines() if ",Hook," in x and x.startswith("Dialogue"))
    assert "\\fscx60\\fscy60\\t(0,220,\\fscx100\\fscy100)" in line
    hook_style = next(x for x in ass.splitlines() if x.startswith("Style: Hook"))
    assert ",1,8,0,8," in hook_style or ",1," in hook_style      # outlined text, not a box


def test_progress_bar(tmp_path):
    words = [Word(w="hallo", start=0.5, end=1.0)]
    style = captions.style_for(cfg(tmp_path))
    off = captions.build_ass(words, style, 1080, 1920, 12.0, bar=cfg(tmp_path)["captions"])
    assert "Style: Bar" not in off and ",Bar," not in off
    on = cfg(tmp_path, progress_bar=True)["captions"]
    ass = captions.build_ass(words, style, 1080, 1920, 12.0, bar=on)
    bars = [x for x in ass.splitlines() if ",Bar," in x]
    assert len(bars) == 2 and "Style: Bar" in ass
    assert "\\t(0,12000,\\fscx100)" in bars[1] and "\\fscx0" in bars[1]
    h = round(1920 * 0.008)
    assert f"\\pos(0,{1920 - h})" in bars[1]                       # bottom edge without a platform
    zoned = captions.build_ass(words, style, 1080, 1920, 12.0, zone={"bottom": 0.2, "top": 0.1}, bar=on)
    assert f"\\pos(0,{1920 - h - 384})" in zoned                   # above the covered bottom
    top = captions.progress_bar({**on, "bar_position": "top", "bar_back": False}, 1080, 1920, 5.0,
                                {"top": 0.1}, "#FFE135")
    assert len(top) == 1 and "\\pos(0,192)" in top[0]


def test_options(tmp_path):
    from clipforge import options
    s = options.apply(load_settings("fast", tmp_path), {"hook_style": "card", "progress_bar": "on"})
    assert s.pipeline["captions"]["hook_style"] == "card" and s.pipeline["captions"]["progress_bar"] is True
    import pytest
    with pytest.raises(ValueError):
        options.apply(load_settings("fast", tmp_path), {"hook_style": "wild"})
