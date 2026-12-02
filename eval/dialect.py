"""Swiss German (Mundart) test: how well does Whisper understand dialect? Standard German
snippets (lang "de") can be added the same way as a baseline; score groups by language.

  uv run python eval/dialect.py prepare   # cut 30 s per gsw golden video, write text files to correct
  uv run python eval/dialect.py score     # word error rate of each Whisper model against the corrected texts

prepare writes data/dialect/<name>.mp3 (to listen) and eval/dialect/<name>.txt. The text file starts
with what Whisper hears today; the user corrects it to what is really said, written in standard German
(the way our subtitles should read), and sets the line "status: checked".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from clipforge.text import join_words  # noqa: E402

AUDIO_DIR = ROOT / "data" / "dialect"
TEXT_DIR = ROOT / "eval" / "dialect"
SR = 16000
SNIPPET_S = 30


def latest_transcript(vid: str) -> dict | None:
    found = None
    for sj in sorted((ROOT / "data" / "eval" / "jobs").glob("*/source.json")):
        if Path(json.loads(sj.read_text(encoding="utf-8"))["path"]).stem == vid and (sj.parent / "transcript.json").exists():
            found = json.loads((sj.parent / "transcript.json").read_text(encoding="utf-8"))
    return found


def best_window(words: list[dict], duration: float) -> float:
    """Start (on a word) of the 30 s window with the most words, away from start and end."""
    starts = [w["start"] for w in words if 60 <= w["start"] <= duration - 60 - SNIPPET_S] or [w["start"] for w in words]
    return max(starts, key=lambda s: sum(1 for w in words if s <= w["start"] and w["end"] <= s + SNIPPET_S))


def prepare() -> None:
    g = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    for v in g["video"]:
        if v["lang"] != "gsw":
            continue
        meta = json.loads((ROOT / "data" / "golden" / f"{v['id']}.json").read_text(encoding="utf-8"))
        tr = latest_transcript(v["id"])
        if tr is None:
            print(f"{v['id']}: no transcript yet, run eval/evaluate.py first")
            continue
        words = [w for s in tr["segments"] for w in s["words"]]
        start = round(best_window(words, words[-1]["end"]), 2)
        name = f"{v['id']}_{int(start)}"
        txt = TEXT_DIR / f"{name}.txt"
        if txt.exists():
            print(f"{name}: already there")
            continue
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(SNIPPET_S), "-i", meta["file"],
                        "-vn", "-ac", "1", "-b:a", "96k", str(AUDIO_DIR / f"{name}.mp3")], check=True)
        heard = join_words([w["w"] for w in words if start <= w["start"] and w["end"] <= start + SNIPPET_S])
        txt.write_text(
            f"# {meta.get('title')}\n# file: data/dialect/{name}.mp3  (start {start} s in the video)\n"
            "# Listen and correct the text below to what is really said, in standard German.\n"
            "# Then change 'status: todo' to 'status: checked'. Lines starting with # are ignored.\n"
            f"source: {rel(meta['file'])}\nstart: {start}\nstatus: todo\n\n{heard}\n", encoding="utf-8")
        print(f"{name}: data/dialect/{name}.mp3 + eval/dialect/{name}.txt")


def rel(file: str) -> str:
    """Path inside the project as data/... (no user folder in the checked-in texts)."""
    try:
        return Path(file).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return file


def read_ref(path: Path) -> dict:
    head, body = {}, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        m = re.match(r"^(source|start|status):\s*(.*)$", line)
        if m and not body:
            head[m.group(1)] = m.group(2).strip()
        elif line.strip() or body:
            body.append(line)
    head["text"] = " ".join(body).strip()
    return head


def norm_tokens(text: str) -> list[str]:
    return [t for t in (re.sub(r"[^\w']", "", w.lower()) for w in text.split()) if t]


def wer(ref: list[str], hyp: list[str]) -> float:
    d = np.arange(len(hyp) + 1)
    for i, r in enumerate(ref, 1):
        prev, d[0] = d.copy(), i
        for j, h in enumerate(hyp, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (r != h))
    return float(d[-1] / max(len(ref), 1))


def load_audio(src: str, start: float) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(SNIPPET_S), "-i", src, "-vn", "-ac", "1",
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def score(models: list[str]) -> None:
    from clipforge.stages import transcribe as t

    refs = {p.stem: read_ref(p) for p in sorted(TEXT_DIR.glob("*.txt"))}
    todo = [k for k, r in refs.items() if r.get("status") != "checked"]
    refs = {k: r for k, r in refs.items() if r.get("status") == "checked"}
    if todo:
        print(f"not checked yet (skipped): {', '.join(todo)}")
    if not refs:
        print("no checked texts, nothing to score")
        return
    table: dict[str, list[float]] = {}
    for name, r in refs.items():
        src = Path(r["source"])
        audio = load_audio(str(src if src.is_absolute() else ROOT / src), float(r["start"]))
        ref = norm_tokens(r["text"])
        for m in models:
            engine, model, dev = m.split(":")
            if engine == "ov":
                res, _, _ = t.transcribe_openvino(audio, model, dev, 600, 15, log=lambda *_: None, language="de")
                hyp = [w[0] for w in res.get(0, [])]
            else:
                parts, _ = t.faster_whisper_raw([audio], model, language="de")
                hyp = [w[0] for w in parts[0]]
            e = wer(ref, norm_tokens(join_words([h.strip() for h in hyp])))
            table.setdefault(m, []).append(e)
            print(f"  {name:22} {m:45} WER {e:.2f}", flush=True)
    g = tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))
    lang_of = {v["id"]: v["lang"] for v in g["video"]}
    langs = [lang_of.get(name.rsplit("_", 1)[0], "?") for name in refs]
    print("\nmean word error rate (lower is better):")
    for m, errs in sorted(table.items(), key=lambda kv: np.mean(kv[1])):
        by = {lg: np.mean([e for e, x in zip(errs, langs) if x == lg]) for lg in sorted(set(langs))}
        print(f"  {m:45} {np.mean(errs):.2f}  ({len(errs)} snippets)  " + "  ".join(f"{k} {v:.2f}" for k, v in by.items()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "score"])
    ap.add_argument("--models", nargs="*", default=["ov:whisper-large-v3-turbo-int8-ov:GPU",
                                                    "ov:whisper-small-int8-ov:GPU",
                                                    "fw:large-v3-turbo:CPU"])
    args = ap.parse_args()
    prepare() if args.cmd == "prepare" else score(args.models)


if __name__ == "__main__":
    main()
