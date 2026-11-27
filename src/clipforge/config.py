"""Load settings from config/*.toml and environment variables.

Nothing here is hard-coded policy: profiles, devices and paths live in config/.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Repository root = two levels above src/clipforge/
ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
PROMPTS_DIR = ROOT / "prompts"
STYLES_DIR = ROOT / "styles"
FONTS_DIR = ROOT / "assets" / "fonts"
MODELS_DIR = ROOT / "models"


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"'))


@dataclass
class Settings:
    profile_name: str
    profile: dict
    devices: dict
    pipeline: dict
    data_dir: Path
    ollama_url: str = "http://127.0.0.1:11434"
    extra: dict = field(default_factory=dict)

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"


def load_settings(profile: str | None = None, data_dir: str | Path | None = None) -> Settings:
    _load_dotenv(ROOT / ".env")
    profiles = tomllib.loads((CONFIG_DIR / "profiles.toml").read_text(encoding="utf-8"))
    devices = tomllib.loads((CONFIG_DIR / "devices.toml").read_text(encoding="utf-8"))
    pipeline = tomllib.loads((CONFIG_DIR / "pipeline.toml").read_text(encoding="utf-8"))
    pipeline["format_sizes"] = tomllib.loads((CONFIG_DIR / "formats.toml").read_text(encoding="utf-8"))

    name = profile or os.environ.get("CLIPFORGE_PROFILE") or profiles.get("default", "balanced")
    if name not in profiles:
        raise ValueError(f"unknown profile '{name}', choose one of: fast, balanced, quality")

    data = Path(data_dir or os.environ.get("CLIPFORGE_DATA_DIR") or ROOT / "data")
    return Settings(
        profile_name=name,
        profile=profiles[name],
        devices=devices,
        pipeline=pipeline,
        data_dir=data.resolve(),
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
    )
