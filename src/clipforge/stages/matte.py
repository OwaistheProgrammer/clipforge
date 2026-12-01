"""Depth look (ported idea from AutoClip): a person cut-out (matte) per clip and format.

PP-HumanSeg (OpenCV Zoo, ONNX, ~6 ms per frame on the CPU) finds the person in the framed picture. The matte is
smoothed over time and stored as a small gray video clips/<id>/matte_<fmt>.mkv. The render then uses it:
- blur: the background behind the person gets soft (portrait mode look),
- title: the hook title sits behind the person (head in front of the text), the captions stay in front,
- both: both at once.
Off by default: [depth] mode in config/pipeline.toml, CLI --depth off|blur|title|both.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from .. import sources, tools
from ..config import ROOT
from ..models import BurnedSubs, PlannedClip, ProbeInfo, Reframe
from .render import band_px, hide_filter, picture_filter

VERSION = "1"
MODES = ("off", "blur", "title", "both")
MODEL = "models/matte/human_segmentation_pphumanseg_2023mar.onnx"


def cfg(pipeline: dict) -> dict:
    return pipeline.get("depth", {})


def mode(pipeline: dict) -> str:
    m = cfg(pipeline).get("mode", "off")
    return m if m in MODES else "off"


def model_file(pipeline: dict) -> Path:
    p = Path(cfg(pipeline).get("model", MODEL))
    return p if p.is_absolute() else ROOT / p


def available(pipeline: dict) -> bool:
    return model_file(pipeline).is_file()


def matte_size(out_w: int, out_h: int, long_side: int) -> tuple[int, int]:
    """Small even size with the output's aspect ratio (the matte is scaled up in the render)."""
    k = long_side / max(out_w, out_h)
    return max(2, round(out_w * k / 2) * 2), max(2, round(out_h * k / 2) * 2)


class Matter:
    """Person probability per frame, smoothed over time (EMA), mapped to a soft alpha."""

    def __init__(self, model: Path, c: dict):
        self.net = cv2.dnn.readNet(str(model))
        self.keep = c.get("smooth", 0.32)          # share of the previous frame in the EMA
        self.lo, self.span = c.get("alpha_low", 0.28), c.get("alpha_span", 0.5)
        self.feather = c.get("feather", 0.012)     # edge softness, share of the frame width
        self.prev: np.ndarray | None = None

    def __call__(self, bgr: np.ndarray) -> np.ndarray:
        h, w = bgr.shape[:2]
        blob = cv2.dnn.blobFromImage(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), 1 / 127.5, (192, 192),
                                     (127.5, 127.5, 127.5))
        self.net.setInput(blob)
        out = self.net.forward()[0]
        e = np.exp(out - out.max(axis=0))
        prob = e[1] / e.sum(axis=0)
        prob = cv2.resize(prob, (w, h), interpolation=cv2.INTER_LINEAR)
        self.prev = prob if self.prev is None else (1 - self.keep) * prob + self.keep * self.prev
        alpha = np.clip((self.prev - self.lo) / self.span, 0.0, 1.0)
        k = max(1, int(w * self.feather)) * 2 + 1
        alpha = cv2.GaussianBlur(alpha, (k, k), 0)
        return (alpha * 255).astype(np.uint8)


def run(job, clip: PlannedClip, settings, fmt: str, pipeline: dict) -> dict:
    """Decode the framed clip small (same crop as the render, no captions), write matte_<fmt>.mkv."""
    p = pipeline
    c = cfg(p)
    if not available(p):
        return {"outputs": [], "warnings": [f"depth look off: model missing ({MODEL}), get it with: clipforge models"],
                "retry": True}
    video, offset = sources.source_for(job, clip.start, clip.end)
    probe = job.load_model("probe.json", ProbeInfo)
    fp = job.load_model(f"clips/{clip.clip_id}/reframe.json", Reframe).formats[fmt]
    bs = job.load_model(f"clips/{clip.clip_id}/burned_subs.json", BurnedSubs)
    band = band_px(bs, probe.width, probe.height) if bs.detected else None
    pre = hide_filter(fp.burned_subs_action, band, p["burned_subs"]["blur"])
    core = picture_filter(fp, probe.width, probe.height, p["layout"])
    mw, mh = matte_size(fp.out_w, fp.out_h, c.get("matte_long_side", 480))
    fps = probe.fps or 30.0
    folder = job.path(f"clips/{clip.clip_id}")
    out_name = f"matte_{fmt}.mkv"
    ff = tools._exe("ffmpeg")
    dec = [ff, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, clip.start - offset):.3f}", "-i", str(video),
           "-t", f"{clip.end - clip.start:.3f}", "-vf", f"{pre}{core},scale={mw}:{mh}", "-an",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    enc = [ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
           "-s", f"{mw}x{mh}", "-r", f"{fps}", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "gray", out_name]
    matter = Matter(model_file(p), c)
    size = mw * mh * 3
    frames = 0
    with subprocess.Popen(dec, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder) as d, \
            subprocess.Popen(enc, stdin=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder) as e:
        while True:
            buf = d.stdout.read(size)
            if len(buf) < size:
                break
            e.stdin.write(matter(np.frombuffer(buf, np.uint8).reshape(mh, mw, 3)).tobytes())
            frames += 1
        e.stdin.close()
        d.wait()
        e.wait()
        if d.returncode != 0 or e.returncode != 0 or frames == 0:
            err = (d.stderr.read() + e.stderr.read()).decode("utf-8", "replace")[:300]
            return {"outputs": [], "warnings": [f"depth look failed for {clip.clip_id} ({fmt}): {err}"], "retry": True}
    return {"outputs": [f"clips/{clip.clip_id}/{out_name}"], "device": "CPU"}


def back_ass(fmt: str) -> str:
    return f"captions_back_{fmt}.ass"


def render_filter(pipeline: dict, folder: Path, fmt: str, out_w: int, out_h: int, fonts_rel: str | None) -> str:
    """Filter part between the framing and the captions. "" when the depth look is off or has no matte."""
    m = mode(pipeline)
    if m == "off" or not (folder / f"matte_{fmt}.mkv").exists():
        return ""
    c = cfg(pipeline)
    bg = []
    if m in ("blur", "both"):
        bg.append(f"gblur=sigma={c.get('blur_sigma', 16)}")
        if c.get("blur_brightness", -0.05):
            bg.append(f"eq=brightness={c.get('blur_brightness', -0.05)}")
    if m in ("title", "both") and (folder / back_ass(fmt)).exists():
        bg.append(f"subtitles={back_ass(fmt)}" + (f":fontsdir={fonts_rel}" if fonts_rel else ""))
    if not bg:
        return ""
    return (f",split[dp_a][dp_b];movie=matte_{fmt}.mkv,scale={out_w}:{out_h},format=gray[dp_m];"
            f"[dp_a]{','.join(bg)}[dp_g];[dp_b]format=yuva420p[dp_f0];[dp_f0][dp_m]alphamerge[dp_f];"
            f"[dp_g][dp_f]overlay=format=auto,format=yuv420p")


def split_ass(ass: str) -> tuple[str, str]:
    """(front, back): the hook lines go to the back file (drawn behind the person), the rest stays in front."""
    lines = ass.splitlines()
    head = [x for x in lines if not x.startswith("Dialogue:")]
    hook = [x for x in lines if x.startswith("Dialogue:") and ",Hook," in x]
    rest = [x for x in lines if x.startswith("Dialogue:") and ",Hook," not in x]
    return "\n".join(head + rest) + "\n", "\n".join(head + hook) + "\n"
