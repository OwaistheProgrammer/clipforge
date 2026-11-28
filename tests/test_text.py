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
