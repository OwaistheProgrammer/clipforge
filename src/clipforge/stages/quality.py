"""Quality rounds (M8): technical checks + strict LLM critic, at most [qc] max_rounds correction rounds.

Round n: check every pending clip (stage qc:<clip>), ask the critic about all of them in one LLM call
(stage critic:r<n>), then decide per clip:
- fine (all checks pass, critic ok/skipped) -> pass
- fixable (critic gave better sentences, or a check suggests trimming) and rounds left -> new times
  in qc/fixes.json, the caller renders the clip again and the next round checks only those clips
- otherwise -> needs_review (the clip is still exported)
plan.json from boundaries is never changed: fixes are applied on top (apply_fixes).
"""

from __future__ import annotations

from pydantic import ValidationError

from ..review import locked
from ..sources import VideoUnavailable

from ..models import (Candidates, ClipFix, ClipQc, Critique, Critiques, PlannedClip, QcCheck, QcFixes, QcRound,
                      QcTech, Transcript)

VERSION = "1"
FIXES = "qc/fixes.json"

# checks that new clip times can repair (the others need a person)
TIME_FIXES = ("trim_start", "extend_start", "trim_end", "extend_end")


def load_fixes(job) -> QcFixes:
    if not job.path(FIXES).exists():
        return QcFixes()
    try:
        return job.load_model(FIXES, QcFixes)
    except ValidationError:     # written by an older version: start without fixes
        return QcFixes()


def apply_fixes(clips: list[PlannedClip], fixes: QcFixes) -> list[PlannedClip]:
    """Clip times after the quality rounds (a fix only counts for the same clip it was made for)."""
    out = []
    for c in clips:
        f = fixes.fixes.get(c.clip_id)
        same = f is not None and abs(f.orig_start - c.start) < 1e-3 and abs(f.orig_end - c.end) < 1e-3
        out.append(c.model_copy(update={"start": f.start, "end": f.end}) if same else c)
    return out


def snap(t: float, words: list, edge: str) -> float:
    """Move a clip edge out of a word: a start to the word's start, an end to the word's end."""
    for w in words or []:
        if w.start < t < w.end:
            return w.start if edge == "start" else w.end
    return t


def tech_fix(clip: PlannedClip, checks: list[QcCheck], min_s: float, max_s: float,
             words: list | None = None) -> tuple[float, float] | None:
    """New (start, end) from the fix hints of failed checks, None if nothing (valid) to change.
    extend_* (a cut word) wins over trim_* (silence); new edges never cut a word."""
    s, e = clip.start, clip.end
    hints = [c for c in checks if not c.passed and c.fix in TIME_FIXES and c.fix_s is not None]
    for c in sorted(hints, key=lambda c: c.fix.startswith("extend")):   # extend last = it wins
        if c.fix.endswith("_start"):
            s = snap(c.fix_s, words, "start")
        else:
            e = snap(c.fix_s, words, "end")
    if (abs(s - clip.start) < 0.05 and abs(e - clip.end) < 0.05) or not min_s <= e - s <= max_s:
        return None
    return round(s, 3), round(e, 3)


def decide(clip: PlannedClip, tech: QcTech, crit: Critique, rnd: int, max_rounds: int, min_s: float, max_s: float,
           reject_is_review: bool = True, words: list | None = None,
           move_times: bool = True) -> tuple[str, tuple[float, float] | None, str]:
    """(status pass|fix|needs_review, new times for fix, why).
    Parts of a series touch each other, and a person chose the times of edited clips,
    so those are never moved (problems -> needs_review)."""
    failed = [c for c in tech.checks if not c.passed]
    if not move_times and crit.verdict == "fix":     # the critic may only judge, not move the clip
        crit = crit.model_copy(update={"verdict": "ok", "start": None, "end": None})
    if crit.verdict == "reject" and reject_is_review:
        return "needs_review", None, "critic: reject"
    new, why = None, ""
    fixed = bool(clip.series_id) or locked(clip)
    if fixed:
        pass
    elif crit.verdict == "fix" and crit.start is not None and crit.end is not None:
        new, why = (round(crit.start, 3), round(crit.end, 3)), "critic: " + "; ".join(crit.issues)[:200]
    elif failed:
        new = tech_fix(clip, failed, min_s, max_s, words)
        why = "checks: " + ", ".join(c.name for c in failed)
    wanted_move = fixed and crit.verdict == "fix" and crit.start is not None
    if not failed and crit.verdict in ("ok", "skipped", "fix") and new is None and not wanted_move:
        return "pass", None, ""
    if new is not None and rnd <= max_rounds:
        return "fix", new, why
    if not failed:      # series part or edited clip: the critic wanted other times, a person decides
        return "needs_review", None, "critic: " + "; ".join(crit.issues)[:200]
    return "needs_review", None, why or "checks: " + ", ".join(c.name for c in failed)


def issues_of(qc: ClipQc) -> list[str]:
    last = qc.rounds[-1] if qc.rounds else None
    if not last:
        return []
    out = [f"{c.name}: {c.detail}".rstrip(": ") for c in last.checks if not c.passed]
    internal = ("invalid fix ignored", "start earlier ignored", "start later ignored", "end earlier ignored",
                "end later ignored")
    return out + [f"critic: {i}" for i in last.critic.issues if not i.startswith(internal)]


