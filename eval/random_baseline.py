"""Expected norm / hit rate of random 40 s clips per golden video (heatmap baseline)."""
import json
import random
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, "src")
from clipforge.evaluation import clean_heatmap, score_clips  # noqa: E402

g = tomllib.load(open("eval/golden.toml", "rb"))
st = g["settings"]
random.seed(1)
rows = []
for v in g["video"]:
    p = Path("data/golden") / f"{v['id']}.json"
    if not p.exists():
        continue
    meta = json.loads(p.read_text(encoding="utf-8"))
    heat = clean_heatmap(meta.get("heatmap") or [], st["ignore_first_s"])
    if not heat:
        continue
    lo, hi = heat[0].start, heat[-1].end - 40
    clips = [(s, s + 40) for s in (random.uniform(lo, hi) for _ in range(2000))]
    sc = score_clips(clips, heat, st["top_share"], st["oracle_window_s"])
    norm = sum(c.norm for c in sc) / len(sc)
    hit = sum(c.hit for c in sc) / len(sc)
    rows.append((v["id"], norm, hit))
    print(f"{v['id']:13} random norm {norm:.2f} hit {hit:.2f}")
print(f"MEAN random norm {sum(r[1] for r in rows)/len(rows):.3f} hit {sum(r[2] for r in rows)/len(rows):.3f}")

