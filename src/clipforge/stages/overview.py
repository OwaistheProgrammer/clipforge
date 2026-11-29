"""Overview page: one offline HTML file per job that shows every moment the LLM found.

Timeline of the whole video (with the "most replayed" curve when known), one bar per
moment coloured by score, and a card per moment with thumbnail, score, title, reason and,
when it was rendered, the finished clip.
"""

from __future__ import annotations

import html
from pathlib import Path

from .. import tools
from ..models import Candidate, HeatPoint

VERSION = "1"


def _t(sec: float) -> str:
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


PART_NAMES = {"hook": "Einstieg", "emotion": "Emotion", "standalone": "verständlich", "payoff": "Pointe",
              "pace_length": "Tempo", "trend": "Trend", "audio_visual": "Bild/Ton"}


def score_class(score: int, render_min: int) -> str:
    if score >= render_min:
        return "good"
    return "ok" if score >= 50 else "weak"


def thumbnail(src: Path, t: float, out: Path, width: int = 360) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tools.ffmpeg(["-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-vf", f"scale={width}:-2",
                  "-q:v", "4", str(out)])


def heat_svg(heat: list[HeatPoint], duration: float) -> str:
    if not heat or duration <= 0:
        return ""
    top = max(h.value for h in heat) or 1.0
    pts = ["0,100"] + [f"{(h.start + h.end) / 2 / duration * 1000:.1f},{100 - h.value / top * 90:.1f}" for h in heat]
    pts.append("1000,100")
    return (f'<svg class="heat" viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">'
            f'<polygon points="{" ".join(pts)}"/></svg>')


def _picture(mid: str, thumbs: set[str] | None) -> str:
    if thumbs is None or mid in thumbs:
        return f'<img src="thumbs/{mid}.jpg" alt="">'
    return '<div class="nothumb">kein Bild (Video nicht geladen)</div>'


def render_html(title: str, duration: float, moments: list[Candidate], rendered: dict[str, str],
                heat: list[HeatPoint], render_min: int, language: str | None, stories: list | None = None,
                series_files: dict[str, list[str]] | None = None, checked: dict[str, dict] | None = None,
                thumbs: set[str] | None = None) -> str:
    """moments: all candidates; rendered: candidate id -> clip file name (relative to the page).
    stories: longer stories (select_v5+), series_files: story id -> part files in order.
    checked: candidate id -> quality result (status, issues, parts, total, rounds, start, end).
    thumbs: ids that have a picture in thumbs/ (None = all; mode b has none outside the downloaded sections)."""
    checked = checked or {}
    bars, cards = [], []
    series_files = series_files or {}
    story_cards = []
    for s in sorted(stories or [], key=lambda m: m.score, reverse=True):
        cls = score_class(s.score, render_min)
        files = series_files.get(s.id, [])
        if files:
            media = "".join(f'<figure><figcaption>Teil {k}/{len(files)}</figcaption><video controls preload="none" '
                            f'src="{html.escape(f)}"></video></figure>' for k, f in enumerate(files, 1))
        else:
            media = _picture(s.id, thumbs)
        parts = len(s.parts) or 1
        status = f"{len(files)} Teile fertig" if files else f"{parts} Teile, nicht gerendert"
        story_cards.append(f"""
<article class="card story {cls}" id="{s.id}">
  <div class="parts">{media}</div>
  <div class="info">
    <div class="top"><span class="score {cls}">{s.score}</span>
      <span class="time">{_t(s.start)} - {_t(s.end)} ({s.end - s.start:.0f} s)</span><span class="status">{status}</span></div>
    <h2>{html.escape(s.title)}</h2>
    <p>{html.escape(s.reason)}</p>
  </div>
</article>""")
    for rank, c in enumerate(sorted(moments, key=lambda m: m.score, reverse=True), 1):
        cls = score_class(c.score, render_min)
        left = c.start / duration * 100 if duration else 0
        width = max((c.end - c.start) / duration * 100, 0.4) if duration else 0
        bars.append(f'<a class="bar {cls}" href="#{c.id}" style="left:{left:.2f}%;width:{width:.2f}%" '
                    f'title="{c.score} - {html.escape(c.title)}">{c.score}</a>')
        clip = rendered.get(c.id)
        poster = f' poster="thumbs/{c.id}.jpg"' if thumbs is None or c.id in thumbs else ""
        media = (f'<video controls preload="none"{poster} src="{html.escape(clip)}"></video>'
                 if clip else _picture(c.id, thumbs))
        status = "Clip fertig" if clip else "nicht gerendert"
        q = checked.get(c.id)
        quality_html = ""
        if q:
            if q["status"] == "needs_review":
                status = '<b class="review">Bitte prüfen</b>'
            if q.get("total") is not None:
                parts = " · ".join(f"{PART_NAMES.get(k, k)} {v:g}" for k, v in q["parts"].items())
                quality_html += f'<p class="quality">Qualität {q["total"]}/100: {html.escape(parts)}</p>'
            if abs(q["start"] - q["base_start"]) > 0.05 or abs(q["end"] - q["base_end"]) > 0.05:
                quality_html += (f'<p class="quality">Zeit korrigiert auf {_t(q["start"])} - {_t(q["end"])} '
                                 f'({q["end"] - q["start"]:.0f} s)</p>')
            if q["issues"]:
                cls_i = "issues" if q["status"] == "needs_review" else "hints"
                label = "Probleme" if cls_i == "issues" else "Hinweise"
                items = "".join(f"<li>{html.escape(i.removeprefix('critic: '))}</li>" for i in q["issues"])
                quality_html += f'<p class="quality">{label}:</p><ul class="{cls_i}">{items}</ul>'

        cards.append(f"""
<article class="card {cls}" id="{c.id}">
  {media}
  <div class="info">
    <div class="top"><span class="score {cls}">{c.score}</span><span class="rank">#{rank}</span>
      <span class="time">{_t(c.start)} - {_t(c.end)} ({c.end - c.start:.0f} s)</span><span class="status">{status}</span></div>
    <h2>{html.escape(c.title)}</h2>
    <p>{html.escape(c.reason)}</p>{quality_html}
  </div>
</article>""")
    n_good = sum(1 for c in moments if c.score >= render_min)
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClipForge Übersicht</title>
<style>
:root {{ --bg:#f6f6f4; --fg:#1d1d1b; --muted:#6b6b66; --card:#ffffff; --line:#deded8;
  --good:#1f9d55; --ok:#d4a017; --weak:#9a9a93; --heat:rgba(80,110,220,.22); }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#161615; --fg:#ececea; --muted:#9a9a93; --card:#21211f;
  --line:#34342f; --heat:rgba(120,150,255,.25); }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:24px 16px 48px; background:var(--bg); color:var(--fg);
  font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1100px; margin:0 auto; }}
