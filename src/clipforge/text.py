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


_SCRIPT_RANGES = (  # (first, last, script); Han is resolved by language/kana below
    (0x0370, 0x03FF, "greek"), (0x1F00, 0x1FFF, "greek"),
    (0x0400, 0x052F, "cyrillic"), (0x0530, 0x058F, "armenian"),
    (0x0590, 0x05FF, "hebrew"), (0x0600, 0x06FF, "arabic"), (0x0750, 0x077F, "arabic"), (0xFB50, 0xFEFF, "arabic"),
    (0x0900, 0x097F, "devanagari"), (0x0980, 0x09FF, "bengali"), (0x0A00, 0x0A7F, "gurmukhi"),
    (0x0A80, 0x0AFF, "gujarati"), (0x0B80, 0x0BFF, "tamil"), (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"), (0x0D00, 0x0D7F, "malayalam"), (0x0D80, 0x0DFF, "sinhala"),
    (0x0E00, 0x0E7F, "thai"), (0x0E80, 0x0EFF, "lao"), (0x1000, 0x109F, "myanmar"),
    (0x10A0, 0x10FF, "georgian"), (0x1200, 0x139F, "ethiopic"), (0x1780, 0x17FF, "khmer"),
    (0x3040, 0x30FF, "kana"), (0x31F0, 0x31FF, "kana"), (0xFF66, 0xFF9F, "kana"),
    (0x1100, 0x11FF, "hangul"), (0x3130, 0x318F, "hangul"), (0xAC00, 0xD7AF, "hangul"),
    (0x3400, 0x4DBF, "han"), (0x4E00, 0x9FFF, "han"), (0xF900, 0xFAFF, "han"), (0x20000, 0x2FA1F, "han"),
)


def _script_char(ch: str) -> str | None:
    o = ord(ch)
    for a, b, s in _SCRIPT_RANGES:
        if a <= o <= b:
            return s
    return None


def script_of(text: str, language: str | None = None, chinese: str = "sc") -> str | None:
    """Main non-Latin script of a caption line (a key of config/fonts.toml), None for Latin text.
    Japanese = kana or language ja, Korean = hangul or language ko, other Han = Chinese."""
    counts: dict[str, int] = {}
    for ch in text:
        s = _script_char(ch)
        if s:
            counts[s] = counts.get(s, 0) + 1
    if not counts:
        return None
    if counts.get("kana") or (language == "ja" and counts.get("han")):
        return "jp"
    if counts.get("hangul") or (language == "ko" and counts.get("han")):
        return "kr"
    if counts.get("han"):
        return chinese
    return max(counts, key=counts.get)


def width(text: str) -> int:
    """Display width: full-width (CJK) characters count 2."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
