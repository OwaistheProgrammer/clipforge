"""Does the reaction signal (sudden loudness, AutoClip idea) find the most replayed parts?

Golden set videos with a heatmap: 40-s windows every 5 s (as eval/ranker.py), pick the 5 best windows by a
signal, score them against the heatmap (norm, 1 = as good as the best windows). Compared with random and
laughter (from the golden features of eval/ranker.py prepare).

    uv run python eval/reaction_eval.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from ranker import GOLDEN, load_set, score_video  # noqa: E402  (eval/ranker.py)

from clipforge.ranker import W  # noqa: E402
from clipforge.stages.signals import reaction_series  # noqa: E402
from clipforge.tools import _exe  # noqa: E402


def audio_16k(vid: str) -> np.ndarray | None:
    src = next((p for p in (GOLDEN / f"{vid}.m4a", GOLDEN / f"{vid}.mp4") if p.exists()), None)
    if src is None:
        return None
    raw = subprocess.run([_exe("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", str(src), "-ac", "1",
                          "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768


def window_max(series: list[float], starts: np.ndarray) -> np.ndarray:
    s = np.asarray(series, dtype=np.float32)
    return np.array([s[int(a):int(a) + W].max() if int(a) < len(s) else 0.0 for a in starts])


def main() -> None:
    gold = load_set(True)
    rng = np.random.default_rng(0)
    heat: dict = {}
    res: dict[str, list[float]] = {"random": [], "laugh": [], "reaction": [], "laugh+reaction": []}
    for v in gold:
        a = audio_16k(v["vid"])
        if a is None:
            continue
        react = window_max(reaction_series(a), v["starts"]) + rng.random(len(v["y"])) * 1e-6
        laugh = v["cheap"][:, list(v["cheap_names"]).index("laugh")]
        lz = laugh / (np.percentile(laugh, 99) or 1)
        rz = react / (np.percentile(react, 99) or 1)
        res["random"].append(float(np.mean([score_video(v, rng.random(len(v["y"])), heat) for _ in range(20)])))
        res["laugh"].append(score_video(v, laugh + rng.random(len(v["y"])) * 1e-6, heat))
        res["reaction"].append(score_video(v, react, heat))
        res["laugh+reaction"].append(score_video(v, lz + 0.5 * rz + rng.random(len(v["y"])) * 1e-6, heat))
        print(f"  {v['vid']}: reaction {res['reaction'][-1]:.3f} laugh {res['laugh'][-1]:.3f}", flush=True)
    rnd = np.array(res["random"])
    print(f"\ngolden set ({len(rnd)} videos)\nmethod            norm   vs random (95% CI)")
    for m, r in res.items():
        d = np.array(r) - rnd
        ci = 1.96 * d.std(ddof=1) / np.sqrt(len(d))
        print(f"{m:16s} {np.mean(r):.3f}   {d.mean():+.3f} (±{ci:.3f})")


if __name__ == "__main__":
    main()
