"""Compare Whisper benchmark outputs against a reference transcript.

WER = word error rate against the reference (lower is better).
Timing = median and 90th percentile |start difference| of aligned words (seconds).
The reference is itself a model output, so this measures agreement, not truth.

Usage:
  uv run python benchmarks/compare_whisper.py --ref benchmarks/results/w_fw_turbo_cpu.json benchmarks/results/w_*.json
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
from pathlib import Path

import numpy as np


def norm(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def tokens(result: dict) -> list[str]:
    src = [w["w"] for w in result["words"]] if result.get("words") else result.get("text", "").split()
    return [t for t in (norm(w) for w in src) if t]


def wer(ref: list[str], hyp: list[str]) -> float:
    d = np.arange(len(hyp) + 1)
    for i, r in enumerate(ref, 1):
        prev, d[0] = d.copy(), i
        for j, h in enumerate(hyp, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (r != h))
    return d[-1] / max(len(ref), 1)


def timing(ref: dict, hyp: dict) -> tuple[float | None, float | None]:
    if not hyp.get("words"):
        return None, None
    rw = [(norm(w["w"]), w["start"]) for w in ref["words"] if norm(w["w"])]
    hw = [(norm(w["w"]), w["start"]) for w in hyp["words"] if norm(w["w"])]
    sm = difflib.SequenceMatcher(a=[x[0] for x in rw], b=[x[0] for x in hw], autojunk=False)
    diffs = [abs(rw[b.a + k][1] - hw[b.b + k][1]) for b in sm.get_matching_blocks() for k in range(b.size)]
    if not diffs:
        return None, None
    return float(np.median(diffs)), float(np.percentile(diffs, 90))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", type=Path, required=True)
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args()

    ref = json.loads(args.ref.read_text(encoding="utf-8"))
    ref_tok = tokens(ref)
    print(f"{'file':32} {'rtf':>6} {'WER':>6} {'t_med':>6} {'t_p90':>6} words")
    for f in sorted(set(args.files)):
        r = json.loads(f.read_text(encoding="utf-8"))
        if not r.get("ok"):
            continue
        med, p90 = timing(ref, r)
        fmt = lambda x: f"{x:6.2f}" if x is not None else "     -"
        print(f"{f.stem:32} {r['rtf']:6.3f} {wer(ref_tok, tokens(r)):6.3f} {fmt(med)} {fmt(p90)} {len(r.get('words', []))}")


if __name__ == "__main__":
    main()
