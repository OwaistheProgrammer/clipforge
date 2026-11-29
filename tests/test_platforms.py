"""M11 platform presets: formats from platforms, strictest safe zone, captions and label inside it."""

import re

import pytest

from clipforge import options, platforms
from clipforge.config import load_settings
from clipforge.stages import captions
from clipforge.models import Word

TOML = '''
[tiktok]
label = "TikTok"
format = "9x16"
max_s = 600
min_s = 3
max_mb = 1
safe_top = 0.10
safe_bottom = 0.30
safe_left = 0.05
safe_right = 0.15

[shorts]
label = "YouTube Shorts"
format = "9x16"
max_s = 180
safe_top = 0.12
safe_bottom = 0.20
safe_left = 0.0
safe_right = 0.10

[feed]
label = "Instagram Feed"
format = "4x5"
max_s = 60
safe_top = 0.0
safe_bottom = 0.0
safe_left = 0.0
safe_right = 0.0
'''


@pytest.fixture()
def presets(tmp_path, monkeypatch):
    f = tmp_path / "platforms.toml"
    f.write_text(TOML, encoding="utf-8")
    monkeypatch.setattr(platforms, "PLATFORMS_FILE", f)


def test_real_config_is_valid():
    """config/platforms.toml: every preset names a known format and sane values."""
    known = platforms.load()
    sizes = load_settings(None).pipeline["format_sizes"]
    assert known, "config/platforms.toml is empty"
    for name, p in known.items():
        assert p["format"] in sizes, name
        assert p.get("label") and p.get("source", "").startswith("http"), name
        for side in platforms.SIDES:
            assert 0 <= p.get(f"safe_{side}", 0) < 0.5, (name, side)
        assert p.get("max_s", 1) > 0


def test_formats_and_strictest_zone(presets):
    s = options.apply(load_settings(None), {"platforms": "tiktok,shorts,feed"})
    p = s.pipeline
    assert p["output"]["formats"] == ["9x16", "4x5"] and p["output"]["platforms"] == ["tiktok", "shorts", "feed"]
    z = platforms.safe_zone(p, "9x16")
    assert (z["top"], z["bottom"], z["left"], z["right"]) == (0.12, 0.30, 0.05, 0.15)
    assert platforms.limits(p, "9x16") == (0.14, 0.70)        # [captions] safe_top 0.14 is stricter at the top
    assert platforms.safe_zone(p, "1x1") is None
    with pytest.raises(ValueError):
        options.apply(load_settings(None), {"platforms": ["myspace"]})


def test_formats_given_and_platforms(presets):
    p = options.apply(load_settings(None), {"formats": "1x1", "platforms": ["tiktok"]}).pipeline
    assert p["output"]["formats"] == ["9x16", "1x1"]      # platform formats first: quality checks use it


def test_no_platform_keeps_old_limits():
    p = load_settings(None).pipeline
    assert platforms.safe_zone(p, "9x16") is None and platforms.limits(p, "9x16") == (0.14, 0.80)


def test_checks_for(presets):
    p = options.apply(load_settings(None), {"platforms": ["tiktok", "shorts"]}).pipeline
    assert platforms.checks_for(p, "9x16", 30, 1000) == []
    issues = platforms.checks_for(p, "9x16", 200, 2 * 1024 * 1024)
    assert any("Shorts" in i and "180" in i for i in issues) and any("TikTok" in i and "MB" in i for i in issues)


def test_captions_label_and_margins_inside_zone():
    zone = {"top": 0.12, "bottom": 0.30, "left": 0.05, "right": 0.15, "platforms": ["X"]}
    style = captions.load_style("default")
    words = [Word(w=f"wort{i}", start=i * 0.4, end=i * 0.4 + 0.3) for i in range(10)]
    ass = captions.build_ass(words, style, 1080, 1920, 5.0, 0.6, "de", "Teil 1/2", "Ein Titel", set(), None, zone)
    default = re.search(r"^Style: Default,.*$", ass, re.M).group(0).split(",")
    margin_l, margin_r = int(default[-4]), int(default[-3])
    assert margin_l >= 0.05 * 1080 and margin_r >= 0.15 * 1080
    part = re.search(r"^Style: Part,.*$", ass, re.M).group(0).split(",")
    assert int(part[-2]) >= 0.12 * 1920           # label starts below the covered top
    # without a zone: exactly as before
    old = captions.build_ass(words, style, 1080, 1920, 5.0, 0.6, "de", "Teil 1/2", "Ein Titel", set(), None)
    assert old == captions.build_ass(words, style, 1080, 1920, 5.0, 0.6, "de", "Teil 1/2", "Ein Titel", set())
    assert re.search(r"^Style: Part,.*$", old, re.M).group(0).split(",")[-2] == str(round(0.06 * 1920))


def test_safe_center():
    assert captions.safe_center(0.68, (0.14, 0.65), 0.04) == 0.61
    assert captions.safe_center(0.50, (0.14, 0.65), 0.04) == 0.50


def test_hook_lines_narrower_in_zone():
    style = captions.load_style("default")
    title = "Das ist ein ziemlich langer Titel fuer den Hook oben im Bild"
    wide = captions.top_layout(style, 1080, 1920, 10.0, None, title)["hook_lines"]
    zone = {"top": 0.15, "bottom": 0.35, "left": 0.111, "right": 0.178, "platforms": ["X"]}
    narrow = captions.top_layout(style, 1080, 1920, 10.0, None, title, zone)["hook_lines"]
    assert max(map(len, narrow)) < max(map(len, wide)) and len(narrow) >= len(wide)


def test_stored_unknown_platform_dropped(presets, tmp_path):
    import json

    class J:
        def path(self, n):
            return tmp_path / n
    (tmp_path / "options.json").write_text(json.dumps({"platforms": ["tiktok", "myspace"]}), encoding="utf-8")
    assert options.load(J()) == {"platforms": ["tiktok"]}
    assert platforms.names([1, " TikTok "]) == ["1", "tiktok"]
