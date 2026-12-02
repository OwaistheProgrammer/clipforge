"""Load settings from config/*.toml and environment variables.

Nothing here is hard-coded policy: profiles, devices and paths live in config/.
config/local.toml (written by `clipforge setup`, not in git) holds one person's choices: the LLM provider for
all profiles, cloud transcription, the data folder and the default profile. Without it, everything is exactly
as in the shared files. Keys never go there: only in .env.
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


def env_path() -> Path:
    """.env with the keys, or CLIPFORGE_ENV_FILE (tests and trial servers point it elsewhere)."""
    return Path(os.environ.get("CLIPFORGE_ENV_FILE") or ROOT / ".env")


def local_path() -> Path:
    """config/local.toml, or CLIPFORGE_LOCAL_CONFIG (tests point it elsewhere)."""
    return Path(os.environ.get("CLIPFORGE_LOCAL_CONFIG") or CONFIG_DIR / "local.toml")


def load_local() -> dict:
    p = local_path()
    if not p.exists():
        return {}
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ValueError(f"{p} is broken ({e}). Fix it or run: uv run clipforge setup") from e
    return data if isinstance(data, dict) else {}


def shared_profile(name: str) -> dict:
    """A profile exactly as in profiles.toml (without config/local.toml): the engines of older jobs."""
    profiles = tomllib.loads((CONFIG_DIR / "profiles.toml").read_text(encoding="utf-8"))
    return dict(profiles.get(name) or profiles[profiles.get("default", "balanced")])


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():     # -sig: PowerShell 5.1 writes a BOM
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if value[:1] in ('"', "'") and value[0] in value[1:]:
            value = value[1:value.index(value[0], 1)]  # "quoted value"  # comment
        elif value.startswith("#"):
            value = ""                                 # "KEY=   # comment": no value
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()    # comment after the value
        if value:
            os.environ.setdefault(key.strip(), value)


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


def merge_llm(profile_llm: dict, local_llm: dict) -> dict:
    """The profile's LLM with one person's choice. The same provider and model as the profile keep the profile
    exactly (cache keys of existing jobs stay); another choice keeps the profile's tuning, never its backend."""
    prov = profile_llm.get("provider") or profile_llm.get("backend")
    if local_llm.get("provider") == prov and local_llm.get("model", "") in ("", profile_llm.get("model")):
        return dict(profile_llm)
    tuning = {k: v for k, v in profile_llm.items() if k in ("num_ctx", "temperature")}
    return tuning | dict(local_llm)


def load_settings(profile: str | None = None, data_dir: str | Path | None = None,
                  use_local: bool = True) -> Settings:
    """use_local=False: only the shared files (measurements must not depend on one person's choices)."""
    _load_dotenv(env_path())
    profiles = tomllib.loads((CONFIG_DIR / "profiles.toml").read_text(encoding="utf-8"))
    devices = tomllib.loads((CONFIG_DIR / "devices.toml").read_text(encoding="utf-8"))
    pipeline = tomllib.loads((CONFIG_DIR / "pipeline.toml").read_text(encoding="utf-8"))
    pipeline["format_sizes"] = tomllib.loads((CONFIG_DIR / "formats.toml").read_text(encoding="utf-8"))

    local = load_local() if use_local else {}
    name = (profile or os.environ.get("CLIPFORGE_PROFILE") or local.get("profile")
            or profiles.get("default", "balanced"))
    if name not in profiles:
        raise ValueError(f"unknown profile '{name}', choose one of: fast, balanced, quality")
    prof = dict(profiles[name])
    if isinstance(local.get("llm"), dict) and local["llm"].get("provider"):
        prof["llm"] = merge_llm(prof["llm"], local["llm"])     # one provider for every profile
    if isinstance(local.get("transcribe"), dict) and local["transcribe"].get("provider") not in (None, "", "local"):
        prof["transcribe_cloud"] = dict(local["transcribe"])

    paths = local.get("paths") if isinstance(local.get("paths"), dict) else {}
    # one person's own pipeline values ([pipeline] "clips.render_max" = 40), then applied suggestions (M17 [learned]);
    # never for measurements (use_local=False)
    for table in ("pipeline", "learned") if use_local else ():
        if not isinstance(local.get(table), dict):
            continue
        for dotted, value in local[table].items():
            *head, last = str(dotted).split(".")
            cur = pipeline
            for part in head:
                cur = cur.get(part) if isinstance(cur, dict) else None
            if isinstance(cur, dict) and last in cur:
                cur[last] = value
    if use_local and paths.get("copy_to"):                     # one person's storage folder (e.g. Google Drive)
        pipeline.setdefault("storage", {})["copy_to"] = str(paths["copy_to"])
    if use_local and paths.get("archive_to"):                  # big test files (golden set, eval runs)
        pipeline.setdefault("storage", {})["archive_to"] = str(paths["archive_to"])
    data = Path(data_dir or os.environ.get("CLIPFORGE_DATA_DIR") or paths.get("data_dir") or ROOT / "data").expanduser()
    return Settings(
        profile_name=name,
        profile=prof,
        devices=devices,
        pipeline=pipeline,
        data_dir=data.resolve(),
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
        extra={"local": local},
    )
