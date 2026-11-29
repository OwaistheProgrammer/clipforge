"""Speed test for the select stage: replays the real prompt of a job with different Ollama settings.

Example:
  uv run python benchmarks/bench_select.py data/jobs/<job-id> --num-ctx 32768
  uv run python benchmarks/bench_select.py data/jobs/<job-id> --num-ctx 0      (0 = sized to the prompt)
  uv run python benchmarks/bench_select.py data/jobs/<job-id> --no-schema
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import httpx
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from clipforge.config import load_settings  # noqa: E402
from clipforge.models import LlmSelection, Transcript  # noqa: E402
from clipforge.stages import select  # noqa: E402


class MinFreeRam(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.min_gb = 99.0
        self.stop = False

    def run(self) -> None:
        while not self.stop:
            self.min_gb = min(self.min_gb, psutil.virtual_memory().available / 1e9)
            time.sleep(0.5)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", type=Path)
    ap.add_argument("--num-ctx", type=int, default=32768, help="0 = prompt size + 2048")
    ap.add_argument("--no-schema", action="store_true")
    ap.add_argument("--num-thread", type=int, default=0, help="CPU threads for Ollama (0 = Ollama default)")
    ap.add_argument("--prompt", default=None, help="prompt name, e.g. select_v2 (default from config)")
    ap.add_argument("--block-s", type=float, default=None, help="block length for the LLM (default from config)")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    s = load_settings(use_local=False)
    p, llm = s.pipeline, s.profile["llm"]
    tr = Transcript.model_validate_json((args.job / "transcript.json").read_text(encoding="utf-8"))
    prompt_name = args.prompt or p["select"]["prompt"]
    block_s = p["select"].get("block_s", 0.0) if args.block_s is None else args.block_s
    units = select.make_blocks(tr.segments, block_s)[0] if block_s > 0 else tr.segments
    n = 3 if prompt_name == "select_v1" else select.max_moments(tr, p["clips"])
    prompt = select.build_prompt(select.prompt_text(prompt_name), units, n,
                                 p["clips"]["min_s"], p["clips"]["max_s"], tr.language, p["select"]["reason_language"],
                                 compact=block_s > 0)
    est = int(len(prompt) / p["select"]["chars_per_token"])
    num_ctx = args.num_ctx or ((est + 2048) // 1024 + 1) * 1024
    body = {"model": llm["model"], "messages": [{"role": "user", "content": prompt}], "stream": False,
            "think": False, "keep_alive": 0,
            "options": {"num_ctx": num_ctx, "temperature": llm.get("temperature", 0.2)}}
    if not args.no_schema:
        body["format"] = LlmSelection.model_json_schema()
    if args.num_thread:
        body["options"]["num_thread"] = args.num_thread

    ram = MinFreeRam()
    ram.start()
    t0 = time.perf_counter()
    r = httpx.post(f"{s.ollama_url}/api/chat", json=body, timeout=1800)
    total = time.perf_counter() - t0
    ram.stop = True
    if r.status_code != 200:
        sys.exit(f"ollama error {r.status_code}: {r.text[:500]}")
    d = r.json()
    res = {
        "prompt": prompt_name, "block_s": block_s, "units": len(units),
        "num_ctx": num_ctx, "schema": not args.no_schema, "num_thread": args.num_thread or "default", "prompt_chars": len(prompt), "est_tokens": est,
        "total_s": round(total, 1),
        "load_s": round(d.get("load_duration", 0) / 1e9, 1),
        "prompt_tokens": d.get("prompt_eval_count"),
        "prompt_s": round(d.get("prompt_eval_duration", 0) / 1e9, 1),
        "prompt_tok_s": round(d.get("prompt_eval_count", 0) / max(d.get("prompt_eval_duration", 1) / 1e9, 1e-9), 1),
        "gen_tokens": d.get("eval_count"),
        "gen_s": round(d.get("eval_duration", 0) / 1e9, 1),
        "gen_tok_s": round(d.get("eval_count", 0) / max(d.get("eval_duration", 1) / 1e9, 1e-9), 1),
        "min_free_ram_gb": round(ram.min_gb, 1),
    }
    print(json.dumps(res))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({**res, "answer": d["message"]["content"]}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
