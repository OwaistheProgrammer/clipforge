"""M15: do Twitch chat spikes land where viewers made clips? (network only, no video download)

    uv run python eval/twitch_eval.py fetch --channels xqc,kaicenat,zackrawrr --per-channel 2
    uv run python eval/twitch_eval.py score

fetch keeps chat speed + clips per VOD in data/eval/twitch/<vod>.json. score picks the top chat windows of each VOD
(like the pipeline would) and checks how many overlap a viewer clip, against random windows of the same VOD.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clipforge import twitch  # noqa: E402

OUT = ROOT / "data" / "eval" / "twitch"
VIDEOS_Q = ("query($login: String!, $n: Int!) { user(login: $login) { videos(first: $n, type: ARCHIVE, sort: VIEWS) "
            "{ edges { node { id lengthSeconds title } } } } }")


def fetch(channels: list[str], per_channel: int, min_clips: int, step: float, max_h: float) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=20) as client:
        for login in channels:
            d = twitch._post(client, {"query": VIDEOS_Q, "variables": {"login": login, "n": per_channel * 6}})
            edges = (((d.get("data") or {}).get("user") or {}).get("videos") or {}).get("edges") or []
            taken = 0
            for e in edges:
                n = e["node"]
                path = OUT / f"{n['id']}.json"
                if path.exists():
                    taken += 1
                elif n["lengthSeconds"] > max_h * 3600:
                    print(f"{login} {n['id']}: {n['lengthSeconds'] // 3600} h, too long, skipped")
                elif taken < per_channel:
                    clips = twitch.vod_clips(n["id"], client=client)
                    if len(clips) < min_clips:
                        print(f"{login} {n['id']}: only {len(clips)} clips, skipped")
                        continue
                    rates = twitch.chat_rates(n["id"], n["lengthSeconds"], step, 6, client=client)
                    path.write_text(json.dumps({"vod": n["id"], "channel": login, "duration": n["lengthSeconds"],
                                                "title": n["title"], "rates": rates, "clips": clips}), encoding="utf-8")
                    print(f"{login} {n['id']}: {len(rates)} chat samples, {len(clips)} clips")
                    taken += 1
                if taken >= per_channel:
                    break


def top_windows(series: list[float], k: int, win: int, skip: int) -> list[int]:
    """Start seconds of the k best non-overlapping windows (sum of the series), like picking moments."""
    s = np.array(series, dtype=float)
    s[:skip] = 0
    sums = np.convolve(s, np.ones(win), "valid")
    out: list[int] = []
    for i in np.argsort(-sums):
        if sums[i] <= 0 or len(out) >= k:
            break
        if all(abs(int(i) - j) >= win for j in out):
            out.append(int(i))
    return out


def hit(starts: list[int], covered: np.ndarray, win: int) -> float:
    return float(np.mean([covered[a:a + win].any() for a in starts])) if starts else 0.0


def score(k: int, win: int, skip: int, settings: list[tuple]) -> None:
    files = sorted(OUT.glob("*.json"))
    if not files:
        sys.exit("no data: run fetch first")
    rng = random.Random(7)
    rows = {name: [] for name, *_ in settings}
    rows["random"] = []
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        dur = int(d["duration"])
        covered = np.zeros(dur, dtype=bool)
        for c in d["clips"]:
            covered[max(0, int(c["start"])):min(dur, int(c["start"] + c["duration"]))] = True
        rates = [tuple(r) for r in d["rates"]]
        for name, delay, base, peak in settings:
            rows[name].append(hit(top_windows(twitch.chat_series(rates, dur, delay, base, peak), k, win, skip),
                                  covered, win))
        rand = [hit([rng.randrange(skip, dur - win) for _ in range(k)], covered, win) for _ in range(200)]
        rows["random"].append(float(np.mean(rand)))
        print(f"{d['channel']:>12} {d['vod']} {dur // 60:>4} min {len(d['clips']):>4} clips  "
              + "  ".join(f"{n}={rows[n][-1]:.2f}" for n in rows))
    print(f"\n{len(files)} VODs, top {k} windows of {win} s, hit = window overlaps a viewer clip")
    for n, v in rows.items():
        print(f"  {n:>16}: {np.mean(v):.3f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--channels", required=True)
    f.add_argument("--per-channel", type=int, default=2)
    f.add_argument("--min-clips", type=int, default=15)
    f.add_argument("--step", type=float, default=20.0)
    f.add_argument("--max-hours", type=float, default=12.0)
    s = sub.add_parser("score")
    s.add_argument("--k", type=int, default=10)
    s.add_argument("--win", type=int, default=45)
    s.add_argument("--skip", type=int, default=300, help="ignore the first seconds (stream start)")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch([c.strip() for c in a.channels.split(",") if c.strip()], a.per_channel, a.min_clips, a.step, a.max_hours)
    else:
        score(a.k, a.win, a.skip, [("chat_base600", 6, 600, 3.0), ("chat_peak6", 6, 1800, 6.0),
                                   ("chat_default", 6, 1800, 3.0), ("chat_nodelay", 0, 1800, 3.0)])


if __name__ == "__main__":
    main()