def run_rounds(job, settings, plan_clips: list[PlannedClip], render_clip, check_clip, critic_round, score_clip,
               log=print, done_key=None, words: list | None = None,
               duration: float | None = None, critic_key=None) -> dict[str, ClipQc]:
    """plan_clips: clips as boundaries planned them (earlier fixes are applied here). render_clip(clip), check_clip(clip) -> QcTech,
    critic_round(n, [(clip, failed checks)]) -> {clip_id: Critique}, score_clip(clip, critique, checks) -> ClipScore.
    done_key(clip) -> str: identifies the finished clip and all settings; a clip whose qc.json has the same key
    is not checked again (reruns stay the same and need no LLM).
    critic_key(clip, start, end, failed names) -> str: what the critic saw in a round (stored per round).
    duration: length of the source; new times never go past it.
    render_clip may raise VideoUnavailable (mode b could not load more video): the clip keeps its last
    rendered times and becomes needs_review.
    Writes qc/fixes.json and clips/<id>/qc.json, returns the qc per clip."""
    p = settings.pipeline
    qcfg, ccfg = p.get("qc", {}), p.get("critic", {})
    max_rounds = int(qcfg.get("max_rounds", 2))
    min_s, max_s = p["clips"]["min_s"], p["clips"]["max_s"]
    fixes = load_fixes(job)
    orig = {c.clip_id: (c.start, c.end) for c in plan_clips}
    clips = apply_fixes(plan_clips, fixes)
    # drop fixes that no longer fit; keep those of clips not checked in this run (rejected, not loaded)
    fixes.fixes = {k: v for k, v in fixes.fixes.items() if k not in orig or (v.orig_start, v.orig_end) == orig[k]}
    by_id = {c.clip_id: c for c in clips}
    rounds: dict[str, list[QcRound]] = {c.clip_id: [] for c in clips}
    final: dict[str, tuple[str, Critique, QcTech]] = {}
    out: dict[str, ClipQc] = {}
    pending = []
    for c in clips:
        path = job.path(f"clips/{c.clip_id}/qc.json")
        try:
            old = job.load_model(f"clips/{c.clip_id}/qc.json", ClipQc) if done_key and path.exists() else None
        except ValidationError:    # written by an older version: check again
            old = None
        if old and old.key and old.key == done_key(c):
            log(f"  [cache] qc rounds {c.clip_id} ({old.status})")
            out[c.clip_id] = old
        else:
            pending.append(c)
    rnd = 1
    while pending:
        techs = {c.clip_id: check_clip(c) for c in pending}
        crits = critic_round(rnd, [(c, [x for x in techs[c.clip_id].checks if not x.passed]) for c in pending])
        nxt = []
        for c in pending:
            tech = techs[c.clip_id]
            crit = crits.get(c.clip_id) or Critique(verdict="skipped")
            status, new, why = decide(c, tech, crit, rnd, max_rounds, min_s, max_s,
                                      ccfg.get("reject_is_review", True), words, ccfg.get("move_times", False))
            rounds[c.clip_id].append(QcRound(round=rnd, start=c.start, end=c.end, status=status,
                                             checks=tech.checks, critic=crit))
            if status == "fix" and duration:
                new = (max(0.0, new[0]), min(duration, new[1]))
                if not min_s <= new[1] - new[0] <= max_s:
                    status, new, why = "needs_review", None, why + " (new times outside the video)"
                    rounds[c.clip_id][-1] = rounds[c.clip_id][-1].model_copy(update={"status": status})
            if status == "fix":
                log(f"  [qc]    {c.clip_id} round {rnd}: {c.start:.1f}-{c.end:.1f} -> {new[0]:.1f}-{new[1]:.1f} ({why})")
                c2 = c.model_copy(update={"start": new[0], "end": new[1]})
                try:
                    render_clip(c2)
                except VideoUnavailable as e:   # keep the clip as it was rendered, a person decides
                    status, why = "needs_review", f"could not load the video for the new times: {str(e)[:160]}"
                    log(f"  [qc]    {c.clip_id}: {why}")
                    rounds[c.clip_id][-1] = rounds[c.clip_id][-1].model_copy(update={"status": status})
                    final[c.clip_id] = (status, crit, tech)
                    continue
                fixes.fixes[c.clip_id] = ClipFix(clip_id=c.clip_id, orig_start=orig[c.clip_id][0],
                                                 orig_end=orig[c.clip_id][1], start=new[0], end=new[1],
                                                 round=rnd, why=why)
                job.save_model(FIXES, fixes)
                by_id[c.clip_id] = c2
                nxt.append(c2)
            else:
                if status == "needs_review":
                    log(f"  [qc]    {c.clip_id}: needs review ({why})")
                final[c.clip_id] = (status, crit, tech)
        pending = nxt
        rnd += 1

    for cid, (status, crit, tech) in final.items():
        c = by_id[cid]
        # sub-scores from the last critique that judged the clip (a skipped critic keeps the rubric)
        judged = next((r.critic for r in reversed(rounds[cid]) if r.critic.verdict != "skipped"), crit)
        qc = ClipQc(clip_id=cid, status="pass" if status == "pass" else "needs_review", start=c.start, end=c.end,
                    rounds=rounds[cid], score=score_clip(c, judged, tech.checks),
                    key=done_key(c) if done_key else "",
                    critic_keys=[critic_key(c, r.start, r.end, failed_names(r.checks)) for r in rounds[cid]]
                    if critic_key else [])
        job.save_model(f"clips/{cid}/qc.json", qc)
        out[cid] = qc
    return out


def failed_names(checks: list[QcCheck]) -> list[str]:
    return [c.name for c in checks if not c.passed]


def words_in(tr: Transcript, start: float, end: float) -> list:
    return [w for s in tr.segments for w in s.words if w.start >= start - 0.05 and w.end <= end + 0.05]


def candidate_of(cands: Candidates, clip: PlannedClip):
    return next((c for c in cands.candidates if c.id == clip.candidate_id), None)


__all__ = ["apply_fixes", "decide", "run_rounds", "load_fixes", "tech_fix", "issues_of", "Critiques"]
