"""Self-learning (M17): what the person's decisions and the real numbers of posted clips say about the settings.

Data (all local): review.json of every job (accepted / rejected / added clips, own times, editor looks) and
<data>/posts.json (views of posted clips). Nothing is changed by itself: suggestions are shown (review page
"Gelernt", `clipforge learn`), the person applies them with one click. Applied values go to config/local.toml
[learned] as dotted pipeline keys ("signals.weight" = 0.8) and are laid over config/pipeline.toml by
config.load_settings (not for measurements: eval/benchmarks load use_local=False). Run options still win.

Suggestions (each only with enough data, [learn] in config/pipeline.toml):
- signals.weight: how much the signal score (heatmap, laughter, chat) counts against the LLM score. Chosen so the
  final score separates liked from not liked clips best (AUC).
- clips.render_min_score: from which score a clip is rendered (best balanced accuracy).
- variants.render: the person usually shortens (short) or lengthens (long) the clips.
- output.layout / output.style / output.hook: what the person picks in the editor most of the time.
"""

from __future__ import annotations

import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path

from . import posts as posts_mod
from . import review
from .jobs import Job
from .models import Candidates

DEFAULTS = {"min_labels": 30, "min_jobs": 3, "min_auc_gain": 0.03, "min_acc_gain": 0.05, "min_edits": 5,  # see [learn]
            "min_share": 0.6, "min_trims": 8, "trim_short": 0.85, "trim_long": 1.15, "view_day": 7,
            "weights": [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.25, 1.5], "thresholds": list(range(50, 91, 5))}
LEARNED = "learned"


def cfg_of(pipeline: dict) -> dict:
    return {**DEFAULTS, **(pipeline.get("learn") or {})}


def get_key(pipeline: dict, dotted: str):
    cur = pipeline
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


# --- data --------------------------------------------------------------------------------------------------------
def collect(data_dir: Path, view_day: float = 7) -> dict:
    """Rows per clip with a decision or posted numbers, plus trims and editor looks."""
    rows, trims, edits = [], [], []
    posts = posts_mod.Posts(data_dir).load()
    views_by_clip = {}
    for p in posts:
        v = posts_mod.views_at(p, view_day)
        if v is not None:
            views_by_clip.setdefault((p["job_id"], p["clip_id"]), []).append((p["platform"], v))
    jobs_dir = Path(data_dir) / "jobs"
    for folder in sorted(jobs_dir.iterdir()) if jobs_dir.is_dir() else []:
        if not (folder / "review.json").exists() and not any(k[0] == folder.name for k in views_by_clip):
            continue
        job = Job(folder)
        jid = job.manifest.job_id
        rev = review.load(job)
        moments = {}
        for name in ("moments.json", "candidates.json"):
            if job.path(name).exists():
                moments = {c.id: c for c in job.load_model(name, Candidates).candidates}
                break
        for clip_id, r in rev.clips.items():
            c = moments.get(r.candidate_id)
            label = 1 if (r.review == "accepted" or r.added) else 0 if r.review == "rejected" else None
            row = {"job": jid, "clip": clip_id, "label": label, "views": views_by_clip.get((jid, clip_id), []),
                   "llm": None if c is None else (c.llm_score if c.llm_score is not None else c.score),
                   "signal": None if c is None else c.signal_score, "score": None if c is None else c.score}
            if label is not None or row["views"]:
                rows.append(row)
            if r.start is not None and r.end is not None and r.ai_start is not None and r.ai_end is not None \
                    and r.ai_end > r.ai_start:
                trims.append((r.end - r.start) / (r.ai_end - r.ai_start))
            e = r.edit
            edits.append({"layout": e.layout, "style": e.style, "hook": e.hook})
    return {"rows": rows, "trims": trims, "edits": edits, "posts": len(posts),
            "posts_with_views": sum(1 for p in posts if posts_mod.views_at(p) is not None)}


