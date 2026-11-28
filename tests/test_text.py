"""Joining words for languages without spaces, and the language vote."""

import numpy as np

from clipforge.models import Word
from clipforge.stages import captions
from clipforge.stages.transcribe import SR, language_windows, vote_language
from clipforge.text import join_words, width


def test_join_latin_words_with_spaces():
    assert join_words(["Hello", "world."]) == "Hello world."


def test_hyphen_parts_stick_to_the_word_before():
    assert join_words(["Stand", "-up", "-Philosophie", "mache,"]) == "Stand-up-Philosophie mache,"
    assert join_words(["Fernseh", "-", "und", "Radiosendungen."]) == "Fernseh- und Radiosendungen."


def test_join_chinese_and_japanese_without_spaces():
    assert join_words(["我", "喜欢", "你", "。"]) == "我喜欢你。"
    assert join_words(["今日", "は", "いい", "天気"]) == "今日はいい天気"


def test_mixed_text_keeps_space_next_to_latin():
    assert join_words(["我", "用", "Python", "写", "代码"]) == "我用 Python 写代码"


def test_display_text_is_joined_by_word_rules():
    assert join_words(["你", "好"], ["{\\c&H00FFFF&}你{\\r}", "好"]) == "{\\c&H00FFFF&}你{\\r}好"


def test_width_counts_cjk_double():
    assert width("abc") == 3 and width("你好") == 4


def test_caption_lines_break_on_cjk_width_and_full_stop():
    words = [Word(w=c, start=i * 0.3, end=i * 0.3 + 0.25) for i, c in enumerate("今天天气很好。我们走吧")]
    lines = captions.group_lines(words, per_line=20, max_chars=8, gap_s=1.0)
    assert [join_words([w.w for w in ln]) for ln in lines] == ["今天天气", "很好。", "我们走吧"]


def test_script_of_lines():
    from clipforge.text import script_of

    assert script_of("HELLO WORLD") is None
    assert script_of("ÇA VA? ĐƯỢC") is None
    assert script_of("Привет мир") == "cyrillic"
    assert script_of("今日はいい天気") == "jp"
    assert script_of("天気", language="ja") == "jp"
    assert script_of("我喜欢你") == "sc"
    assert script_of("我喜歡你", chinese="tc") == "tc"
    assert script_of("안녕하세요") == "kr"
    assert script_of("สวัสดีครับ") == "thai"
    assert script_of("مرحبا بك") == "arabic"
    assert script_of("नमस्ते OK") == "devanagari"


def test_line_font_and_highlight_keep_the_font():
    style = {**captions.load_style("default"), "script_fonts": {"sc": "Noto Sans SC Black"}}
    words = [Word(w="我", start=0.0, end=0.3), Word(w="喜欢", start=0.3, end=0.6), Word(w="你", start=0.6, end=0.9)]
    ass = captions.build_ass(words, style, 1080, 1920, 2.0, language="zh")
    lines = [x for x in ass.splitlines() if x.startswith("Dialogue")]
    assert lines and all("{\\fnNoto Sans SC Black}" in x for x in lines)
    assert "\\r}" not in ass                                   # \r would reset the font to Anton
    assert lines[0].endswith("{\\fnNoto Sans SC Black}{\\c&H0035E1FF}我{\\c&H00FFFFFF}喜欢你")
    latin = captions.build_ass([Word(w="Hi", start=0, end=0.5)], style, 1080, 1920, 1.0)
    assert "\\fn" not in latin


def test_vote_language_majority_and_tie():
    assert vote_language(["en", "de", "de", None, "de"]) == "de"
    assert vote_language(["en", "de"]) == "en"
    assert vote_language([None, None]) is None


def test_language_windows_spread_and_inside():
    audio = np.zeros(SR * 600, dtype=np.float32)
    wins = language_windows(audio, 5)
    assert len(wins) == 5
    assert all(0 <= a < b <= len(audio) and b - a == 30 * SR for a, b in wins)
    assert wins[0][0] >= 0.1 * len(audio) - 1 and wins[-1][1] <= 0.95 * len(audio)
    assert language_windows(np.zeros(SR * 10, dtype=np.float32), 5) == [(0, SR * 10)]
