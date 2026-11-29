"""Setup (M14b): check the computer, choose the LLM and the transcription, store keys. Used by
`clipforge setup` (terminal) and the settings page of the review UI.

Choices go to config/local.toml (not in git), keys only to .env (not in git). Nothing here makes a paid
call except test_llm(), which the person starts on purpose.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from pathlib import Path

import psutil

from . import llm as llm_mod
from .config import ROOT, env_path, load_local, local_path

ENV_FILE = None          # tests may set a file; otherwise config.env_path()
TABLES = ("llm", "transcribe", "paths")
SIMPLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# --- reading -----------------------------------------------------------------------

def whisper_presets() -> dict:
    return tomllib.loads((ROOT / "config" / "llm.toml").read_text(encoding="utf-8")).get("whisper", {})


def key_names() -> list[str]:
    """Every key the presets know (the only names the settings page may write to .env)."""
    names = [p.get("key_env") for p in llm_mod.presets()["providers"].values()]
    names += [p.get("key_env") for p in whisper_presets().values()]
    return sorted({n for n in names if n})


def has_key(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def hardware() -> dict:
    """What this computer offers (for advice; the pipeline falls back to the CPU on its own)."""
    out = {"cpu_cores": psutil.cpu_count(logical=False) or psutil.cpu_count(),
           "ram_gb": round(psutil.virtual_memory().total / 2 ** 30, 1),
           "ffmpeg": bool(shutil.which("ffmpeg")), "encoders": [], "openvino": [], "nvidia": bool(shutil.which("nvidia-smi"))}
    if out["ffmpeg"]:
        try:
            from .tools import available_encoders
            enc = available_encoders()
            out["encoders"] = [e for e in ("h264_qsv", "h264_nvenc", "h264_amf", "h264_videotoolbox", "libx264") if e in enc]
        except Exception:  # noqa: BLE001 - only a hint
            pass
    try:
        import openvino
        out["openvino"] = list(openvino.Core().available_devices)
    except Exception:  # noqa: BLE001 - only a hint
        pass
    try:
        from .fonts import available
        out["fonts_extra"] = len(available())
    except Exception:  # noqa: BLE001
        out["fonts_extra"] = 0
    return out


def advice(hw: dict) -> list[str]:
    tips = []
    if not hw["ffmpeg"]:
        tips.append("FFmpeg fehlt: ohne FFmpeg geht nichts (siehe Anleitung, Installation).")
    if hw["ram_gb"] < 24:
        tips.append(f"{hw['ram_gb']} GB RAM: das lokale Standard-Modell (ca. 24 GB) passt nicht gut. Besser eine "
                    "Cloud-KI (z. B. Gemini oder Groq mit Gratis-Stufe) oder ein kleines lokales Modell.")
    if not any(d.startswith("GPU") for d in hw["openvino"]) and not hw["nvidia"]:
        tips.append("Keine passende Grafikkarte gefunden: Whisper läuft auf der CPU (langsamer). Tipp: "
                    "Cloud-Whisper bei Groq (Gratis-Stufe).")
    if hw["nvidia"]:
        tips.append("NVIDIA-Grafikkarte gefunden: Whisper nutzt sie noch nicht (läuft auf der CPU). "
                    "Cloud-Whisper ist dann oft schneller.")
    return tips


def status() -> dict:
    """Current choices, without key values (only whether a key is set)."""
    local = load_local()
    llm = local.get("llm") if isinstance(local.get("llm"), dict) else {}
    tr = local.get("transcribe") if isinstance(local.get("transcribe"), dict) else {}
    providers = []
    for name, p in llm_mod.presets()["providers"].items():
        providers.append({"name": name, "label": p.get("label", name), "kind": p["kind"],
                          "local": bool(p.get("local")), "key_env": p.get("key_env") or None,
                          "key_set": has_key(p["key_env"]) if p.get("key_env") else None,
                          "key_url": p.get("key_url"), "model": p.get("model") or "",
                          "base_url": p.get("base_url") or ""})
    whisper = [{"name": "local", "label": "Lokal (Standard, gratis)", "key_env": None, "key_set": None}]
    for name, p in whisper_presets().items():
        whisper.append({"name": name, "label": p.get("label", name), "key_env": p.get("key_env"),
                        "key_set": has_key(p["key_env"]) if p.get("key_env") else None,
                        "key_url": p.get("key_url"), "model": p.get("model", "")})
    return {"local_file": str(local_path()), "local_exists": local_path().exists(),
            "llm": {"provider": llm.get("provider") or "", "model": llm.get("model") or "",
                    "base_url": llm.get("base_url") or ""},
            "transcribe": {"provider": tr.get("provider") or "local", "model": tr.get("model") or ""},
            "profile": local.get("profile") or "",
            "data_dir": (local.get("paths") or {}).get("data_dir", "") if isinstance(local.get("paths"), dict) else "",
            "providers": providers, "whisper": whisper}


# --- checking choices -------------------------------------------------------------------

def check_choice(body: dict) -> dict:
    """Validate a settings change from the page or the terminal; returns the clean change."""
    out: dict = {}
    names = llm_mod.presets()["providers"]
    if "llm" in body:
        v = body["llm"] or {}
        if not isinstance(v, dict):
            raise ValueError("llm muss ein Objekt sein")
        prov = str(v.get("provider") or "")
        if prov and prov not in names:
            raise ValueError(f"unbekannter Anbieter '{prov}'")
        model = str(v.get("model") or "").strip()
        if len(model) > 200 or any(c in model for c in "\r\n\"\\"):
            raise ValueError("ungültiger Modellname")
        base = str(v.get("base_url") or "").strip()
        if base and not re.match(r"^https?://[^\s\"\\]+$", base):
            raise ValueError("Server-Adresse muss mit http:// oder https:// beginnen")
        out["llm"] = {k: x for k, x in (("provider", prov), ("model", model), ("base_url", base)) if x}
    if "transcribe" in body:
        v = body["transcribe"] or {}
        prov = str((v.get("provider") if isinstance(v, dict) else v) or "local")
        if prov != "local" and prov not in whisper_presets():
            raise ValueError(f"unbekannte Transkription '{prov}'")
        out["transcribe"] = {"provider": prov}
    if "profile" in body:
        p = str(body["profile"] or "")
        if p and p not in ("fast", "balanced", "quality"):
            raise ValueError("Profil: fast, balanced oder quality")
        out["profile"] = p
    if "data_dir" in body:
        d = str(body["data_dir"] or "").strip()
        if len(d) >= 2 and d[0] == d[-1] and d[0] in "\"'":
            d = d[1:-1].strip()                # Windows "Copy as path" puts quotes around it
        if d and (len(d) > 400 or "\n" in d):
            raise ValueError("ungültiger Ordner")
        out["data_dir"] = d
    return out


# --- writing ---------------------------------------------------------------------------------

def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return str(v)
    if isinstance(v, list | tuple):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)       # a TOML basic string


def _toml_key(k: str) -> str:
    return k if SIMPLE.match(k) else json.dumps(k)


def dump_toml(data: dict) -> str:
    lines = ["# One person's ClipForge settings (written by: uv run clipforge setup). Not in git.",
             "# Keys are not here but in .env. Delete this file to go back to the shared defaults.", ""]
    for k, v in data.items():
        if not isinstance(v, dict):
            lines.append(f"{_toml_key(k)} = {_toml_value(v)}")
    for k, v in data.items():
        if isinstance(v, dict) and v:
            lines += ["", f"[{_toml_key(k)}]"]
            lines += [f"{_toml_key(a)} = {_toml_value(b)}" for a, b in v.items() if not isinstance(b, dict)]
    return "\n".join(lines) + "\n"


def save(change: dict) -> dict:
    """Merge a checked change into config/local.toml. Empty values remove the setting."""
    data = load_local()
    if "llm" in change:
        if change["llm"].get("provider"):
            old = data.get("llm") if isinstance(data.get("llm"), dict) else {}
            same = old.get("provider") == change["llm"]["provider"]
            # the same provider keeps settings added by hand (max_tokens, effort, ...); a new one starts clean
            data["llm"] = ({k: v for k, v in old.items() if k not in ("model", "base_url")} if same else {}) | change["llm"]
        else:
            data.pop("llm", None)
    if "transcribe" in change:
        if change["transcribe"]["provider"] == "local":
            data.pop("transcribe", None)
        else:
            data["transcribe"] = change["transcribe"]
    if "profile" in change:
        if change["profile"]:
            data["profile"] = change["profile"]
        else:
            data.pop("profile", None)
    if "data_dir" in change:
        paths = dict(data.get("paths") or {})
        if change["data_dir"]:
            paths["data_dir"] = change["data_dir"]
        else:
            paths.pop("data_dir", None)
        if paths:
            data["paths"] = paths
        else:
            data.pop("paths", None)
    text = dump_toml(data)
    tomllib.loads(text)                     # never write a file that cannot be read back
    p = local_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return data


def save_key(name: str, value: str, env_file: Path | None = None) -> None:
    """Write one key to .env (replace or add the line) and to this process. Empty value removes it."""
    if name not in key_names():
        raise ValueError(f"unbekannter Schlüssel '{name}'")
    value = (value or "").strip()
    if any(c in value for c in "\r\n\"'` ") or len(value) > 500:
        raise ValueError("Der Schlüssel enthält ungültige Zeichen (Leerzeichen, Anführungszeichen, Zeilenumbruch)")
    f = env_file or ENV_FILE or env_path()
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    lines = [x for x in lines if not re.match(rf"^\s*{re.escape(name)}\s*=", x)]
    if value:
        lines.append(f"{name}={value}")
    tmp = f.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    os.replace(tmp, f)
    if value:
        os.environ[name] = value
    else:
        os.environ.pop(name, None)


def test_llm(choice: dict | None = None) -> dict:
    """One tiny call with the chosen (or saved) LLM: {ok, message, seconds}."""
    llm = (choice or {}).get("llm") or (load_local().get("llm") or {"provider": "ollama"})
    ok, msg, secs = llm_mod.test(llm, os.environ.get("OLLAMA_URL"))
    return {"ok": ok, "message": msg, "seconds": round(secs, 1), "llm": llm_mod.describe(llm)}
