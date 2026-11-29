"""Run ClipForge on the golden set and score the chosen clips.

  uv run python eval/evaluate.py                          # all fetched videos, full pipeline
  uv run python eval/evaluate.py --select-only --label v3 --prompt select_v3
  uv run python eval/evaluate.py --select-only --use-heatmap --label v3_heat --prompt select_v3

Score per clip (see src/clipforge/evaluation.py):
  norm = mean "most replayed" heat in the clip / best possible window (0-1, higher is better)
  hit  = clip overlaps one of the top 10% heatmap segments
  random = the same for random clips of the same lengths (the bar to beat)
  recall_good = share of user-rated good moments found (when ratings exist)
With --use-heatmap the pipeline sees the heatmap it is scored on: this measures how well the
heatmap is used (upper bound about 0.73 for the plain top windows), not taste without it.
Audio-only golden videos are always select-only. Results go to eval/results/<time>_<label>.json.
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
from clipforge import pipeline, safe_console  # noqa: E402
from clipforge.config import load_settings  # noqa: E402
from clipforge.evaluation import clean_heatmap, random_expectation, recall_good, score_clips  # noqa: E402
from clipforge.models import Manifest, Plan  # noqa: E402

GOLDEN_DIR = ROOT / "data" / "golden"


def mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


def main() -> None:
    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", nargs="*", default=None, help="video ids")
    ap.add_argument("--select-only", action="store_true", help="stop after choosing clips (no rendering)")
    ap.add_argument("--use-heatmap", action="store_true", help="give the pipeline the YouTube heatmap")
    ap.add_argument("--prompt", default=None, help="select prompt name, e.g. select_v3")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE",
                    help="override config/pipeline.toml, e.g. signals.weights.laugh=1.0")
    args = ap.parse_args()

    cfg = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    st = cfg["settings"]
    settings = load_settings(args.profile, ROOT / "data" / "eval", use_local=False)
    if args.prompt:
        settings.pipeline["select"]["prompt"] = args.prompt
    for item in args.set:
        key, value = item.split("=", 1)
        *path, last = key.split(".")
        node = settings.pipeline
        for part in path:
            node = node[part]
        try:
            node[last] = tomllib.loads(f"v = {value}")["v"]
        except tomllib.TOMLDecodeError:   # bare word (PowerShell drops quotes): keep as string
            node[last] = value
    rows = []
    for v in cfg["video"]:
        vid = v["id"]
        if args.only and vid not in args.only:
            continue
        meta_path = GOLDEN_DIR / f"{vid}.json"
        if not meta_path.exists():
            print(f"{vid}: not fetched, run eval/fetch.py first")
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        print(f"\n=== {vid} ({v['kind']}, {v['lang']}) {meta.get('title')}", flush=True)
        t0 = time.perf_counter()
        try:
            job_dir = pipeline.run(meta["file"], settings, log=lambda m: print(m, flush=True),
                                   heatmap=meta.get("heatmap") if args.use_heatmap else None,
                                   title=meta.get("title"), stop_after="scores" if args.select_only else None)
        except Exception as e:  # noqa: BLE001 - one bad video must not stop the evaluation
            print(f"  FAILED: {e}")
            rows.append({"id": vid, "kind": v["kind"], "lang": v["lang"], "error": str(e)[:300]})
            continue
        plan = Plan.model_validate_json((job_dir / "plan.json").read_text(encoding="utf-8"))
        man = Manifest.model_validate_json((job_dir / "manifest.json").read_text(encoding="utf-8"))
        spans = [(c.start, c.end) for c in plan.clips]
        heat = clean_heatmap(meta.get("heatmap", []), st["ignore_first_s"])
        scores = score_clips(spans, heat, st["top_share"], st["oracle_window_s"])
        rnd = random_expectation(heat, [e - s for s, e in spans], st["top_share"], st["oracle_window_s"])
        good = [tuple(g) for g in v.get("good", [])]
        rows.append({
            "id": vid, "kind": v["kind"], "lang": v["lang"],
            "clips": [{"start": c.start, "end": c.end, "title": c.title, "score": c.score,
                       **({"heat": s.heat, "norm": s.norm, "lift": s.lift, "hit": s.hit} if s else {})}
                      for c, s in zip(plan.clips, scores or [None] * len(plan.clips))],
            "norm": mean([s.norm for s in scores]) if scores else None,
            "hit_rate": mean([float(s.hit) for s in scores]) if scores else None,
            "random_norm": round(rnd[0], 3) if rnd else None,
            "random_hit": round(rnd[1], 3) if rnd else None,
            "recall_good": recall_good(spans, good),
            "stage_seconds": {k: r.duration_s for k, r in man.stages.items()},
            "wall_s": round(time.perf_counter() - t0, 1),
        })

    scored = [r for r in rows if r.get("norm") is not None]
    summary = {
        "label": args.label, "profile": settings.profile_name, "prompt": settings.pipeline["select"]["prompt"],
        "select_only": args.select_only, "use_heatmap": args.use_heatmap, "overrides": args.set,
        "videos": len(rows), "scored": len(scored), "failed": sum(1 for r in rows if "error" in r),
        "mean_norm": mean([r["norm"] for r in scored]),
        "mean_hit_rate": mean([r["hit_rate"] for r in scored]),
        "random_norm": mean([r["random_norm"] for r in scored if r["random_norm"] is not None]),
        "random_hit_rate": mean([r["random_hit"] for r in scored if r["random_hit"] is not None]),
    }
    out = ROOT / "eval" / "results" / f"{datetime.now():%Y%m%d-%H%M}_{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "videos": rows}, indent=1, ensure_ascii=False), encoding="utf-8")

    print("\n id            kind              lang  norm  rand  hits  time")
    for r in rows:
        if "error" in r:
            print(f" {r['id']:13} {r['kind']:17} {r['lang']:4}  FAILED")
            continue
        f = lambda x: "  -  " if x is None else f"{x:.2f}"  # noqa: E731
        print(f" {r['id']:13} {r['kind']:17} {r['lang']:4}  {f(r['norm'])}  {f(r['random_norm'])}  "
              f"{f(r['hit_rate'])}  {r['wall_s']:.0f}s")
    print(f"\n MEAN norm {summary['mean_norm']} (random {summary['random_norm']})  "
          f"hit rate {summary['mean_hit_rate']} (random {summary['random_hit_rate']})  "
          f"{summary['scored']} videos  ->  {out}")


if __name__ == "__main__":
    main()
