"""Does the M8 critic move clips closer to what viewers replayed most?

  .venv/Scripts/python eval/critic_eval.py                       # all golden videos with a job + plan.json
  .venv/Scripts/python eval/critic_eval.py --limit 5 --prompt critic_v1 --only-heat
  .venv/Scripts/python eval/critic_eval.py --rescore eval/results/<file>.json   # no LLM

For each golden video it takes the planned clips of the cached job in data/eval/jobs (plan.json, no
series parts), runs the critic once for all clips like pipeline.py (no technical checks), pads changed
edges with boundaries.padded and scores the clips before and after with the same metric as
eval/evaluate.py (src/clipforge/evaluation.py: norm and hit). Only verdict "fix" changes times;
rejected clips stay in "after" (the pipeline exports them as needs_review), "after_no_reject" drops them.
The raw LLM answer is saved per video, so --rescore replays it through the current critic code.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from clipforge import safe_console  # noqa: E402
from clipforge.config import load_settings  # noqa: E402
from clipforge.evaluation import clean_heatmap, score_clips  # noqa: E402
from clipforge.jobs import Job  # noqa: E402
from clipforge.models import Critique, LlmCritiques, Plan, PlannedClip, ProbeInfo, SourceRef, Transcript  # noqa: E402
from clipforge.stages import boundaries, critic  # noqa: E402
from clipforge.stages.select import LlmUnavailable, ollama_fn, ollama_preflight, prompt_text  # noqa: E402

GOLDEN_DIR = ROOT / "data" / "golden"
VERDICTS = ("ok", "fix", "reject", "skipped")


def mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


# --- pure helpers (tested in tests/test_critic_eval.py) ---------------------

def fixed_span(clip_start: float, clip_end: float, cr: Critique, all_words: list, pad_before: float,
               pad_after: float, duration: float) -> tuple[float, float]:
    """New clip times after the critic, exactly as pipeline.py critic_round: only a fix with times
    changes the clip, changed edges get the boundary pads, an edge the critic kept stays as it is."""
    if cr.verdict != "fix" or cr.start is None or cr.end is None:
        return clip_start, clip_end
    s, e = boundaries.padded(cr.start, cr.end, all_words, pad_before, pad_after, duration)
    s = clip_start if abs(cr.start - clip_start) < 1e-3 else s
    e = clip_end if abs(cr.end - clip_end) < 1e-3 else e
    return s, e


def compare(before: list[tuple[float, float]], after: list[tuple[float, float]], verdicts: list[str],
            heat: list, top_share: float, oracle_window_s: float) -> dict:
    """Metric of evaluate.py (mean norm, hit rate) before and after the critic for one video."""
    sb = score_clips(before, heat, top_share, oracle_window_s)
    sa = score_clips(after, heat, top_share, oracle_window_s)
    out = {"verdicts": {v: verdicts.count(v) for v in VERDICTS}}
    if not sb:
        return out | {"scored": False}
    fixed = [k for k, (b, a) in enumerate(zip(before, after)) if b != a]
    keep = [k for k, v in enumerate(verdicts) if v != "reject"]
    out |= {
        "scored": True,
        "norm_before": mean([s.norm for s in sb]), "norm_after": mean([s.norm for s in sa]),
        "hit_before": mean([float(s.hit) for s in sb]), "hit_after": mean([float(s.hit) for s in sa]),
        "norm_after_no_reject": mean([sa[k].norm for k in keep]),
        "hit_after_no_reject": mean([float(sa[k].hit) for k in keep]),
        "fixed": len(fixed),
        "fixed_norm_before": mean([sb[k].norm for k in fixed]),
        "fixed_norm_after": mean([sa[k].norm for k in fixed]),
        "clip_norms": [[sb[k].norm, sa[k].norm] for k in range(len(sb))],
    }
    return out


def length_changes(before: list[tuple[float, float]], after: list[tuple[float, float]]) -> list[float]:
    """Length change in seconds of each clip whose times changed."""
    return [round((ae - as_) - (be - bs), 3) for (bs, be), (as_, ae) in zip(before, after) if (bs, be) != (as_, ae)]


def summarize(rows: list[dict]) -> dict:
    """Totals over videos: means of per-video values (like evaluate.py) plus counts over all clips."""
    sc = [r for r in rows if r.get("scored")]
    dl = [d for r in rows for d in r.get("length_change_s", [])]
    tot = {v: sum(r.get("verdicts", {}).get(v, 0) for r in rows) for v in VERDICTS}
    fixed_pairs = [p for r in sc for p, (b, a) in zip(r["clip_norms"], zip(r["before"], r["after"]))
                   if b != a]
    nb, na = mean([r["norm_before"] for r in sc]), mean([r["norm_after"] for r in sc])
    return {
        "videos": len(rows), "scored": len(sc), "failed": sum(1 for r in rows if "error" in r),
        "clips": sum(len(r.get("before", [])) for r in rows), "verdicts": tot,
        "fix_asked": sum(r.get("fix_asked", 0) for r in rows),   # LLM said fix (before validation)
        "fix_valid": tot["fix"],                                  # fix that changed times
        "mean_norm_before": nb, "mean_norm_after": na,
        "diff_norm": round(na - nb, 3) if nb is not None and na is not None else None,
        "mean_hit_before": mean([r["hit_before"] for r in sc]), "mean_hit_after": mean([r["hit_after"] for r in sc]),
        "mean_norm_after_no_reject": mean([r["norm_after_no_reject"] for r in sc if r["norm_after_no_reject"] is not None]),
        "fixed_clips_scored": len(fixed_pairs),
        "fixed_norm_before": mean([p[0] for p in fixed_pairs]), "fixed_norm_after": mean([p[1] for p in fixed_pairs]),
        "fixed_better": sum(1 for p in fixed_pairs if p[1] > p[0]),
        "fixed_worse": sum(1 for p in fixed_pairs if p[1] < p[0]),
        "mean_length_change_s": mean(dl), "mean_abs_length_change_s": mean([abs(d) for d in dl]),
        "llm_s_total": round(sum(r.get("llm_s", 0.0) for r in rows), 1),
        "llm_s_mean": mean([r["llm_s"] for r in rows if r.get("llm_s")]),
    }


# --- per video ---------------------------------------------------------------

def find_job(settings, meta: dict) -> Job | None:
    """Same lookup as pipeline.run for a local file (evaluate.py passes meta["file"])."""
    ref = SourceRef(kind="file", value=str(Path(meta["file"]).expanduser().resolve()))
    return Job.find_existing(settings.jobs_dir, ref)


def make_llm(settings):
    """The critic's LLM exactly as critic.run_round builds it, wrapped to keep the raw answer and time."""
    llm = settings.profile["llm"]
    ollama_preflight(settings.ollama_url, llm["model"])
    return ollama_fn(settings.ollama_url, llm, settings.pipeline["select"]["timeout_s"], schema=critic.schema_for(prompt_text(critic.prompt_name(settings.pipeline))))


