"""Trained moment ranker (study): learn "most replayed" from text, sound and simple features.

  uv run python eval/ranker.py fetch <list.toml>      # audio + heatmap of training videos -> data/train/
  uv run python eval/ranker.py prepare                # transcript + signals + features (training videos)
  uv run python eval/ranker.py prepare --golden       # features of the golden set (data/eval jobs)
  uv run python eval/ranker.py train                  # LightGBM, scored on the golden set
  uv run python eval/ranker.py clean-audio            # delete training audio, keep transcripts and features

Windows of 40 s every 5 s. Features per window:
  cheap   sound events (laugh, applause, shout, music), words, pauses, ? and !, position ...
  text    multilingual-e5-small embedding of the window text (384)
  audio   HuBERT-base mean embedding of the window (768, OpenVINO GPU if there, else CPU)
The golden set is never used for training. The score is the same as eval/evaluate.py:
5 best non-overlapping windows per video, norm = heat / best 40 s window.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from clipforge.evaluation import clean_heatmap, score_clips, window_heat  # noqa: E402

TRAIN = ROOT / "data" / "train"
GOLDEN = ROOT / "data" / "golden"
EMBED = ROOT / "models" / "embed"
FEAT_VERSION = 1
W, STEP, K = 40, 5, 5
EVENTS = ("laugh", "applause", "shout", "music")


def golden_cfg() -> dict:
    return tomllib.loads((ROOT / "eval" / "golden.toml").read_text(encoding="utf-8"))


def rj(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- fetch

def cmd_fetch(args) -> None:
    from fetch import download_audio  # eval/fetch.py

    golden = {v["id"] for v in golden_cfg()["video"]}
    vids = tomllib.loads(Path(args.list).read_text(encoding="utf-8"))["video"]
    (TRAIN / "audio").mkdir(parents=True, exist_ok=True)
    (TRAIN / "meta").mkdir(parents=True, exist_ok=True)
    for i, v in enumerate(vids, 1):
        vid = v["id"]
        meta_path = TRAIN / "meta" / f"{vid}.json"
        if vid in golden or meta_path.exists():
            continue
        try:
            path, meta = download_audio(f"https://www.youtube.com/watch?v={vid}", TRAIN / "audio", vid)
        except Exception as e:  # noqa: BLE001 - one bad video must not stop the run
            print(f"[{i}/{len(vids)}] {vid}: FAILED {str(e)[:160]}", flush=True)
            continue
        if not meta["heatmap"]:
            print(f"[{i}/{len(vids)}] {vid}: no heatmap, skipped", flush=True)
            path.unlink(missing_ok=True)
            continue
        meta.update(file=str(path), kind=v.get("kind"), lang=v.get("lang"))
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        print(f"[{i}/{len(vids)}] {vid}: {path.stat().st_size / 1e6:.0f} MB  {meta['title'][:60]}", flush=True)


# ---------------------------------------------------------------- features

class Embedders:
    """e5-small (text, CPU) and HuBERT (audio, OpenVINO). Loaded once, only when needed."""

    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.tok = Tokenizer.from_file(str(EMBED / "e5-small" / "tokenizer.json"))
        self.tok.enable_truncation(256)
        self.tok.enable_padding()
        self.text = ort.InferenceSession(str(EMBED / "e5-small" / "onnx" / "model.onnx"),
                                         providers=["CPUExecutionProvider"])
        import openvino as ov

        core = ov.Core()
        m = core.read_model(str(EMBED / "hubert-base" / "onnx" / "model.onnx"))
        self.chunk = 16000 * 30
        m.reshape({m.inputs[0].get_any_name(): [1, self.chunk]})
        dev = "GPU" if "GPU" in core.available_devices else "CPU"
        self.audio = core.compile_model(m, dev, {"INFERENCE_PRECISION_HINT": "f16"} if dev == "GPU" else {})
        self.audio_device = dev

    def embed_text(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 32):
            enc = self.tok.encode_batch([f"passage: {t}" for t in texts[i:i + 32]])
            ids = np.array([e.ids for e in enc], np.int64)
            mask = np.array([e.attention_mask for e in enc], np.int64)
            h = self.text.run(None, {"input_ids": ids, "attention_mask": mask,
                                     "token_type_ids": np.zeros_like(ids)})[0]
            v = (h * mask[..., None]).sum(1) / np.maximum(mask.sum(1, keepdims=True), 1)
            out.append(v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9))
        return np.concatenate(out) if out else np.zeros((0, 384), np.float32)

    def embed_audio_per_second(self, wav: np.ndarray) -> np.ndarray:
        """(seconds, 768) mean HuBERT frame per second."""
        n_sec = int(len(wav) // 16000)
        out = np.zeros((n_sec, 768), np.float32)
        for c0 in range(0, n_sec, 30):
            x = wav[c0 * 16000:(c0 + 30) * 16000]
            real = len(x) // 16000
            if real == 0:
                break
            x = (x - x.mean()) / (x.std() + 1e-7)
            x = np.pad(x, (0, self.chunk - len(x))).astype(np.float32)[None]
            frames = self.audio(x)[0][0]                       # (~1499, 768) for 30 s
            per = len(frames) / 30
            for s in range(real):
                out[c0 + s] = frames[int(s * per):max(int((s + 1) * per), int(s * per) + 1)].mean(0)
        return out


def roll(x: np.ndarray, w: int) -> np.ndarray:
    k = np.ones(w) / w
    return np.convolve(np.pad(x, (w // 2, w - 1 - w // 2), mode="edge"), k, mode="valid")


def cheap_features(sig: dict, segments: list[dict], n: int, starts: np.ndarray) -> tuple[np.ndarray, list[str]]:
    f = {}
    for k in EVENTS:
        a = np.zeros(n)
        v = np.array(sig.get(k, []), float)[:n]
        a[:len(v)] = v
        f[k] = a
    words, cover, qm, ex, conf, cconf, sst = (np.zeros(n) for _ in range(7))
    for s in segments:
        sst[min(n - 1, int(s["start"]))] += 1
        for w in s.get("words") or []:
            i = min(n - 1, max(0, int(w["start"])))
            t = w["w"].strip()
            words[i] += 1
            qm[i] += t.endswith(("?", "？"))
            ex[i] += t.endswith(("!", "！"))
            if w.get("p") is not None:
                conf[i] += w["p"]
                cconf[i] += 1
            for sec in range(int(w["start"]), min(n, int(w["end"]) + 1)):
                cover[sec] += max(0.0, min(w["end"], sec + 1) - max(w["start"], sec))
    f["words"], f["pause"], f["qmark"], f["excl"], f["sent_start"] = words, 1 - np.clip(cover, 0, 1), qm, ex, sst
    f["lowconf"] = np.where(cconf > 0, 1 - conf / np.maximum(cconf, 1), 0.0)
    X, names = [], []
    mid = np.minimum(n - 1, (starts + W // 2).astype(int))
    for k, arr in f.items():
        m40, m120, m10 = roll(arr, W), roll(arr, 120), roll(arr, 10)
        X += [m40[mid], m40[mid] - m120[mid], m10[np.minimum(n - 1, (starts + W).astype(int))],
              np.array([arr[int(s):int(s) + W].max() for s in starts])]
        names += [k, f"{k}_rel", f"{k}_after", f"{k}_max"]
    seg_st = np.array([s["start"] for s in segments]) if segments else np.array([0.0])
    X.append(np.array([np.abs(seg_st - s).min() for s in starts]))
    pos = (starts + W / 2) / n
    X += [pos, pos ** 2]
    names += ["dist_sent", "pos", "pos2"]
    return np.stack(X, 1).astype(np.float32), names


def window_texts(segments: list[dict], starts: np.ndarray) -> list[str]:
    words = [(w["start"], w["w"]) for s in segments for w in (s.get("words") or [])]
    t = np.array([a for a, _ in words]) if words else np.zeros(0)
    out = []
    for s in starts:
        idx = np.nonzero((t >= s) & (t < s + W))[0]
        out.append(" ".join(words[i][1].strip() for i in idx) or "-")
    return out


def build_features(job_dir: Path, meta: dict, emb: Embedders) -> dict:
    from clipforge.stages.audio import load_wav_16k

    g = golden_cfg()["settings"]
    tr = rj(job_dir / "transcript.json")
    sig = rj(job_dir / "signals.json")["series"]
    heat = clean_heatmap(meta.get("heatmap") or [], g["ignore_first_s"])
    wav = load_wav_16k(job_dir / "audio.wav")
    n = int(len(wav) // 16000)
    starts = np.arange(g["ignore_first_s"], max(g["ignore_first_s"] + 1, n - W), STEP).astype(np.float32)
    X, names = cheap_features(sig, tr["segments"], n, starts)
    hub = emb.embed_audio_per_second(wav)
    cs = np.vstack([np.zeros((1, hub.shape[1]), np.float32), np.cumsum(hub, 0)])
    a = np.minimum(starts.astype(int), n - 1)
    b = np.minimum(a + W, n)
    audio_win = (cs[b] - cs[a]) / np.maximum(b - a, 1)[:, None]
    return dict(version=FEAT_VERSION, starts=starts, cheap=X, cheap_names=np.array(names),
                text=emb.embed_text(window_texts(tr["segments"], starts)).astype(np.float16),
                audio=audio_win.astype(np.float16), language=tr["language"],
                y=np.array([window_heat(heat, s, s + W) for s in starts], np.float32))


def feature_path(vid: str, golden: bool) -> Path:
    return (TRAIN / "features_golden" if golden else TRAIN / "features") / f"{vid}.npz"


def max_temp_c() -> float | None:
    """Hottest Windows thermal zone in degrees C (None if it cannot be read)."""
    import subprocess

    ps = ("Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation | "
          "ForEach-Object { $_.HighPrecisionTemperature }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=30).stdout
        vals = [int(x) / 10 - 273.15 for x in out.split() if x.strip().isdigit()]
        return max(vals) if vals else None
    except (OSError, subprocess.SubprocessError):
        return None


def wait_cool(hot_c: float, cool_c: float) -> None:
    """Pause between videos while the laptop is too hot."""
    t = max_temp_c()
    if t is None or t < hot_c:
        return
    print(f"  {t:.0f} C: cooling down until below {cool_c:.0f} C", flush=True)
    while t is not None and t >= cool_c:
        time.sleep(30)
        t = max_temp_c()
    print(f"  {t} C: going on", flush=True)


def cmd_prepare(args) -> None:
    from clipforge import pipeline
    from clipforge.config import load_settings

    if args.golden:
        settings = load_settings(args.profile, ROOT / "data" / "eval")
        metas = [(v["id"], GOLDEN / f"{v['id']}.json", v["kind"]) for v in golden_cfg()["video"]]
    else:
        settings = load_settings(args.profile, TRAIN)
        metas = [(p.stem, p, None) for p in sorted((TRAIN / "meta").glob("*.json"))]
    emb = None
    t_all = time.perf_counter()
    if args.only:
        metas = [m for m in metas if m[0] in args.only]
    if args.list:   # only videos in this list (a curated list may drop some already fetched)
        keep = {v["id"] for v in tomllib.loads(Path(args.list).read_text(encoding="utf-8"))["video"]}
        metas = [m for m in metas if m[0] in keep]
    for i, (vid, mp, kind) in enumerate(metas, 1):
        out = feature_path(vid, args.golden)
        if not mp.exists():
            continue
        if out.exists() and int(np.load(out)["version"]) == FEAT_VERSION:
            continue
        wait_cool(args.hot, args.cool)
        meta = rj(mp)
        t0 = time.perf_counter()
        try:
            job_dir = pipeline.run(meta["file"], settings, log=lambda *_: None, title=meta.get("title"),
                                   stop_after="signals")
            t1 = time.perf_counter()
            emb = emb or Embedders()
            feats = build_features(job_dir, meta, emb)
        except Exception as e:  # noqa: BLE001
            print(f"[{i}/{len(metas)}] {vid}: FAILED {type(e).__name__}: {str(e)[:200]}", flush=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out, kind=kind or meta.get("kind") or "?", job=str(job_dir), **feats)
        print(f"[{i}/{len(metas)}] {vid}: {len(feats['starts'])} windows, pipeline {t1 - t0:.0f}s, "
              f"features {time.perf_counter() - t1:.0f}s ({emb.audio_device}), "
              f"total {(time.perf_counter() - t_all) / 60:.0f} min", flush=True)


# ---------------------------------------------------------------- train and score

def load_set(golden: bool) -> list[dict]:
    folder = TRAIN / ("features_golden" if golden else "features")
    out = []
    for p in sorted(folder.glob("*.npz")):
        d = dict(np.load(p, allow_pickle=False))
        if len(d["y"]) < 20 or d["y"].max() <= 0:
            continue
        d["vid"], d["kind"] = p.stem, str(d["kind"])
        out.append(d)
    return out


def znorm(X: np.ndarray) -> np.ndarray:
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    return (X - mu) / sd


class Pca:
    def __init__(self, X: np.ndarray, k: int):
        self.mu = X.mean(0)
        _, _, vt = np.linalg.svd(X[:: max(1, len(X) // 20000)] - self.mu, full_matrices=False)
        self.v = vt[:k].T

    def __call__(self, X: np.ndarray) -> np.ndarray:
        return (X - self.mu) @ self.v


def design(videos: list[dict], parts: tuple[str, ...], pcas: dict) -> list[np.ndarray]:
    """Per-video z-normalised feature matrix (ranking is within one video)."""
    out = []
    for v in videos:
        cols = []
        if "cheap" in parts:
            cols.append(v["cheap"])
        for p in ("text", "audio"):
            if p in parts:
                cols.append(pcas[p](v[p].astype(np.float32)))
        out.append(znorm(np.concatenate(cols, 1)))
    return out


def labels(y: np.ndarray) -> np.ndarray:
    """Relevance 0-4 by rank inside the video (top 10 % = 4)."""
    r = np.argsort(np.argsort(y)) / max(1, len(y) - 1)
    return np.digitize(r, [0.5, 0.75, 0.9, 0.97]).astype(int)


def pick(starts: np.ndarray, score: np.ndarray) -> list[tuple[float, float]]:
    out: list[float] = []
    for i in np.argsort(-score):
        if all(abs(starts[i] - o) >= W for o in out):
            out.append(float(starts[i]))
        if len(out) == K:
            break
    return [(s, s + W) for s in out]


def score_video(v: dict, score: np.ndarray, heat_cache: dict) -> float:
    g = golden_cfg()["settings"]
    if v["vid"] not in heat_cache:
        mp = GOLDEN / f"{v['vid']}.json" if (GOLDEN / f"{v['vid']}.json").exists() else TRAIN / "meta" / f"{v['vid']}.json"
        heat_cache[v["vid"]] = clean_heatmap(rj(mp).get("heatmap") or [], g["ignore_first_s"])
    sc = score_clips(pick(v["starts"], score), heat_cache[v["vid"]], g["top_share"], g["oracle_window_s"])
    return float(np.mean([c.norm for c in sc])) if sc else 0.0


def fit(Xs: list[np.ndarray], ys: list[np.ndarray], seed: int = 0):
    import lightgbm as lgb

    model = lgb.LGBMRanker(objective="lambdarank", n_estimators=300, learning_rate=0.03, num_leaves=15,
                           min_child_samples=50, subsample=0.8, subsample_freq=1, colsample_bytree=0.5,
                           reg_lambda=1.0, random_state=seed, verbose=-1)
    model.fit(np.concatenate(Xs), np.concatenate([labels(y) for y in ys]), group=[len(y) for y in ys])
    return model


def cmd_train(args) -> None:
    train, gold = load_set(False), load_set(True)
    if args.list:
        keep = {v["id"] for v in tomllib.loads(Path(args.list).read_text(encoding="utf-8"))["video"]}
        train = [v for v in train if v["vid"] in keep]
    print(f"training videos {len(train)} ({sum(len(v['y']) for v in train)} windows), golden {len(gold)}")
    if not train or not gold:
        return
    heat_cache: dict = {}
    names = list(train[0]["cheap_names"])
    laugh_i = names.index("laugh")
    rng = np.random.default_rng(0)
    res: dict[str, list[float]] = {"random": [], "laugh": []}
    for v in gold:
        res["random"].append(float(np.mean([score_video(v, rng.random(len(v["y"])), heat_cache)
                                            for _ in range(20)])))
        res["laugh"].append(score_video(v, v["cheap"][:, laugh_i] + rng.random(len(v["y"])) * 1e-6, heat_cache))
    variants = {"cheap": ("cheap",), "text": ("text",), "audio": ("audio",), "cheap+text": ("cheap", "text"),
                "cheap+audio": ("cheap", "audio"), "all": ("cheap", "text", "audio")}
    for name, parts in variants.items():
        pcas = {p: Pca(np.concatenate([v[p].astype(np.float32) for v in train]), args.pca) for p in ("text", "audio")
                if p in parts}
        model = fit(design(train, parts, pcas), [v["y"] for v in train])
        res[name] = [score_video(v, model.predict(X), heat_cache) for v, X in zip(gold, design(gold, parts, pcas))]
        print(f"  {name:12s} done", flush=True)
    rnd = np.array(res["random"])
    print(f"\ngolden set ({len(gold)} videos), 5 windows of {W} s per video\nmethod        norm   vs random (95% CI)")
    summary = {}
    for m, r in res.items():
        d = np.array(r) - rnd
        ci = 1.96 * d.std(ddof=1) / np.sqrt(len(d))
        summary[m] = round(float(np.mean(r)), 3)
        print(f"  {m:12s} {np.mean(r):.3f}  {d.mean():+.3f} +-{ci:.3f}")
    kinds = sorted({v["kind"] for v in gold})
    print("\nper kind: n " + " ".join(f"{m[:10]:>10s}" for m in res))
    for k in kinds:
        idx = [i for i, v in enumerate(gold) if v["kind"] == k]
        print(f"  {k:14s} {len(idx):2d} " + " ".join(f"{np.mean([res[m][i] for i in idx]):10.3f}" for m in res))
    out = ROOT / "eval" / "results" / f"{time.strftime('%Y%m%d-%H%M')}_ranker.json"
    out.write_text(json.dumps({"train_videos": len(train), "golden_videos": len(gold), "pca": args.pca,
                               "summary": summary, "per_video": {m: dict(zip([v["vid"] for v in gold], r))
                                                                 for m, r in res.items()}}, indent=1),
                   encoding="utf-8")
    print(f"\n-> {out}")


# ---------------------------------------------------------------- clean

def cmd_clean_audio(args) -> None:
    files = list((TRAIN / "audio").glob("*")) + list((TRAIN / "jobs").glob("*/audio.wav"))
    size = sum(f.stat().st_size for f in files)
    for f in files:
        f.unlink()
    print(f"{len(files)} audio files deleted ({size / 1e9:.2f} GB); transcripts, signals and features kept")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("list")
    f.set_defaults(func=cmd_fetch)
    p = sub.add_parser("prepare")
    p.add_argument("--golden", action="store_true")
    p.add_argument("--profile", default=None)
    p.add_argument("--only", nargs="*", default=None, help="video ids")
    p.add_argument("--list", default=None, help="toml list: only these training videos")
    p.add_argument("--hot", type=float, default=90, help="pause before the next video above this temperature (C)")
    p.add_argument("--cool", type=float, default=75, help="go on below this temperature (C)")
    p.set_defaults(func=cmd_prepare)
    t = sub.add_parser("train")
    t.add_argument("--pca", type=int, default=32)
    t.add_argument("--list", default=None, help="toml list: only these training videos")
    t.set_defaults(func=cmd_train)
    c = sub.add_parser("clean-audio")
    c.set_defaults(func=cmd_clean_audio)
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT / "eval"))
    args.func(args)


if __name__ == "__main__":
    main()
