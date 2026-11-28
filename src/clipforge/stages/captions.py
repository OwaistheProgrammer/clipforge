"""Captions: word-by-word ASS (current word highlighted) and plain SRT.

Times inside ASS/SRT are clip-relative (0 = clip start). Style comes from styles/<name>.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..config import FONTS_DIR, STYLES_DIR
from .. import fonts
from ..models import Plan, PlannedClip, Reframe, Transcript, Word
from ..text import SENT_END, join_words, script_of, width

VERSION = "6"


def load_style(name: str) -> dict:
    style = json.loads((STYLES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    style["font_available"] = (FONTS_DIR / style["font_file"]).exists()
    if not style["font_available"]:
        style["font"] = style["fallback_font"]
    style["script_fonts"] = {s: n for s, (_, n) in fonts.available().items()}
    style["chinese"] = fonts.config().get("chinese", "sc")
    return style


def line_font(text: str, style: dict, language: str | None) -> str | None:
    """Font name for a caption line in a script the style font does not cover (None = style font)."""
    script = script_of(text, language, style.get("chinese", "sc"))
    return style.get("script_fonts", {}).get(script) if script else None


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def clip_words(transcript: Transcript, start: float, end: float) -> list[Word]:
    """Words inside the clip, shifted to clip-relative time and clamped to the clip."""
    out = []
    for s in transcript.segments:
        for w in s.words:
            if w.end <= start or w.start >= end:
                continue
            out.append(Word(w=w.w, start=max(0.0, w.start - start), end=min(end, w.end) - start, p=w.p))
    return out


def group_lines(words: list[Word], per_line: int, max_chars: int, gap_s: float) -> list[list[Word]]:
    lines, cur = [], []
    for w in words:
        too_long = cur and (len(cur) >= per_line or width(join_words([x.w for x in cur + [w]])) > max_chars)
        gap = cur and w.start - cur[-1].end > gap_s
        if too_long or gap:
            lines.append(cur)
            cur = []
        cur.append(w)
        if w.w.endswith(SENT_END):
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    return lines


def margin_for_center(center_y: float, out_h: int, font_size: int) -> int:
    """Bottom margin (alignment 2) so one caption line is centred at center_y (0-1 of the output height)."""
    return max(0, int(round(out_h * (1 - center_y) - font_size / 2)))


def scaled_style(style: dict, out_w: int, out_h: int, center_y: float | None) -> dict:
    """Adapt a style made for 1080x1920 to any output size and caption position."""
    k = min(out_w, out_h) / 1080
    s = {**style,
         "font_size": round(style["font_size"] * k), "outline": max(1, round(style["outline"] * k)),
         "shadow": round(style["shadow"] * k), "margin_h": round(style["margin_h"] * k),
         "max_line_chars": int(style["max_line_chars"] * min(max(out_w / 1080, 1.0), 2.0)),
         "alignment": 2}
    s["margin_v"] = margin_for_center(style.get("position_y", 0.68) if center_y is None else center_y,
                                      out_h, s["font_size"])
    return s


def part_style(style: dict, pl: dict, out_w: int, out_h: int) -> str:
    """ASS style for the "Part 1/3" label: outlined text, or text on a dark box when pl["box"] is set."""
    k = min(out_w, out_h) / 1080
    if pl.get("box"):   # BorderStyle 3: the outline colour fills a box, the outline width is the padding
        border, edge = 3, ass_color(pl["box"], pl.get("box_alpha", 80))
        width = round(pl.get("box_pad", 14) * k)
    else:
        border, edge = 1, ass_color(style["outline_color"])
        width = round(pl["outline"] * k)
    return (f"Style: Part,{style['font']},{round(pl['font_size'] * k)},{ass_color(pl['color'])},"
            f"{ass_color(pl['color'])},{edge},{ass_color('#000000', 128)},0,0,0,0,100,100,{pl.get('spacing', 0)},0,"
            f"{border},{width},0,8,{style['margin_h']},{style['margin_h']},{round(pl['position_y'] * out_h)},1")


def build_ass(words: list[Word], style: dict, out_w: int, out_h: int, clip_len: float,
              center_y: float | None = None, language: str | None = None, label: str | None = None) -> str:
    """label: e.g. "Part 1/3", shown at the top for the whole clip (style "part_label")."""
    pl = style.get("part_label") if label else None
    style = scaled_style(style, out_w, out_h, center_y)
    up = (lambda s: s.upper()) if style.get("uppercase") else (lambda s: s)
    hi = ass_color(style["highlight"])
    base = ass_color(style["primary"])
    header = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {out_w}", f"PlayResY: {out_h}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{style['font']},{style['font_size']},{ass_color(style['primary'])},{hi},"
        f"{ass_color(style['outline_color'])},{ass_color('#000000', 128)},0,0,0,0,100,100,0,0,1,"
        f"{style['outline']},{style['shadow']},{style['alignment']},{style['margin_h']},{style['margin_h']},"
        f"{style['margin_v']},1",
        *([part_style(style, pl, out_w, out_h)] if pl else []),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    if pl:
        text = ass_escape(up(label))
        fn = line_font(label, style, language)
        events.append(f"Dialogue: 1,{ass_time(0)},{ass_time(clip_len)},Part,,0,0,0,,"
                      f"{('{' + chr(92) + 'fn' + fn + '}') if fn else ''}{text}")
    for line in group_lines(words, style["words_per_line"], style["max_line_chars"], style["break_gap_s"]):
        fn = line_font(join_words([x.w for x in line]), style, language)
        font_tag = f"{{\\fn{fn}}}" if fn else ""
        for i, w in enumerate(line):
            t0 = w.start
            # show until the next word starts (no flicker), the last word until its end
            t1 = line[i + 1].start if i + 1 < len(line) else w.end
            t1 = min(max(t1, t0 + 0.05), clip_len)
            parts = []
            for j, x in enumerate(line):
                txt = ass_escape(up(x.w))
                parts.append(f"{{\\c{hi}}}{txt}{{\\c{base}}}" if j == i else txt)
            text = font_tag + join_words([x.w for x in line], parts)
            events.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Default,,0,0,0,,{text}")
    return "\n".join(header + events) + "\n"


def build_srt(words: list[Word], style: dict) -> str:
    out = []
    lines = group_lines(words, style["words_per_line"] * 2, style["max_line_chars"] * 2, style["break_gap_s"])
    for i, line in enumerate(lines, 1):
        out += [str(i), f"{srt_time(line[0].start)} --> {srt_time(line[-1].end)}", join_words([w.w for w in line]), ""]
    return "\n".join(out)


def part_label(pipeline: dict, language: str | None, clip: PlannedClip) -> str | None:
    """"Part 2/3" in the transcript language for parts of a story, None for normal clips."""
    if not clip.part or not clip.parts:
        return None
    labels = pipeline.get("series", {}).get("labels", {})
    tmpl = labels.get((language or "").lower(), labels.get("default", "Part {part}/{parts}"))
    return tmpl.format(part=clip.part, parts=clip.parts)


def run(job, clip: PlannedClip, pipeline: dict) -> dict:
    tr = job.load_model("transcript.json", Transcript)
    formats = job.load_model(f"clips/{clip.clip_id}/reframe.json", Reframe).formats
    style = load_style(pipeline["output"]["style"])
    words = clip_words(tr, clip.start, clip.end)
    burn = pipeline["output"].get("captions", True)
    folder = job.path(f"clips/{clip.clip_id}")
    folder.mkdir(parents=True, exist_ok=True)
    clip_len = clip.end - clip.start
    label = part_label(pipeline, tr.language, clip)
    outputs = [f"clips/{clip.clip_id}/captions.srt"]
    for name, fp in formats.items():
        (folder / f"captions_{name}.ass").write_text(
            build_ass(words if burn else [], style, fp.out_w, fp.out_h, clip_len, fp.caption_center_y, tr.language, label),
            encoding="utf-8")
        outputs.append(f"clips/{clip.clip_id}/captions_{name}.ass")
    (folder / "captions.srt").write_text(build_srt(words, style), encoding="utf-8")
    warn = [] if style["font_available"] else [f"font file {style['font_file']} missing, using {style['font']}"]
    return {"outputs": outputs, "warnings": warn}


def ensure_job_fonts(job, style_name: str) -> Path | None:
    """Copy the style font and the script fonts this transcript needs into <job>/fonts,
    so FFmpeg can use a short relative fontsdir."""
    import shutil

    style = load_style(style_name)
    files = [FONTS_DIR / style["font_file"]] if style["font_available"] else []
    if job.path("transcript.json").exists():
        tr = job.load_model("transcript.json", Transcript)
        have = fonts.available()
        # per segment and per word: caption lines can cross segment borders, so any script that a
        # line may get must be here (script_of on a line always returns one of these)
        scripts = {script_of(s.text, tr.language, style["chinese"]) for s in tr.segments}
        scripts |= {script_of(w.w, tr.language, style["chinese"]) for s in tr.segments for w in s.words}
        files += [have[s][0] for s in scripts if s in have]
    if not files:
        return None
    dst = job.path("fonts")
    dst.mkdir(exist_ok=True)
    for src in files:
        if not (dst / src.name).exists():
            shutil.copy2(src, dst / src.name)
    return dst


__all__ = ["run", "build_ass", "build_srt", "clip_words", "group_lines", "srt_time", "ass_time", "Plan"]