def run_video(job: Job, settings, clips: list[PlannedClip], llm_fn) -> tuple[dict[str, Critique], list[str], str | None, float]:
    rec: dict = {"raw": None, "s": 0.0}

    def wrapped(prompt: str) -> str:
        t0 = time.perf_counter()
        try:
            rec["raw"] = llm_fn(prompt)
        finally:
            rec["s"] = time.perf_counter() - t0
        return rec["raw"]

    items = [(c, [], c.start, c.end) for c in clips]
    got, warn = critic.run_round(job, settings, items, llm_fn=wrapped, log=lambda m: print(m, flush=True))
    return got, warn, rec["raw"], round(rec["s"], 1)


def fix_asked(raw: str | None, n: int) -> int:
    if not raw:
        return 0
    try:
        return sum(1 for c in critic.parse_critiques(raw, n).values() if c.verdict == "fix")
    except ValueError:
        return 0


def score_video(row: dict, job: Job, settings, clips: list[PlannedClip], got: dict[str, Critique],
                heat: list, st: dict) -> dict:
    p = settings.pipeline
    b = p["boundaries"]
    tr = job.load_model("transcript.json", Transcript)
    all_words = [w for s in tr.segments for w in s.words]
    dur = job.load_model("probe.json", ProbeInfo).duration_s
    before = [(c.start, c.end) for c in clips]
    crs = [got.get(c.clip_id, Critique(verdict="skipped")) for c in clips]
    after = [fixed_span(c.start, c.end, cr, all_words, b["pad_before_s"], b["pad_after_s"], dur)
             for c, cr in zip(clips, crs)]
    verdicts = [cr.verdict for cr in crs]
    row.update(compare(before, after, verdicts, heat, st["top_share"], st["oracle_window_s"]))
    row.update({"before": before, "after": after, "length_change_s": length_changes(before, after),
                "critiques": {cid: cr.model_dump() for cid, cr in got.items()}})
    return row


def golden_videos(cfg: dict) -> list[tuple[dict, dict]]:
    out = []
    for v in cfg["video"]:
        mp = GOLDEN_DIR / f"{v['id']}.json"
        if mp.exists():
            out.append((v, json.loads(mp.read_text(encoding="utf-8"))))
    return out