h1 {{ font-size:22px; margin:0 0 4px; }}
.sub {{ color:var(--muted); margin:0 0 20px; }}
.timeline {{ position:relative; height:64px; background:var(--card); border:1px solid var(--line);
  border-radius:8px; overflow:hidden; margin-bottom:6px; }}
.heat {{ position:absolute; inset:0; width:100%; height:100%; }} .heat polygon {{ fill:var(--heat); }}
.bar {{ position:absolute; top:14px; height:36px; border-radius:4px; color:#fff; font-size:11px; font-weight:600;
  display:flex; align-items:center; justify-content:center; text-decoration:none; overflow:hidden; }}
.bar.good {{ background:var(--good); }} .bar.ok {{ background:var(--ok); }} .bar.weak {{ background:var(--weak); }}
.axis {{ display:flex; justify-content:space-between; color:var(--muted); font-size:12px; margin-bottom:8px; }}
.legend {{ display:flex; gap:16px; flex-wrap:wrap; color:var(--muted); font-size:13px; margin-bottom:24px; }}
.legend i {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:16px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden;
  border-top:4px solid var(--weak); }}
.card.good {{ border-top-color:var(--good); }} .card.ok {{ border-top-color:var(--ok); }}
.card img, .card video {{ display:block; width:100%; aspect-ratio:16/9; object-fit:cover; background:#000; }}
.nothumb {{ display:flex; align-items:center; justify-content:center; width:100%; aspect-ratio:16/9;
  background:#2a2a28; color:#cfcfc8; font-size:13px; text-align:center; }}
.card video {{ aspect-ratio:auto; max-height:520px; object-fit:contain; }}
.info {{ padding:12px 14px 14px; }}
.top {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; font-size:12px; color:var(--muted); }}
.review {{ color:#e5484d; }} .quality {{ font-size:13px; color:var(--muted); margin:4px 0; }}
.issues {{ font-size:13px; color:#e5484d; margin:4px 0; padding-left:18px; }}
.hints {{ font-size:13px; color:var(--muted); margin:4px 0; padding-left:18px; }}
.score {{ color:#fff; font-weight:700; border-radius:4px; padding:1px 7px; font-size:13px; }}
.score.good {{ background:var(--good); }} .score.ok {{ background:var(--ok); }} .score.weak {{ background:var(--weak); }}
.status {{ margin-left:auto; }}
h2 {{ font-size:16px; margin:8px 0 4px; }} p {{ margin:0; color:var(--muted); }}
h1.series {{ margin:36px 0 12px; }}
.stories {{ display:grid; gap:16px; }}
.parts {{ display:flex; gap:8px; overflow-x:auto; background:#000; }}
.parts figure {{ margin:0; flex:0 0 auto; width:min(240px,70vw); color:#fff; font-size:12px; }}
.parts figcaption {{ padding:4px 6px; }} .parts video {{ max-height:420px; }}
.story > .parts img {{ aspect-ratio:16/9; }}
</style></head><body><main>
<h1>{html.escape(title)}</h1>
<p class="sub">{len(moments)} Momente gefunden, {n_good} mit Score ab {render_min} als Clip gerendert ·
Länge {_t(duration)}{" · Sprache " + html.escape(language) if language else ""}</p>
<div class="timeline">{heat_svg(heat, duration)}{"".join(bars)}</div>
<div class="axis"><span>0:00</span><span>{_t(duration / 2)}</span><span>{_t(duration)}</span></div>
<div class="legend"><span><i style="background:var(--good)"></i>gut (Clip)</span>
<span><i style="background:var(--ok)"></i>okay</span><span><i style="background:var(--weak)"></i>schwach</span>
{"<span><i style='background:var(--heat)'></i>meistgesehen (YouTube)</span>" if heat else ""}</div>
<section class="cards">{"".join(cards)}</section>
{('<h1 class="series">Serien (lange Geschichten in Teilen)</h1><section class="stories">' + "".join(story_cards)
  + "</section>") if story_cards else ""}
</main></body></html>
"""
