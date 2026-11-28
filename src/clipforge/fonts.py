"""Caption fonts per script (config/fonts.toml): download once, then pick per caption line."""

from __future__ import annotations

import struct
import tomllib
from functools import lru_cache
from pathlib import Path

from .config import CONFIG_DIR, ROOT


@lru_cache(maxsize=1)
def config() -> dict:
    return tomllib.loads((CONFIG_DIR / "fonts.toml").read_text(encoding="utf-8"))


def font_dir() -> Path:
    return ROOT / config()["dir"]


def full_name(path: Path) -> str | None:
    """Full font name (name ID 4, Windows platform) from a TTF/OTF file - what libass matches with \\fn."""
    data = path.read_bytes()
    num = struct.unpack(">H", data[4:6])[0]
    for i in range(num):
        tag, _, off, _ = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
        if tag != b"name":
            continue
        _, count, str_off = struct.unpack(">HHH", data[off: off + 6])
        found = {}
        for k in range(count):
            pid, eid, lid, nid, ln, so = struct.unpack(">6H", data[off + 6 + 12 * k: off + 18 + 12 * k])
            if pid == 3 and nid in (1, 4):
                raw = data[off + str_off + so: off + str_off + so + ln]
                found.setdefault(nid, raw.decode("utf-16-be", errors="replace"))
        return found.get(4) or found.get(1)
    return None


@lru_cache(maxsize=64)
def _cached_name(path: str, mtime_ns: int) -> str | None:
    return full_name(Path(path))


def available() -> dict[str, tuple[Path, str]]:
    """script -> (file, font name) for the fonts that are downloaded."""
    out = {}
    for script, f in config()["script"].items():
        p = font_dir() / f["file"]
        if p.exists():
            name = _cached_name(str(p), p.stat().st_mtime_ns)
            if name:
                out[script] = (p, name)
    return out


def fetch(log=print) -> int:
    """Download missing font files. Returns how many were downloaded."""
    import httpx

    font_dir().mkdir(parents=True, exist_ok=True)
    done, n = set(), 0
    with httpx.Client(follow_redirects=True, timeout=120) as client:
        for script, f in config()["script"].items():
            target = font_dir() / f["file"]
            if f["file"] in done or target.exists():
                done.add(f["file"])
                continue
            r = client.get(f["url"])
            r.raise_for_status()
            tmp = target.with_suffix(target.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(target)
            done.add(f["file"])
            n += 1
            log(f"  {f['file']} ({len(r.content) / 1e6:.1f} MB) - {full_name(target)}")
    return n
