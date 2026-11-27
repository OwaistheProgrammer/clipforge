"""Benchmark an LLM served by Ollama on a realistic clip-selection prompt.

Measures prompt processing speed, generation speed, load time, lowest free
system RAM during the run, and whether the answer is valid JSON for our schema.

Usage:
  uv run python benchmarks/bench_llm.py --model qwen3.6:35b-a3b --transcript benchmarks/results/w_fw_turbo_cpu.json --gpu-layers 0
  (--gpu-layers 0 = CPU only, 999 = offload everything to the GPU if available)
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from pathlib import Path

import httpx
import psutil
from pydantic import BaseModel, Field, ValidationError

OLLAMA = "http://127.0.0.1:11434"


class Candidate(BaseModel):
    start_seg: int = Field(ge=0)
    end_seg: int = Field(ge=0)
    title: str
    reason: str
    score: int = Field(ge=0, le=100)


class Selection(BaseModel):
    candidates: list[Candidate]


PROMPT = """You select the best short-form clips (20-60 seconds) from a video transcript.
The transcript is a list of numbered sentences: [id] (start-end seconds) text.
Pick exactly 3 non-overlapping clips that work without extra context, have a strong hook
in the first seconds and a clear payoff. Answer only with JSON:
{{"candidates": [{{"start_seg": int, "end_seg": int, "title": str, "reason": str, "score": 0-100}}]}}

Transcript:
{transcript}"""


def sentences_from_words(words: list[dict], max_len_s: float = 12.0) -> list[dict]:
    """Group words into sentence-like units (split on . ! ? or long units)."""
    units, cur = [], []
    for w in words:
        cur.append(w)
        ends = w["w"].endswith((".", "!", "?"))
        if ends or (cur[-1]["end"] - cur[0]["start"]) > max_len_s:
            units.append(cur)
            cur = []
    if cur:
        units.append(cur)
    return [{"id": i, "start": u[0]["start"], "end": u[-1]["end"], "text": " ".join(x["w"] for x in u)}
            for i, u in enumerate(units)]


def build_transcript(units: list[dict], repeat: int) -> str:
    lines, n = [], 0
    for r in range(repeat):  # repeat only to simulate longer inputs for speed tests
        offset = r * (units[-1]["end"] + 1)
        for u in units:
            lines.append(f"[{n}] ({u['start'] + offset:.1f}-{u['end'] + offset:.1f}) {u['text']}")
            n += 1
    return "\n".join(lines)


class MinFreeRam:
    def __init__(self) -> None:
        self.min_avail = psutil.virtual_memory().available
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.min_avail = min(self.min_avail, psutil.virtual_memory().available)
            time.sleep(0.25)

    def __enter__(self) -> "MinFreeRam":
        self._t.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._t.join()


def run(model: str, prompt: str, gpu_layers: int, num_ctx: int) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,  # thinking output breaks JSON and costs time
        "format": Selection.model_json_schema(),
        "keep_alive": 0,  # unload right after the answer to free RAM
        "options": {"temperature": 0.2, "num_ctx": num_ctx, "num_gpu": gpu_layers},
    }
    with MinFreeRam() as ram:
        t0 = time.perf_counter()
        r = httpx.post(f"{OLLAMA}/api/chat", json=body, timeout=1800)
        wall = time.perf_counter() - t0
    r.raise_for_status()
    d = r.json()
    content = d["message"]["content"]
    try:
        sel = Selection.model_validate_json(content)
        valid, n = True, len(sel.candidates)
    except ValidationError:
        valid, n = False, 0
    ns = 1e9
    return {
        "model": model, "gpu_layers": gpu_layers, "num_ctx": num_ctx, "wall_s": round(wall, 1),
        "load_s": round(d.get("load_duration", 0) / ns, 1),
        "prompt_tokens": d.get("prompt_eval_count"),
        "prompt_tok_s": round(d.get("prompt_eval_count", 0) / max(d.get("prompt_eval_duration", 1) / ns, 1e-9), 1),
        "gen_tokens": d.get("eval_count"),
        "gen_tok_s": round(d.get("eval_count", 0) / max(d.get("eval_duration", 1) / ns, 1e-9), 1),
        "min_free_ram_gb": round(ram.min_avail / 2**30, 1),
        "valid_json": valid, "n_candidates": n, "answer": content[:2000],
    }


LMSTUDIO = "http://127.0.0.1:1234"


def run_lmstudio(model: str, prompt: str) -> dict:
    """LM Studio REST API (model must already be loaded with `lms load`)."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt + "\n/no_think"}],
        "temperature": 0.2,
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "selection", "strict": True, "schema": Selection.model_json_schema()}},
    }
    with MinFreeRam() as ram:
        t0 = time.perf_counter()
        r = httpx.post(f"{LMSTUDIO}/api/v0/chat/completions", json=body, timeout=1800)
        wall = time.perf_counter() - t0
    r.raise_for_status()
    d = r.json()
    content = d["choices"][0]["message"]["content"]
    try:
        n = len(Selection.model_validate_json(content).candidates)
        valid = True
    except ValidationError:
        valid, n = False, 0
    stats, usage = d.get("stats", {}), d.get("usage", {})
    ttft = stats.get("time_to_first_token") or 0
    return {
        "model": model, "backend": "lmstudio", "wall_s": round(wall, 1),
        "prompt_tokens": usage.get("prompt_tokens"),
        "prompt_tok_s": round(usage.get("prompt_tokens", 0) / ttft, 1) if ttft else None,
        "gen_tokens": usage.get("completion_tokens"),
        "gen_tok_s": round(stats.get("tokens_per_second", 0), 1),
        "min_free_ram_gb": round(ram.min_avail / 2**30, 1),
        "valid_json": valid, "n_candidates": n, "answer": content[:2000],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["ollama", "lmstudio"], default="ollama")
    ap.add_argument("--model", required=True)
    ap.add_argument("--transcript", type=Path, required=True)
    ap.add_argument("--gpu-layers", type=int, default=0)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--num-ctx", type=int, default=16384)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    words = json.loads(args.transcript.read_text(encoding="utf-8"))["words"]
    prompt = PROMPT.format(transcript=build_transcript(sentences_from_words(words), args.repeat))
    try:
        if args.backend == "ollama":
            res = run(args.model, prompt, args.gpu_layers, args.num_ctx)
        else:
            res = run_lmstudio(args.model, prompt)
        res["ok"] = True
    except Exception as exc:
        res = {"model": args.model, "gpu_layers": args.gpu_layers, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    res["repeat"] = args.repeat
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "answer"}))


if __name__ == "__main__":
    main()
