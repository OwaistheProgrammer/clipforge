"""Gameplay (M21): clips from game videos (Roblox, Minecraft, Fortnite ...), with or without a talking player.

What changes for gameplay (decided per job after the transcript, [gameplay] in config/pipeline.toml):
- signals: loud reactions, shouting and laughter count, plus motion in the picture (`motion`, frame differences
  at 2 fps on a tiny grey picture); weights from [gameplay.weights].
- little speech (< silent_wpm words per minute): no LLM selection, the moments come from the signal peaks
  (time windows, no sentences needed); the titles stage names them.
- with speech (facecam streamer): the LLM picks as usual, the signals add more peaks (fill_peaks).
- layout auto: a webcam overlay -> facecam (camera on top, game below), else blur (whole game in the middle);
  never a crop on a game character's face, never split.

content = auto | talk | gameplay (CLI --content, review page). auto: a game word in the title (and not
talk-show fast speech, title_max_wpm), or (with a picture) very little speech.
"""

from __future__ import annotations

import copy
import re

from .models import Content, SourceInfo, Transcript

MODES = ("auto", "talk", "gameplay")


def cfg(pipeline: dict) -> dict:
    return pipeline.get("gameplay", {})


def words_per_minute(tr: Transcript, duration_s: float) -> float:
    words = sum(len(s.words) or len(s.text.split()) for s in tr.segments)
    return words / max(duration_s / 60.0, 1e-6)


def title_game(title: str, words: list[str]) -> str | None:
    low = (title or "").lower()
    for w in words:
        if re.search(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", low):
            return w
    return None


def detect(src: SourceInfo, tr: Transcript, duration_s: float, has_video: bool, pipeline: dict) -> Content:
    c = cfg(pipeline)
    mode = c.get("content", "auto")
    wpm = round(words_per_minute(tr, duration_s), 1)
    silent = has_video and wpm < c.get("silent_wpm", 20)
    if mode == "talk" or not c.get("enabled", True):
        return Content(kind="talk", silent=False, wpm=wpm, why="als Gespräch gewählt" if mode == "talk" else "aus")
    if mode == "gameplay":
        return Content(kind="gameplay", silent=silent, wpm=wpm, why="als Gameplay gewählt")
    game = title_game(src.title or "", c.get("title_words", []))
    if game and has_video and wpm <= c.get("title_max_wpm", 190):
        return Content(kind="gameplay", silent=silent, wpm=wpm, why=f"«{game}» im Titel")
    if silent and c.get("auto_silent", True):
        return Content(kind="gameplay", silent=True, wpm=wpm, why=f"kaum Sprache ({wpm:.0f} Wörter/min)")
    return Content(kind="talk", silent=False, wpm=wpm, why="Sprache")


def adjust(pipeline: dict, content: Content) -> dict:
    """The pipeline settings for this job: a changed copy for gameplay, the same dict otherwise."""
    if content.kind != "gameplay":
        return pipeline
    c = cfg(pipeline)
    p = copy.deepcopy(pipeline)
    sig = p["signals"]
    sig["weights"] = {**{k: 0.0 for k in sig.get("weights", {})}, **c.get("weights", {})}
    sig["weight_no_heat"] = c.get("weight", sig.get("weight_no_heat", 1.2))
    sig["motion"] = c.get("motion", True)
    sig["motion_fps"] = c.get("motion_fps", 2)
    sig["fill_peaks"] = c.get("silent_moments", 10) if content.silent else c.get("fill_peaks", 5)
    sig["time_moments"] = True          # peaks without sentences become moments too (game sound, no speech)
    if content.silent:
        p["select"]["skip_llm"] = True
    p["layout"]["gameplay"] = True
    return p