def labelled(rows: list[dict]) -> list[tuple[dict, int]]:
    """(row, 0/1): the person's decision; posted clips: above the median views of their platform = 1 (numbers
    count more than a decision when both exist)."""
    by_platform: dict[str, list[int]] = {}
    for r in rows:
        for plat, v in r["views"]:
            by_platform.setdefault(plat, []).append(v)
    med = {k: statistics.median(v) for k, v in by_platform.items() if len(v) >= 4}
    out = []
    for r in rows:
        votes = [1 if v > med[plat] else 0 for plat, v in r["views"] if plat in med]
        if votes:
            out.append((r, round(sum(votes) / len(votes))))
        elif r["label"] is not None:
            out.append((r, r["label"]))
    return out


# --- metrics -----------------------------------------------------------------------------------------------------
def auc(scores: list[float], labels: list[int]) -> float | None:
    pos = [s for s, y in zip(scores, labels) if y == 1]
    neg = [s for s, y in zip(scores, labels) if y == 0]
    if not pos or not neg:
        return None
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def balanced_acc(scores: list[float], labels: list[int], t: float) -> float | None:
    pos = [s for s, y in zip(scores, labels) if y == 1]
    neg = [s for s, y in zip(scores, labels) if y == 0]
    if not pos or not neg:
        return None
    return (sum(s >= t for s in pos) / len(pos) + sum(s < t for s in neg) / len(neg)) / 2


def mixed(llm: float, sig: float, w: float, neutral: float) -> float:
    return min(100.0, max(0.0, llm + w * (sig - neutral)))


# --- suggestions -------------------------------------------------------------------------------------------------
def suggest(data_dir: Path, pipeline: dict) -> dict:
    c = cfg_of(pipeline)
    data = collect(data_dir, c["view_day"])
    lab = labelled(data["rows"])
    jobs = {r["job"] for r, _ in lab}
    n_pos = sum(y for _, y in lab)
    info = {"labels": len(lab), "liked": n_pos, "not_liked": len(lab) - n_pos, "jobs": len(jobs),
            "posts": data["posts"], "posts_with_views": data["posts_with_views"], "trims": len(data["trims"]),
            "edits": sum(1 for e in data["edits"] if any(v is not None for v in e.values())),
            "min_labels": c["min_labels"], "min_jobs": c["min_jobs"]}
    out: list[dict] = []
    enough = len(lab) >= c["min_labels"] and len(jobs) >= c["min_jobs"] and 0 < n_pos < len(lab)

    # signal weight: rows that have both scores
    sc = pipeline["signals"]
    both = [(r, y) for r, y in lab if r["llm"] is not None and r["signal"] is not None]
    if enough and len(both) >= c["min_labels"]:
        ys = [y for _, y in both]
        cur_w = float(sc["weight"])
        def a(w):
            return auc([mixed(r["llm"], r["signal"], w, sc["neutral"]) for r, _ in both], ys)
        base = a(cur_w)
        best_w, best = max(((w, a(w)) for w in c["weights"]), key=lambda x: (x[1] or 0, -abs(x[0] - cur_w)))
        if base is not None and best is not None and best - base >= c["min_auc_gain"] and best_w != cur_w:
            out.append({"key": "signals.weight", "current": cur_w, "proposed": best_w,
                        "title": "Signale stärker gewichten" if best_w > cur_w else "Signale schwächer gewichten",
                        "why": f"Mit {best_w} trennt der Score Clips, die du magst, besser von den anderen "
                               f"(Trefferquote {best:.2f} statt {base:.2f}, {len(both)} Clips).",
                        "metric": {"auc_now": round(base, 3), "auc_new": round(best, 3), "n": len(both)}})

    # render threshold
    scored = [(r["score"], y) for r, y in lab if r["score"] is not None]
    if enough and len(scored) >= c["min_labels"]:
        s, ys = [x for x, _ in scored], [y for _, y in scored]
        cur_t = float(pipeline["clips"]["render_min_score"])
        base = balanced_acc(s, ys, cur_t)
        best_t, best = max(((t, balanced_acc(s, ys, t)) for t in c["thresholds"]),
                           key=lambda x: (x[1] or 0, -abs(x[0] - cur_t)))
        if base is not None and best is not None and best - base >= c["min_acc_gain"] and best_t != cur_t:
            out.append({"key": "clips.render_min_score", "current": int(cur_t), "proposed": int(best_t),
                        "title": f"Clips erst ab Score {best_t} rendern" if best_t > cur_t
                        else f"Auch Clips ab Score {best_t} rendern",
                        "why": f"So passen die fertigen Clips besser zu deinen Entscheiden "
                               f"(richtig {best:.0%} statt {base:.0%}, {len(scored)} Clips).",
                        "metric": {"acc_now": round(base, 3), "acc_new": round(best, 3), "n": len(scored)}})

    # length: the person usually shortens or lengthens
    if len(data["trims"]) >= c["min_trims"]:
        med = statistics.median(data["trims"])
        cur_v = get_key(pipeline, "variants.render") or "medium"
        want = "short" if med <= c["trim_short"] else "long" if med >= c["trim_long"] else None
        if want and want != cur_v:
            out.append({"key": "variants.render", "current": cur_v, "proposed": want,
                        "title": "Kürzere Clips" if want == "short" else "Längere Clips",
                        "why": f"Du machst die Clips meist {'kürzer' if want == 'short' else 'länger'} "
                               f"(Mitte: {med:.0%} der KI-Länge, {len(data['trims'])} Clips).",
                        "metric": {"median_ratio": round(med, 3), "n": len(data["trims"])}})

    # editor looks
    names = {"layout": ("output.layout", "Bild-Layout"), "style": ("output.style", "Untertitel-Stil"),
             "hook": ("output.hook", "Titel oben (Hook)")}
    for field, (key, label) in names.items():
        picks = [e[field] for e in data["edits"] if e[field] is not None]
        if len(picks) < c["min_edits"]:
            continue
        value, count = Counter(picks).most_common(1)[0]
        share = count / len(picks)
        cur = get_key(pipeline, key)
        if share >= c["min_share"] and value != cur:
            shown = ("an" if value else "aus") if field == "hook" else value
            out.append({"key": key, "current": cur, "proposed": value,
                        "title": f"{label}: {shown} als Standard",
                        "why": f"Im Editor wählst du das in {count} von {len(picks)} Fällen.",
                        "metric": {"share": round(share, 3), "n": len(picks)}})
    return {"info": info, "suggestions": out, "applied": {}, "created": time.time()}


