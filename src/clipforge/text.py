"""Joining Whisper words into text. Chinese, Japanese, Thai, Lao, Khmer and Burmese are written
without spaces between words, so no space is put between two such words (mixed text works too)."""

from __future__ import annotations

import unicodedata

_NO_SPACE_RANGES = (
    (0x0E00, 0x0EFF),    # Thai, Lao
    (0x1000, 0x109F),    # Burmese
    (0x1780, 0x17FF),    # Khmer
    (0x2E80, 0x9FFF),    # CJK radicals, punctuation, kana, CJK unified ideographs
    (0xF900, 0xFAFF),    # CJK compatibility ideographs
    (0xFF00, 0xFFEF),    # full-width forms
    (0x20000, 0x2FA1F),  # CJK extensions
)
SENT_END = (".", "!", "?", "…", "。", "！", "？")


def _no_space(ch: str) -> bool:
    o = ord(ch)
    return any(a <= o <= b for a, b in _NO_SPACE_RANGES)


def separator(left: str, right: str) -> str:
    """'' between two words of a script without spaces, else ' '."""
    if not left or not right:
        return ""
    if _no_space(left[-1]) and _no_space(right[0]):
        return ""
    if right[0] in "。！？、，：；」』）":   # full-width punctuation sticks to the word before
        return ""
    if right[0] == "-":                  # Whisper splits "Stand-up" into "Stand" + "-up", "Fernseh- und" into "Fernseh" + "-"
        return ""
    return " "


def join_words(words: list[str], display: list[str] | None = None) -> str:
    """Join words; display (same length) is what is written, words decide the spacing."""
    shown = display if display is not None else words
    out = ""
    for i, (w, d) in enumerate(zip(words, shown)):
        out += (separator(words[i - 1], w) if i else "") + d
    return out


def width(text: str) -> int:
    """Display width: full-width (CJK) characters count 2."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
