"""Captions: word-by-word ASS (current word highlighted, keywords coloured, optional pop), a hook title at the
start, the "Part 1/3" label, and plain SRT.

Times inside ASS/SRT are clip-relative (0 = clip start). Style comes from styles/<name>.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..config import FONTS_DIR, STYLES_DIR  # noqa: F401  (cover.py imports FONTS_DIR from here)
from .. import fonts
from ..models import FormatPlan, Plan, PlannedClip, ProbeInfo, Reframe, Tracks, Transcript, Word
from ..text import SENT_END, join_words, script_of, width

VERSION = "13"


def load_style(name: str) -> dict:
    style = json.loads((STYLES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    style["font_available"] = (FONTS_DIR / style["font_file"]).exists()
    if not style["font_available"]:
        style["font"] = style["fallback_font"]
    style["script_fonts"] = {s: n for s, (_, n) in fonts.available().items()}
    style["chinese"] = fonts.config().get("chinese", "sc")
    return style


def style_for(pipeline: dict) -> dict:
    """The caption style of a run or clip: styles/<name>.json plus the editor's overrides (M13)
    and the hook look ([captions] hook_style: box = the style's own, card, impact)."""
    style = load_style(pipeline["output"]["style"])
    over = pipeline["output"].get("style_overrides") or {}
    for k, v in over.items():
        if k == "keywords_color":
            if style.get("keywords"):
                style["keywords"] = {**style["keywords"], "color": v}
        else:
            style[k] = v
    style = with_hook_style(style, pipeline.get("captions", {}))
    d = pipeline.get("depth", {})
    if d.get("mode", "off") in ("title", "both") and style.get("hook") and d.get("title_hook"):
        th = {k: (style["highlight"] if v == "highlight" else v) for k, v in d["title_hook"].items()}
        style = {**style, "hook": {**style["hook"], **th}}     # big title behind the person
    return style


def with_hook_style(style: dict, cc: dict) -> dict:
    """Hook look from [captions.hook_styles.<name>]; "highlight" as a colour means the style's highlight colour."""
    name = cc.get("hook_style", "box")
    preset = (cc.get("hook_styles") or {}).get(name)
    if not preset or not style.get("hook"):
        return style
    preset = {k: (style["highlight"] if v == "highlight" else v) for k, v in preset.items()}
    return {**style, "hook": {**style["hook"], **preset}}


def progress_bar(cc: dict, out_w: int, out_h: int, clip_len: float, zone: dict | None, color: str) -> list[str]:
    """[captions] progress_bar: a thin bar that fills from left to right over the clip (ASS drawing,
    so the editor preview shows it too). It sits at the bottom (or top) edge of the platform safe zone."""
    if not cc.get("progress_bar", False) or clip_len <= 0:
        return []
    h = max(2, round(out_h * cc.get("bar_height", 0.008)))
    top = cc.get("bar_position", "bottom") == "top"
    edge = (zone or {}).get("top" if top else "bottom", 0.0) if cc.get("bar_in_safe_zone", True) else 0.0
    y = round(edge * out_h) if top else out_h - h - round(edge * out_h)
    shape = f"m 0 0 l {out_w} 0 {out_w} {h} 0 {h}"
    col = ass_color(color if cc.get("bar_color", "highlight") == "highlight" else cc["bar_color"])
    ms = round(clip_len * 1000)
    back = (f"Dialogue: 3,{ass_time(0)},{ass_time(clip_len)},Bar,,0,0,0,,"
            f"{{\\an7\\pos(0,{y})\\1c{ass_color('#000000')}\\1a&H{cc.get('bar_back_alpha', 160):02X}&\\p1}}{shape}")
    fill = (f"Dialogue: 4,{ass_time(0)},{ass_time(clip_len)},Bar,,0,0,0,,"
            f"{{\\an7\\pos(0,{y})\\1c{col}\\fscx0\\t(0,{ms},\\fscx100)\\p1}}{shape}")
    return [back, fill] if cc.get("bar_back", True) else [fill]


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


def scaled_style(style: dict, out_w: int, out_h: int, center_y: float | None, zone: dict | None = None) -> dict:
    """Adapt a style made for 1080x1920 to any output size and caption position.
    zone: platform safe zone (covered share per side): the side margins keep text out of covered sides."""
    k = min(out_w, out_h) / 1080
    mh = round(style["margin_h"] * k)
    s = {**style,
         "font_size": round(style["font_size"] * k), "outline": max(1, round(style["outline"] * k)),
         "shadow": round(style["shadow"] * k), "margin_h": mh,
         "margin_l": max(mh, round((zone or {}).get("left", 0.0) * out_w) + round(16 * k) if zone else mh),
         "margin_r": max(mh, round((zone or {}).get("right", 0.0) * out_w) + round(16 * k) if zone else mh),
         "max_line_chars": int(style["max_line_chars"] * min(max(out_w / 1080, 1.0), 2.0)),
         "alignment": 2}
    if zone:     # fewer characters per line when the side margins grow
        usable = (out_w - s["margin_l"] - s["margin_r"]) / max(1, out_w - 2 * mh)
        s["max_line_chars"] = max(6, int(s["max_line_chars"] * min(1.0, usable)))
    s["margin_v"] = margin_for_center(style.get("position_y", 0.68) if center_y is None else center_y,
                                      out_h, s["font_size"])
    return s


def top_style(name: str, style: dict, cfg: dict, out_w: int, out_h: int, top_px: int) -> str:
    """ASS style for text at the top (part label, hook): outlined text, or text on a dark box when cfg["box"]."""
    k = min(out_w, out_h) / 1080
    if cfg.get("box"):   # BorderStyle 3: the outline colour fills a box, the outline width is the padding
        border, edge = 3, ass_color(cfg["box"], cfg.get("box_alpha", 80))
        width_px = round(cfg.get("box_pad", 14) * k)
    else:
        border, edge = 1, ass_color(style["outline_color"])
        width_px = round(cfg.get("outline", 5) * k)
    return (f"Style: {name},{cfg.get('font', style['font'])},{round(cfg['font_size'] * k)},{ass_color(cfg['color'])},"
            f"{ass_color(cfg['color'])},{edge},{ass_color('#000000', 128)},0,0,0,0,100,100,{cfg.get('spacing', 0)},0,"
            f"{border},{width_px},0,8,{style.get('margin_l', style['margin_h'])},"
            f"{style.get('margin_r', style['margin_h'])},{top_px},1")


def _pieces(word: str, max_chars: int) -> list[str]:
    """A "word" wider than a line (Chinese/Japanese text has no spaces): cut it by display width."""
    if width(word) <= max_chars:
        return [word]
    out, cur = [], ""
    for ch in word:
        if cur and width(cur + ch) > max_chars:
            out.append(cur)
            cur = ""
        cur += ch
    return out + ([cur] if cur else [])


def wrap_text(text: str, max_chars: int) -> list[str]:
    """Break a title into lines of at most about max_chars wide (WrapStyle 2 does not wrap by itself)."""
    lines, cur = [], []
    for w in [p for word in text.split() for p in _pieces(word, max_chars)]:
        if cur and width(" ".join(cur + [w])) > max_chars:
            lines.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines or [text]


def shorten(text: str, max_chars: int) -> str:
    """At most max_chars wide (full-width characters count 2), cut at a word when there are spaces."""
    text = " ".join(text.split())
    if width(text) <= max_chars:
        return text
    head = ""
    for ch in text:
        if width(head + ch) > max_chars:      # as before for Latin text: the cut keeps max_chars
            break
        head += ch
    cut = head.rsplit(" ", 1)[0] if " " in head.strip() else head
    return cut.rstrip(" ,.;:-") + "\u2026"


NO_SPACES = {"zh", "ja", "th", "lo", "km", "my"}
_NON_WORD = re.compile(r"[\W_]+", re.U)


def pick_keywords(words: list[Word], title: str | None, cfg: dict | None, language: str | None = None,
                  chosen: list[str] | None = None) -> set[int]:
    """Indexes of words worth a colour: words the packaging LLM chose, numbers, words from the clip title, long
    words. At most max_share of all words, never two in a row (so it stays a highlight)."""
    if not cfg or not words:
        return set()
    min_len = cfg.get("min_len", 8)
    in_title = {x for x in _NON_WORD.sub(" ", (title or "").lower()).split() if len(x) >= cfg.get("title_min_len", 4)}
    scores = []
    llm = {x.lower() for x in (chosen or [])}
    for i, w in enumerate(words):
        n = _NON_WORD.sub("", w.w.lower())
        s = 0
        if n and n in llm:
            s = 4
        elif any(c.isdigit() for c in n):
            s = 3
        elif n in in_title:
            s = 2
        elif (language or "") not in NO_SPACES and len(n) >= min_len:
            s = 1
        if s:
            scores.append((s, len(n), i))
    budget = int(len(words) * cfg.get("max_share", 0.12))
    picked: set[int] = set()
    for _, _, i in sorted(scores, reverse=True):
        if len(picked) >= budget:
            break
        if i - 1 not in picked and i + 1 not in picked:
            picked.add(i)
    return picked


def face_bands(tracks: Tracks, fp: FormatPlan, src_w: int, src_h: int, clip_start: float,
               pad: float = 0.03) -> list[tuple[float, float, float]]:
    """Faces in the finished picture as (clip time, top, bottom), 0-1 of the output height.
    Only for crop layouts (face_center / center): there the picture fills the whole output."""
    if fp.layout not in ("face_center", "center") or fp.panels:
        return []
    keys = fp.keyframes

    def crop_x(tc: float) -> float:   # left edge of the crop at clip time tc (as the render expression)
        from .reframe import crop_xy
        xs = [(k.t, crop_xy(fp, src_w, src_h, k)[0]) for k in keys]
        if tc <= xs[0][0]:
            return xs[0][1]
        for (t0, x0), (t1, x1) in zip(xs, xs[1:]):
            if tc < t1:
                return x0 + (x1 - x0) * (tc - t0) / (t1 - t0) if t1 > t0 else x1
        return xs[-1][1]

    from .reframe import crop_xy
    y0 = crop_xy(fp, src_w, src_h, keys[0])[1]
    out = []
    for s in tracks.samples:
        tc = s.t - clip_start
        x0 = crop_x(tc)
        for f in s.faces:
            cx = (f.x + f.w / 2) * src_w
            if not x0 <= cx <= x0 + fp.crop_w:
                continue    # outside the shown part
            top = ((f.y - pad) * src_h - y0) / fp.crop_h
            bottom = ((f.y + f.h * 1.1 + pad) * src_h - y0) / fp.crop_h   # a little below the chin
            if bottom > 0 and top < 1:
                out.append((tc, max(top, 0.0), min(bottom, 1.0)))
    return out


def top_layout(style: dict, out_w: int, out_h: int, clip_len: float, label: str | None,
               hook: str | None, zone: dict | None = None, cliff: tuple[str, str] | None = None,
               cliff_s: float = 2.5) -> dict:
    """Where the part label and the hook sit (pixels from the top) and which areas they take
    (reserved: list of (from, to, bottom 0-1)), so caption lines can keep away from them.
    zone: platform safe zone, label and hook start below its covered top."""
    pl = style.get("part_label") if label else None
    hk = style.get("hook") if hook else None
    k = min(out_w, out_h) / 1080
    up = (lambda s: s.upper()) if style.get("uppercase") else (lambda s: s)
    top_min = round(((zone or {}).get("top", 0.0) + 0.01) * out_h) if zone else 0
    label_top = max(round(pl["position_y"] * out_h), top_min) if pl else 0
    label_bottom = label_top + round((pl["font_size"] * 1.25 + 2 * pl.get("box_pad", 14)) * k) if pl else 0
    hook_top = max(round(hk["position_y"] * out_h), top_min) if hk else 0
    if pl and hk:   # hook below the label
        hook_top = max(hook_top, label_bottom + round(24 * k))
    def narrow(chars: int) -> int:     # bigger side margins (platform safe zone): fewer characters per line
        if not zone:
            return chars
        mh = style["margin_h"] * k
        side = max(mh, zone.get("left", 0.0) * out_w + 16 * k) + max(mh, zone.get("right", 0.0) * out_w + 16 * k)
        return max(8, int(chars * min(1.0, (out_w - side) / max(1.0, out_w - 2 * mh))))
    line_chars = narrow(hk.get("line_chars", 22)) if hk else 22
    hook_lines = wrap_text(up(shorten(hook, hk.get("max_chars", 60))), line_chars) if hk else []
    hook_end = min(hk.get("duration_s", 3.0), clip_len) if hk else 0.0
    hook_bottom = hook_top + round((hk["font_size"] * 1.25 * len(hook_lines) + 2 * hk.get("box_pad", 14)) * k) if hk else 0
    reserved = []
    if pl:
        reserved.append((0.0, clip_len, label_bottom / out_h))
    if hk:
        reserved.append((0.0, hook_end + hk.get("fade_out_ms", 250) / 1000, hook_bottom / out_h))
    # cliffhanger card (M12): where the hook was, for the last seconds; style "cliffhanger", else the hook style
    cf = (style.get("cliffhanger") or style.get("hook") or {}) if cliff else None
    cliff_lines, cliff_top, cliff_start = [], 0, clip_len
    if cf:
        cliff_top = max(round(cf.get("position_y", 0.12) * out_h), top_min)
        if pl:
            cliff_top = max(cliff_top, label_bottom + round(24 * k))
        cliff_lines = (wrap_text(up(shorten(cliff[0], cf.get("max_chars", 60))), narrow(cf.get("line_chars", 22)))
                       if cliff[0].strip() else [])
        # never on top of the hook (same place): after it, and only when at least 1 s is left
        after_hook = hook_end + hk.get("fade_out_ms", 250) / 1000 if hk else 0.0
        cliff_start = max(0.0, clip_len - cliff_s, after_hook)
        if clip_len - cliff_start < 1.0:
            cf = None
    if cf:
        n = len(cliff_lines) + (0.8 if cliff[1].strip() else 0)      # the next-part line is smaller
        cliff_bottom = cliff_top + round((cf["font_size"] * 1.25 * n + 2 * cf.get("box_pad", 14)) * k)
        reserved.append((cliff_start, clip_len, cliff_bottom / out_h))
    return {"label": pl, "hook": hk, "label_top": label_top, "hook_top": hook_top, "hook_lines": hook_lines,
            "hook_end": hook_end, "reserved": reserved, "cliff": cf, "cliff_top": cliff_top,
            "cliff_lines": cliff_lines, "cliff_start": cliff_start}


def caption_centres(lines: list[tuple[float, float]], bands: list[tuple[float, float, float]], default: float,
                    half: float, safe_top: float, safe_bottom: float, step: float = 0.01,
                    reserved: list[tuple[float, float, float]] | None = None, keep: float = 0.02) -> list[float]:
    """Centre height (0-1) for each caption line (start, end): the default when no face is there, else the
    nearest height inside the safe zone that covers the least face. reserved: (from, to, bottom) areas at the top
    (label, hook) a line must stay below while they show. keep: stay at the previous line's height when that
    covers at most this much more (calmer captions)."""
    out: list[float] = []
    for a, b in lines:
        top_limit = max([safe_top] + [bottom + 0.01 for r0, r1, bottom in (reserved or []) if a < r1 and b > r0])
        lo, hi = top_limit + half, safe_bottom - half
        options = [round(lo + i * step, 4) for i in range(int((hi - lo) / step) + 1)] if hi > lo else [default]
        near = [(top, bottom) for tc, top, bottom in bands if a - 0.25 <= tc <= b + 0.25]

        def covered(c: float) -> float:
            # eyes and mouth count three times: when a face fills the frame, rather cover forehead or chin
            total = 0.0
            for top, bottom in near:
                h = bottom - top
                for z0, z1, weight in ((0.0, 1.0, 1.0), (0.25, 0.5, 2.0), (0.6, 0.85, 2.0)):
                    total += weight * max(0.0, min(top + z1 * h, c + half) - max(top + z0 * h, c - half))
            return total

        if not near or covered(default) == 0:
            out.append(default)
            continue
        best = min(options, key=lambda c: (round(covered(c), 3), abs(c - default)))
        prev = out[-1] if out else None
        if prev is not None and prev != default and lo <= prev <= hi and covered(prev) <= covered(best) + keep:
            best = prev
        out.append(best)
    return out


def build_ass(words: list[Word], style: dict, out_w: int, out_h: int, clip_len: float,
              center_y: float | None = None, language: str | None = None, label: str | None = None,
              hook: str | None = None, keywords: set[int] | None = None,
              centres: list[float] | None = None, zone: dict | None = None,
              cliff: tuple[str, str] | None = None, cliff_s: float = 2.5, bar: dict | None = None) -> str:
    """label: e.g. "Part 1/3", shown at the top for the whole clip (style "part_label").
    cliff: (teaser line, next-part label) shown for the last cliff_s seconds (story parts, M12).
    hook: a title shown at the top for the first seconds (style "hook"). keywords: indexes into words.
    centres: per caption line, its centre height (0-1) when it must move away from a face.
    bar: [captions] settings with progress_bar on (thin bar filling over the clip)."""
    top = top_layout(style, out_w, out_h, clip_len, label, hook, zone, cliff, cliff_s)
    pl, hk, cf = top["label"], top["hook"], top["cliff"]
    keywords = keywords or set()
    kw = ass_color(style["keywords"]["color"]) if style.get("keywords") else None
    pop = style.get("pop_scale", 1.0)
    index = {id(w): i for i, w in enumerate(words)}
    style = scaled_style(style, out_w, out_h, center_y, zone)
    k = min(out_w, out_h) / 1080
    label_top, hook_top = top["label_top"], top["hook_top"]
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
        + (f"{ass_color(style['box'], style.get('box_alpha', 96))},{ass_color('#000000', 128)},0,0,0,0,100,100,0,0,3,"
           f"{round(style.get('box_pad', 16) * k)},0,"
           if style.get("box") else
           f"{ass_color(style['outline_color'])},{ass_color('#000000', 128)},0,0,0,0,100,100,0,0,1,"
           f"{style['outline']},{style['shadow']},")
        + f"{style['alignment']},{style['margin_l']},{style['margin_r']},{style['margin_v']},1",
        *([top_style("Part", style, pl, out_w, out_h, label_top)] if pl else []),
        *([top_style("Hook", style, hk, out_w, out_h, hook_top)] if hk else []),
        *([top_style("Cliff", style, cf, out_w, out_h, top["cliff_top"])] if cf else []),
        *(["Style: Bar,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1"]
          if bar and bar.get("progress_bar") else []),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    if pl:
        text = ass_escape(up(label))
        fn = line_font(label, style, language)
        events.append(f"Dialogue: 1,{ass_time(0)},{ass_time(clip_len)},Part,,0,0,0,,"
                      f"{('{' + chr(92) + 'fn' + fn + '}') if fn else ''}{text}")
    if hk:
        fn = line_font(hook, style, language)
        tags = f"\\fad({hk.get('fade_in_ms', 150)},{hk.get('fade_out_ms', 250)})" + (f"\\fn{fn}" if fn else "")
        if hk.get("pop_from"):     # impact: the hook jumps in from smaller (or bigger) to its size
            p0 = round(hk["pop_from"] * 100)
            tags += f"\\fscx{p0}\\fscy{p0}\\t(0,{hk.get('pop_ms', 220)},\\fscx100\\fscy100)"
        events.append(f"Dialogue: 2,{ass_time(0)},{ass_time(top['hook_end'])},Hook,,0,0,0,,"
                      "{" + tags + "}" + "\\N".join(ass_escape(x) for x in top["hook_lines"]))
    if cf:
        def font_tag(text: str) -> str:   # per line: teaser and next-part label may use other scripts
            return f"{{\\fn{line_font(text, style, language) or style['font']}}}"
        tags = f"\\fad({cf.get('fade_in_ms', 150)},0)"
        nxt = (font_tag(cliff[1]) + f"{{\\fs{round(cf['font_size'] * 0.8 * k)}\\c{ass_color(style['highlight'])}}}"
               f"{ass_escape(up(cliff[1]))}")
        body = "\\N".join([*(font_tag(x) + ass_escape(x) for x in top["cliff_lines"]),
                            *([nxt] if cliff[1].strip() else [])])
        events.append(f"Dialogue: 2,{ass_time(top['cliff_start'])},{ass_time(clip_len)},Cliff,,0,0,0,,"
                      "{" + tags + "}" + body)
    for n_line, line in enumerate(group_lines(words, style["words_per_line"], style["max_line_chars"],
                                              style["break_gap_s"])):
        mv = 0
        if centres and n_line < len(centres):
            mv = margin_for_center(centres[n_line], out_h, style["font_size"])
            mv = 0 if mv == style["margin_v"] else mv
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
                if j == i:
                    grow = f"\\fscx{round(pop * 100)}\\fscy{round(pop * 100)}" if pop != 1.0 else ""
                    back = "\\fscx100\\fscy100" if pop != 1.0 else ""
                    parts.append(f"{{\\c{hi}{grow}}}{txt}{{\\c{base}{back}}}")
                elif kw and index.get(id(x)) in keywords:
                    parts.append(f"{{\\c{kw}}}{txt}{{\\c{base}}}")
                else:
                    parts.append(txt)
            text = font_tag + join_words([x.w for x in line], parts)
            events.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Default,,0,0,{mv},,{text}")
    events += progress_bar(bar or {}, out_w, out_h, clip_len, zone, style["highlight"])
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
    own = pipeline["output"].get("label_text")         # editor: own label, "" = none
    if own is not None:
        return own.strip() or None
    labels = pipeline.get("series", {}).get("labels", {})
    tmpl = labels.get((language or "").lower(), labels.get("default", "Part {part}/{parts}"))
    return tmpl.format(part=clip.part, parts=clip.parts)


def hook_text(pipeline: dict, clip: PlannedClip) -> str | None:
    """The clip title shown at the start, or None when [output] hook is off."""
    if not pipeline["output"].get("hook", True):
        return None
    return clip.title.strip() or None


def own_hook(pipeline: dict) -> str | None:
    """The editor's own hook text (None = automatic)."""
    t = pipeline["output"].get("hook_text")
    return t.strip() or None if t is not None else None


def safe_center(center: float, zone_limits: tuple[float, float], half: float) -> float:
    """Default caption height moved inside the platform safe zone (top, bottom heights 0-1)."""
    lo, hi = zone_limits[0] + half, zone_limits[1] - half
    return round(min(max(center, lo), hi), 4) if hi > lo else center


def run(job, clip: PlannedClip, pipeline: dict, rev=None) -> dict:
    texts, outputs, notes, warn = build(job, clip, pipeline, rev)
    folder = job.path(f"clips/{clip.clip_id}")
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (folder / name).write_text(text, encoding="utf-8")
    return {"outputs": outputs, "warnings": warn, "notes": notes}


def split_centres(words: list[Word], style: dict, fp: FormatPlan, seam: float, zone: dict | None,
                  limits: tuple[float, float], cc: dict, tracks: Tracks | None, probe: ProbeInfo | None,
                  clip: PlannedClip, clip_len: float, label, hook, cliff, cliff_s) -> list[float]:
    """Split per shot: a line in a stacked part sits on the seam, others where the alt plan (crop/blur) wants
    them, keeping away from faces like a normal crop."""
    sc = scaled_style(style, fp.out_w, fp.out_h, seam, zone)
    lines = [(ln[0].start, ln[-1].end) for ln in group_lines(words, sc["words_per_line"],
                                                              sc["max_line_chars"], sc["break_gap_s"])]
    half = sc["font_size"] * cc.get("line_height", 1.3) / 2 / fp.out_h
    alt_default = fp.alt.caption_center_y or style.get("position_y", 0.68)
    if zone is not None:
        alt_default = safe_center(alt_default, limits, half)
    bands = (face_bands(tracks, fp.alt, probe.width, probe.height, clip.start, cc.get("face_pad", 0.03))
             if tracks and probe and cc.get("avoid_faces", True) else [])
    reserved = top_layout(style, fp.out_w, fp.out_h, clip_len, label, hook, zone, cliff, cliff_s)["reserved"]
    alt = caption_centres(lines, bands, alt_default, half, limits[0], limits[1], reserved=reserved)
    stacked = lambda a, b: any(r0 <= (a + b) / 2 <= r1 for r0, r1 in fp.split_ranges)
    return [seam if stacked(a, b) else c for (a, b), c in zip(lines, alt)]


def build(job, clip: PlannedClip, pipeline: dict, rev=None, formats: dict | None = None,
          info: dict | None = None) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """ASS per format and the SRT as texts (file name -> text), outputs, notes, warnings.
    The editor's live preview uses this too, so the preview is the export (M13).
    formats: reframe plans to use (default: the clip's reframe.json).
    info: filled per format with {"center": caption height used, "default": height without the person's setting}
    (the editor shows both). Notes are German: the review page shows them."""
    from .. import platforms, review

    tr = review.transcript(job, rev)     # with the person's word corrections (review UI)
    if formats is None:
        formats = job.load_model(f"clips/{clip.clip_id}/reframe.json", Reframe).formats
    style = style_for(pipeline)
    from . import packaging
    words = clip_words(tr, clip.start, clip.end)
    translated = False
    if (target := packaging.translate_to(pipeline)) and (tr.language or "").lower() != target.lower():
        tw = packaging.translated_words(tr, packaging.load_translations(job).get(target, {}), clip.start, clip.end)
        if tw is not None:
            words, translated = tw, True
    burn = pipeline["output"].get("captions", True)
    clip_len = clip.end - clip.start
    texts: dict[str, str] = {}
    label = part_label(pipeline, tr.language, clip)
    hook = hook_text(pipeline, clip)
    if hook:
        hook = own_hook(pipeline) or packaging.headline_text(pipeline, job, clip) or hook
    pack = packaging.pack_for(job, clip) if packaging.cfg(pipeline).get("enabled", True) else None
    from . import cliffhanger
    cliff = cliffhanger.card(job, pipeline, clip, tr.language, rev)
    cliff_s = cliffhanger.cfg(pipeline)["duration_s"]
    keywords = pick_keywords(words, clip.title, style.get("keywords"), tr.language,
                             None if translated or not pack else pack.highlights)
    cc = pipeline.get("captions", {})
    tracks = probe = None
    if cc.get("avoid_faces", True) and job.path(f"clips/{clip.clip_id}/tracks.json").exists():
        tracks = job.load_model(f"clips/{clip.clip_id}/tracks.json", Tracks)
        probe = job.load_model("probe.json", ProbeInfo)
    outputs = [f"clips/{clip.clip_id}/captions.srt"]
    notes: list[str] = []
    for name, fp in formats.items():
        centres = None
        zone = platforms.safe_zone(pipeline, name)        # None: no platform chosen for this format
        safe_top, safe_bottom = platforms.limits(pipeline, name)
        center = fp.caption_center_y
        default = center or load_style(pipeline["output"]["style"]).get("position_y", 0.68)
        if "position_y" in (pipeline["output"].get("style_overrides") or {}):
            center = style["position_y"]       # set in the editor (M13): the person's height counts
        if burn and zone is not None and fp.add_captions:  # the default caption height inside the safe zone
            sc0 = scaled_style(style, fp.out_w, fp.out_h, center, zone)
            half0 = sc0["font_size"] * cc.get("line_height", 1.3) / 2 / fp.out_h
            moved_to = safe_center(center or style.get("position_y", 0.68), (safe_top, safe_bottom), half0)
            if safe_bottom - safe_top < 2 * half0:
                notes.append(f"{name}: Die Safe Zone ist kleiner als eine Untertitel-Zeile")
            if moved_to != (center or style.get("position_y", 0.68)):
                notes.append(f"{name}: Untertitel auf {moved_to * 100:.0f} % der Höhe verschoben (Safe Zone von "
                             f"{', '.join(zone['platforms'])})")
            center = moved_to
            default = safe_center(default, (safe_top, safe_bottom), half0)
        if tracks and burn and fp.burned_subs_action not in ("cover", "delogo"):
            bands = face_bands(tracks, fp, probe.width, probe.height, clip.start, cc.get("face_pad", 0.03))
            sc = scaled_style(style, fp.out_w, fp.out_h, center, zone)
            lines = [(ln[0].start, ln[-1].end) for ln in group_lines(words, sc["words_per_line"],
                                                                      sc["max_line_chars"], sc["break_gap_s"])]
            half = sc["font_size"] * cc.get("line_height", 1.3) / 2 / fp.out_h
            reserved = top_layout(style, fp.out_w, fp.out_h, clip_len, label, hook, zone, cliff, cliff_s)["reserved"]
            centres = caption_centres(lines, bands, center or style.get("position_y", 0.68), half,
                                      safe_top, safe_bottom, reserved=reserved)
            moved = sum(1 for c in centres if c != (center or style.get("position_y", 0.68)))
            if moved:
                notes.append(f"{name}: {moved} von {len(centres)} Untertitel-Zeilen weichen einem Gesicht aus")
        if burn and fp.alt and fp.split_ranges:
            centres = split_centres(words, style, fp, center or style.get("position_y", 0.68), zone,
                                    (safe_top, safe_bottom), cc, tracks, probe, clip, clip_len, label, hook,
                                    cliff, cliff_s)
        if info is not None:
            info[name] = {"center": round(center or style.get("position_y", 0.68), 4), "default": round(default, 4)}
        texts[f"captions_{name}.ass"] = build_ass(words if burn else [], style, fp.out_w, fp.out_h, clip_len, center,
                                                 tr.language, label, hook, keywords, centres, zone,
                                                 cliff, cliff_s, cc)
        if pipeline.get("depth", {}).get("mode", "off") in ("title", "both") and hook:
            from .matte import back_ass, split_ass
            front, back = split_ass(texts[f"captions_{name}.ass"])
            texts[f"captions_{name}.ass"], texts[back_ass(name)] = front, back
            outputs.append(f"clips/{clip.clip_id}/{back_ass(name)}")
        outputs.append(f"clips/{clip.clip_id}/captions_{name}.ass")
    texts["captions.srt"] = build_srt(words, style)
    warn = [] if style["font_available"] else [f"font file {style['font_file']} missing, using {style['font']}"]
    return texts, outputs, notes, warn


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
