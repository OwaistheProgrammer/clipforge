"""Safe wrappers for external programs (FFmpeg/ffprobe).

Rule: always argument lists, never shell=True, never shell strings with URLs.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


class ToolError(RuntimeError):
    pass


def _exe(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ToolError(f"{name} not found on PATH. Install it (see CLAUDE.md) or restart the terminal.")
    return path


def run(args: list[str], cwd: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run a program with an argument list and raise ToolError with stderr on failure."""
    proc = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-1500:]
        raise ToolError(f"{Path(args[0]).name} failed (exit {proc.returncode}):\n{err}")
    return proc


def ffmpeg(args: list[str], cwd: Path | None = None) -> None:
    run([_exe("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *args], cwd=cwd)


def ffprobe_json(path: Path) -> dict:
    proc = run([_exe("ffprobe"), "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", "-i", str(path)])
    return json.loads(proc.stdout)


def read_frames(path: Path, start: float, duration: float, fps: float, width: int, height: int,
                offset: float = 0.0):
    """Yield (t_source, frame_bgr) decoded by FFmpeg at a low fps, streamed (no big buffers).
    offset: source time of the file's start (mode b section, see sources.source_for); 0 for the full source.
    Raises ToolError when FFmpeg fails (missing file, or Windows could not start it): no frames must not look
    like a video without faces, the stages would cache that empty result. Stopping early is no error."""
    import tempfile

    import numpy as np

    args = [_exe("ffmpeg"), "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, start - offset):.3f}", "-t", f"{duration:.3f}", "-i", str(path),
            "-vf", f"fps={fps},scale={width}:{height}", "-an",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
    size = width * height * 3
    with tempfile.TemporaryFile() as err:              # a file, not a pipe: a full stderr pipe would block FFmpeg
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=err)
        try:
            i = 0
            while True:
                buf = proc.stdout.read(size)
                if len(buf) < size:
                    break
                yield start + i / fps, np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)
                i += 1
        finally:
            proc.stdout.close()
            proc.wait()
        if proc.returncode != 0:                       # only reached when all output was read (not on close())
            err.seek(0)
            msg = err.read().decode("utf-8", errors="replace")[-1500:]
            raise ToolError(f"{Path(args[0]).name} failed (exit {proc.returncode}):\n{msg}")


@lru_cache(maxsize=1)
def ffmpeg_version() -> str:
    out = run([_exe("ffmpeg"), "-version"]).stdout.decode("utf-8", errors="replace")
    return out.splitlines()[0] if out else "unknown"


@lru_cache(maxsize=1)
def available_encoders() -> frozenset[str]:
    out = run([_exe("ffmpeg"), "-hide_banner", "-encoders"]).stdout.decode("utf-8", errors="replace")
    names = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return frozenset(names)
