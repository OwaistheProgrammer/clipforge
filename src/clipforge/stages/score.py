"""Score: sub-scores 0-10 of a finished clip and a weighted total 0-100 (M8, SPEC F6).

hook, emotion, standalone, payoff, trend come from the critic (or the selection rubric when the
critic was skipped), pace_length and audio_visual are computed here. Weights: [score] in
config/pipeline.toml.
"""

from __future__ import annotations

from ..models import Candidate, ClipScore, Critique, PlannedClip, QcCheck

VERSION = "2"
LLM_PARTS = ("hook", "emotion", "standalone", "payoff", "trend")
RUBRIC_PARTS = ("hook", "emotion", "standalone", "payoff")   # what the selection LLM rated
# points lost per failed check; override with [score.audio_visual] in config/pipeline.toml
AV_PENALTIES = {"loudness": 2.0, "silence": 3.0, "black_frames": 3.0, "face_in_frame": 2.0,
                "captions_safe_zone": 1.0, "true_peak": 1.0}


def _closeness(value: float, ideal: float, span: float) -> float:
    """1 at ideal, linear down to 0 at ideal +- span."""
    if span <= 0:
        return 1.0 if value == ideal else 0.0
    return max(0.0, 1.0 - abs(value - ideal) / span)


def pace_length(words_in_clip: int, duration: float, pace_cfg: dict) -> float:
    """0-10: mean of speech pace (words/s vs ideal_wps +- wps_range) and length (ideal_s +- length_range_s).

    Mean, not product: a clip with a perfect pace but an odd length still gets half the points.
    """
    if duration <= 0:
        return 0.0
    pace = _closeness(words_in_clip / duration, float(pace_cfg["ideal_wps"]), float(pace_cfg["wps_range"]))
    length = _closeness(duration, float(pace_cfg["ideal_s"]), float(pace_cfg["length_range_s"]))
    return round(10 * (pace + length) / 2, 1)


def audio_visual(checks: list[QcCheck], penalties: dict | None = None) -> float:
    """0-10: start at 10, each failed audio/picture check costs its penalty points (AV_PENALTIES)."""
    pen = {**AV_PENALTIES, **(penalties or {})}
    lost = sum(float(pen[c.name]) for c in checks if c.name in pen and not c.passed)
    return round(max(0.0, 10.0 - lost), 1)


def clip_score(clip: PlannedClip, critique: Critique | None, candidate_rubric: Candidate | None,
               checks: list[QcCheck], words: int | list, score_cfg: dict) -> ClipScore:
    """Weighted mean of the available sub-scores, times 10.

    Parts that are missing (critic skipped and no rubric, no audio/picture checks) are left out and
    the remaining weights renormalised. words = number of spoken words in the clip (or the words).
    """
    parts: dict[str, float] = {}
    if critique is not None and critique.verdict != "skipped" and critique.parts:
        parts.update({k: float(critique.parts[k]) for k in LLM_PARTS if k in critique.parts})
    elif candidate_rubric is not None:
        parts.update({k: float(getattr(candidate_rubric, k)) for k in RUBRIC_PARTS
                      if getattr(candidate_rubric, k, None) is not None})
    n_words = words if isinstance(words, int) else len(words)
    parts["pace_length"] = pace_length(n_words, clip.end - clip.start, score_cfg.get("pace", {}))
    av_pen = score_cfg.get("audio_visual", {})
    if any(c.name in {**AV_PENALTIES, **av_pen} for c in checks):
        parts["audio_visual"] = audio_visual(checks, av_pen)

    weights = score_cfg.get("weights", {})
    used = {k: float(weights.get(k, 0.0)) for k in parts if float(weights.get(k, 0.0)) > 0}
    total_w = sum(used.values())
    total = round(10 * sum(w * parts[k] for k, w in used.items()) / total_w) if total_w else 0
    reason = ""
    if used:
        best = max(used, key=lambda k: parts[k])
        worst = min(used, key=lambda k: parts[k])
        reason = f"strongest: {best} {parts[best]:g}"
        if worst != best and parts[worst] < parts[best]:
            reason += f"; weakest: {worst} {parts[worst]:g}"
    return ClipScore(total=int(max(0, min(100, total))), weights_version=str(score_cfg.get("weights_version", "")),
                     parts=parts, reason=reason)