def print_table(rows: list[dict], summary: dict, out: Path | None) -> None:
    f = lambda x: "  -  " if x is None else f"{x:.2f}"  # noqa: E731
    print("\n id            ok fix rej skip  norm before->after   hits before->after  llm")
    for r in rows:
        if "error" in r:
            print(f" {r['id']:13} FAILED {r['error'][:60]}")
            continue
        v = r.get("verdicts", {})
        line = f" {r['id']:13} {v.get('ok', 0):2} {v.get('fix', 0):3} {v.get('reject', 0):3} {v.get('skipped', 0):4}  "
        if r.get("scored"):
            line += f"{f(r['norm_before'])} -> {f(r['norm_after'])}        {f(r['hit_before'])} -> {f(r['hit_after'])}"
        else:
            line += "  (no heatmap)                          "
        print(line + f"  {r.get('llm_s', 0):.0f}s")
    s = summary
    print(f"\n MEAN norm {s['mean_norm_before']} -> {s['mean_norm_after']} (diff {s['diff_norm']}), "
          f"without rejects {s['mean_norm_after_no_reject']};  hits {s['mean_hit_before']} -> {s['mean_hit_after']}")
    print(f" verdicts {s['verdicts']}, fix asked {s['fix_asked']}, valid {s['fix_valid']}; fixed clips norm "
          f"{s['fixed_norm_before']} -> {s['fixed_norm_after']} (better {s['fixed_better']}, worse {s['fixed_worse']}); "
          f"length change {s['mean_length_change_s']} s (abs {s['mean_abs_length_change_s']} s)")
    print(f" LLM {s['llm_s_total']} s total, {s['llm_s_mean']} s per video, {s['scored']}/{s['videos']} videos scored"
          + (f"  ->  {out}" if out else ""))


def main() -> None:
    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="at most N videos")
    ap.add_argument("--prompt", default=None, help="critic prompt name, e.g. critic_v1")
    ap.add_argument("--profile", default="fast")
    ap.add_argument("--only-heat", action="store_true", help="skip videos without heatmap (no LLM call for them)")
    ap.add_argument("--only", nargs="*", default=None, help="video ids")
    ap.add_argument("--rescore", type=Path, default=None, help="result JSON: replay saved LLM answers, no LLM")
    args = ap.parse_args()

    cfg = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    st = cfg["settings"]
    old = None
    if args.rescore:
        old = json.loads(args.rescore.read_text(encoding="utf-8"))
        args.prompt = args.prompt or old["summary"]["prompt"]
        args.profile = old["summary"].get("profile", args.profile)
    settings = load_settings(args.profile, ROOT / "data" / "eval", use_local=False)
    if args.prompt:
        settings.pipeline.setdefault("critic", {})["prompt"] = args.prompt
    prompt = critic.prompt_name(settings.pipeline)
    saved = {r["id"]: r for r in old["videos"]} if old else {}

    llm_fn = None
    if not old:
        try:
            llm_fn = make_llm(settings)
        except LlmUnavailable as e:
            print(f"LLM not available: {e}")
            return

    rows = []
    for v, meta in golden_videos(cfg):
        vid = v["id"]
        if args.only and vid not in args.only:
            continue
        if old and vid not in saved:
            continue
        heat = clean_heatmap(meta.get("heatmap") or [], st["ignore_first_s"])
        if args.only_heat and not heat:
            continue
        if args.limit is not None and len(rows) >= args.limit:
            break
        job = find_job(settings, meta)
        if job is None or not job.path("plan.json").exists():
            print(f"{vid}: no job with plan.json in {settings.jobs_dir}, run eval/evaluate.py first")
            continue
        clips = [c for c in Plan.model_validate_json(job.path("plan.json").read_text(encoding="utf-8")).clips
                 if c.part is None]
        if not clips:
            continue
        try:
            heat_used = bool(json.loads(job.path("heatmap.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            heat_used = None
        row = {"id": vid, "kind": v["kind"], "lang": v["lang"], "job": job.dir.name, "heatmap_in_plan": heat_used}
        print(f"\n=== {vid} ({v['kind']}, {v['lang']}) {len(clips)} clip(s)  job {job.dir.name}", flush=True)
        try:
            if old:
                raw = saved[vid].get("raw")
                if raw is None:   # LLM failed then: nothing to replay
                    got, warn, s = {c.clip_id: Critique(verdict="skipped") for c in clips}, ["no saved answer"], 0.0
                else:
                    got, warn, _, _ = run_video(job, settings, clips, lambda _p, raw=raw: raw)
                    s = saved[vid].get("llm_s", 0.0)
            else:
                got, warn, raw, s = run_video(job, settings, clips, llm_fn)
            row.update({"raw": raw, "llm_s": s, "warnings": warn, "fix_asked": fix_asked(raw, len(clips))})
            score_video(row, job, settings, clips, got, heat, st)
        except Exception as e:  # noqa: BLE001 - one bad video must not stop the measurement
            print(f"  FAILED: {e}")
            row["error"] = str(e)[:300]
        for w in row.get("warnings", []):
            print(f"  warning: {w}")
        rows.append(row)

    summary = {"prompt": prompt, "profile": settings.profile_name, "only_heat": args.only_heat,
               "rescored_from": str(args.rescore) if args.rescore else None,
               "settings": {k: st[k] for k in ("ignore_first_s", "top_share", "oracle_window_s")},
               **summarize(rows)}
    stamp = f"{datetime.now():%Y%m%d-%H%M}"
    out = ROOT / "eval" / "results" / f"{stamp}_critic_{prompt}{'_rescore' if old else ''}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "videos": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print_table(rows, summary, out)


if __name__ == "__main__":
    main()
