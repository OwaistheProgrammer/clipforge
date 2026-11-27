"""Run ClipForge on the golden set and score the chosen clips.

  uv run python eval/evaluate.py                    # all fetched videos, default profile
  uv run python eval/evaluate.py --profile fast --label test1 --only k9LRyn0sMGQ

Score per clip (see src/clipforge/evaluation.py):
  norm = mean "most replayed" heat in the clip / best possible window (0-1, higher is better)
  hit  = clip overlaps one of the top 10% heatmap segments
  recall_good = share of user-rated good moments found (when ratings exist)
Results go to eval/results/<time>_<label>.json; the stage cache makes repeat runs fast.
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
from clipforge import pipeline  # noqa: E402
from clipforge.config import load_settings  # noqa: E402
from clipforge.evaluation import clean_heatmap, recall_good, score_clips  # noqa: E402
from clipforge.models import Manifest, Results  # noqa: E402

GOLDEN_DIR = ROOT / "data" / "golden"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", nargs="*", default=None, help="video ids")
    args = ap.parse_args()

    cfg = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    st = cfg["settings"]
    settings = load_settings(args.profile, ROOT / "data" / "eval")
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
        print(f"\n=== {vid} ({v['kind']}, {v['lang']}) {meta.get('title')}")
        t0 = time.perf_counter()
        try:
            job_dir = pipeline.run(meta["file"], settings, log=lambda m: print(m, flush=True))
        except Exception as e:  # noqa: BLE001 - one bad video must not stop the evaluation
            print(f"  FAILED: {e}")
            rows.append({"id": vid, "kind": v["kind"], "lang": v["lang"], "error": str(e)[:300]})
            continue
        res = Results.model_validate_json((job_dir / "results.json").read_text(encoding="utf-8"))
        man = Manifest.model_validate_json((job_dir / "manifest.json").read_text(encoding="utf-8"))
        spans = [(c.start, c.end) for c in res.clips]
        heat = clean_heatmap(meta.get("heatmap", []), st["ignore_first_s"])
        scores = score_clips(spans, heat, st["top_share"], st["oracle_window_s"])
        good = [tuple(g) for g in v.get("good", [])]
        rows.append({
            "id": vid, "kind": v["kind"], "lang": v["lang"], "detected_lang": res.language,
            "clips": [{"start": c.start, "end": c.end, "title": c.title, "llm_score": c.score,
                       **({"heat": s.heat, "norm": s.norm, "lift": s.lift, "hit": s.hit} if s else {})}
                      for c, s in zip(res.clips, scores or [None] * len(res.clips))],
            "norm": round(sum(s.norm for s in scores) / len(scores), 3) if scores else None,
            "hit_rate": round(sum(s.hit for s in scores) / len(scores), 3) if scores else None,
            "recall_good": recall_good(spans, good),
            "stage_seconds": {k: r.duration_s for k, r in man.stages.items()},
            "wall_s": round(time.perf_counter() - t0, 1),
            "warnings": res.warnings,
        })

    scored = [r for r in rows if r.get("norm") is not None]
    summary = {
        "label": args.label, "profile": settings.profile_name, "videos": len(rows),
        "failed": sum(1 for r in rows if "error" in r),
        "mean_norm": round(sum(r["norm"] for r in scored) / len(scored), 3) if scored else None,
        "mean_hit_rate": round(sum(r["hit_rate"] for r in scored) / len(scored), 3) if scored else None,
    }
    out = ROOT / "eval" / "results" / f"{datetime.now():%Y%m%d-%H%M}_{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "videos": rows}, indent=1, ensure_ascii=False), encoding="utf-8")

    print("\n id            kind              lang  norm  hits  time")
    for r in rows:
        if "error" in r:
            print(f" {r['id']:13} {r['kind']:17} {r['lang']:4}  FAILED")
        else:
            n = "  -  " if r["norm"] is None else f"{r['norm']:.2f}"
            h = "  -  " if r["hit_rate"] is None else f"{r['hit_rate']:.2f}"
            print(f" {r['id']:13} {r['kind']:17} {r['lang']:4}  {n}  {h}  {r['wall_s']:.0f}s")
    print(f"\n MEAN norm {summary['mean_norm']}  hit rate {summary['mean_hit_rate']}  ->  {out}")


if __name__ == "__main__":
    main()