# --- apply -------------------------------------------------------------------------------------------------------
def applied(local: dict) -> dict:
    v = local.get(LEARNED)
    return dict(v) if isinstance(v, dict) else {}


def overlay(pipeline: dict, learned: dict) -> None:
    """Lay applied values over the pipeline settings (only keys that exist there)."""
    for dotted, value in learned.items():
        parts = dotted.split(".")
        cur = pipeline
        for p in parts[:-1]:
            cur = cur.get(p) if isinstance(cur, dict) else None
        if isinstance(cur, dict) and parts[-1] in cur:
            cur[parts[-1]] = value


def save_learned(values: dict) -> dict:
    """Write [learned] into config/local.toml (other entries stay)."""
    from .config import load_local, local_path
    from .setup_wizard import dump_toml
    import os
    import tomllib

    data = load_local()
    if values:
        data[LEARNED] = values
    else:
        data.pop(LEARNED, None)
    text = dump_toml(data)
    tomllib.loads(text)
    p = local_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return values


def apply(suggestions: list[dict], keys: list[str]) -> dict:
    from .config import load_local
    now = applied(load_local())
    pick = {s["key"]: s["proposed"] for s in suggestions if s["key"] in keys}
    missing = [k for k in keys if k not in pick]
    if missing:
        raise ValueError(f"Kein Vorschlag für: {', '.join(missing)}")
    return save_learned({**now, **pick})


def reset(keys: list[str] | None = None) -> dict:
    from .config import load_local
    now = applied(load_local())
    return save_learned({} if not keys else {k: v for k, v in now.items() if k not in keys})


def view(data_dir: Path, pipeline_raw: dict, local: dict) -> dict:
    """Suggestions against the shared settings, plus what is applied now (with its earlier value)."""
    s = suggest(data_dir, pipeline_raw)
    s["applied"] = {k: {"value": v, "default": get_key(pipeline_raw, k)} for k, v in applied(local).items()}
    for sug in s["suggestions"]:
        sug["is_applied"] = s["applied"].get(sug["key"], {}).get("value") == sug["proposed"]
    return json.loads(json.dumps(s, default=lambda o: None if isinstance(o, float) and math.isnan(o) else str(o)))
