"""Cloud transcription (M14b, optional): Whisper at Groq or OpenAI with the person's own key.

For computers without a fast GPU. Settings: [transcribe] in config/local.toml (provider, model), presets in
[whisper.<name>] of config/llm.toml, the key in .env. The audio is cut at quiet places into pieces below the
upload limit, each piece goes up as 16 kHz mono WAV, the words come back with times (source time = piece
start + word time). Any failure raises CloudUnavailable and the local Whisper takes over (CPU always works).
"""

from __future__ import annotations

import io
import os
import time
import tomllib
import wave

import httpx
import numpy as np

from ..config import CONFIG_DIR

SR = 16000

# Whisper's language names (verbose_json gives "german", some servers "de")
NAMES = {
    "english": "en", "chinese": "zh", "german": "de", "spanish": "es", "russian": "ru", "korean": "ko",
    "french": "fr", "japanese": "ja", "portuguese": "pt", "turkish": "tr", "polish": "pl", "catalan": "ca",
    "dutch": "nl", "arabic": "ar", "swedish": "sv", "italian": "it", "indonesian": "id", "hindi": "hi",
    "finnish": "fi", "vietnamese": "vi", "hebrew": "he", "ukrainian": "uk", "greek": "el", "malay": "ms",
    "czech": "cs", "romanian": "ro", "danish": "da", "hungarian": "hu", "tamil": "ta", "norwegian": "no",
    "thai": "th", "urdu": "ur", "croatian": "hr", "bulgarian": "bg", "lithuanian": "lt", "latin": "la",
    "maori": "mi", "malayalam": "ml", "welsh": "cy", "slovak": "sk", "telugu": "te", "persian": "fa",
    "latvian": "lv", "bengali": "bn", "serbian": "sr", "azerbaijani": "az", "slovenian": "sl", "kannada": "kn",
    "estonian": "et", "macedonian": "mk", "breton": "br", "basque": "eu", "icelandic": "is", "armenian": "hy",
    "nepali": "ne", "mongolian": "mn", "bosnian": "bs", "kazakh": "kk", "albanian": "sq", "swahili": "sw",
    "galician": "gl", "marathi": "mr", "punjabi": "pa", "sinhala": "si", "khmer": "km", "shona": "sn",
    "yoruba": "yo", "somali": "so", "afrikaans": "af", "occitan": "oc", "georgian": "ka", "belarusian": "be",
    "tajik": "tg", "sindhi": "sd", "gujarati": "gu", "amharic": "am", "yiddish": "yi", "lao": "lo",
    "uzbek": "uz", "faroese": "fo", "haitian creole": "ht", "pashto": "ps", "turkmen": "tk", "nynorsk": "nn",
    "maltese": "mt", "sanskrit": "sa", "luxembourgish": "lb", "myanmar": "my", "tibetan": "bo", "tagalog": "tl",
    "malagasy": "mg", "assamese": "as", "tatar": "tt", "hawaiian": "haw", "lingala": "ln", "hausa": "ha",
    "bashkir": "ba", "javanese": "jw", "sundanese": "su", "cantonese": "yue",
}


class CloudUnavailable(RuntimeError):
    """No key, no answer or a bad answer: the local Whisper does the job."""


def preset(cfg: dict) -> dict:
    """[whisper.<provider>] from config/llm.toml merged with config/local.toml [transcribe]."""
    all_ = tomllib.loads((CONFIG_DIR / "llm.toml").read_text(encoding="utf-8")).get("whisper", {})
    name = cfg.get("provider", "")
    if name not in all_:
        raise CloudUnavailable(f"unknown transcription provider '{name}', choose: local, {', '.join(all_)}")
    out = {**all_[name], **{k: v for k, v in cfg.items() if v not in (None, "")}, "provider": name}
    out["key"] = os.environ.get(out.get("key_env", ""), "").strip()
    if not out["key"]:
        raise CloudUnavailable(f"{name}: key {out.get('key_env')} missing in .env")
    return out


def lang_code(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    return v if len(v) in (2, 3) and v.isalpha() else NAMES.get(v)


def wav_bytes(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def piece_s(c: dict) -> float:
    """Longest piece that stays below the upload limit (16-bit mono WAV: 32 kB per second), with headroom."""
    by_size = float(c.get("max_mb", 25)) * 1024 * 1024 * 0.9 / (SR * 2)
    return min(float(c.get("chunk_minutes", 10)) * 60, by_size)


def transcribe(audio: np.ndarray, c: dict, cuts: list[int], language: str | None, log=print,
               timeout_s: float = 600) -> tuple[list[tuple[str, float, float, float | None]], str | None]:
    """cuts: sample positions (start of each piece, last = end). Returns raw words in source time + language."""
    raw: list[tuple[str, float, float, float | None]] = []
    langs: list[str | None] = []
    url = f"{c['base_url'].rstrip('/')}/audio/transcriptions"
    for i in range(len(cuts) - 1):
        a, b = cuts[i], cuts[i + 1]
        log(f"          cloud piece {i + 1}/{len(cuts) - 1} (until {b / SR / 60:.1f} min)")
        data = {"model": c["model"], "response_format": "verbose_json", "timestamp_granularities[]": "word"}
        if language:
            data["language"] = language
        if c.get("prompt"):
            data["prompt"] = c["prompt"]
        got = None
        for attempt in range(int(c.get("retries", 3)) + 1):
            try:
                r = httpx.post(url, headers={"Authorization": f"Bearer {c['key']}"}, data=data,
                               files={"file": (f"piece{i + 1}.wav", wav_bytes(audio[a:b]), "audio/wav")},
                               timeout=timeout_s)
                if r.status_code == 429 or r.status_code >= 500:
                    raise httpx.HTTPStatusError("busy", request=r.request, response=r)
                if r.status_code >= 400:
                    raise CloudUnavailable(f"{c['provider']} error {r.status_code}: {r.text[:200]}")
                try:
                    got = r.json()
                except ValueError as e:
                    raise CloudUnavailable(f"{c['provider']}: answer is not JSON ({r.text[:120]!r})") from e
                break
            except httpx.InvalidURL as e:
                raise CloudUnavailable(f"{c['provider']}: bad address {url}") from e
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                if attempt >= int(c.get("retries", 3)):
                    raise CloudUnavailable(f"{c['provider']} not reachable: {str(e)[:200]}") from e
                time.sleep(float(c.get("backoff_s", 4.0)) * (2 ** attempt))
        try:                                   # a proxy page or an odd answer: local Whisper does it instead
            words = got.get("words")
            if words is None:
                raise CloudUnavailable(f"{c['provider']} gave no word times (model {c['model']} may not support them)")
            off = a / SR
            for w in words:
                text = str(w.get("word", "")).strip()
                if text:
                    raw.append((text, off + float(w["start"]), off + float(w["end"]), None))
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            raise CloudUnavailable(f"{c['provider']}: unexpected answer ({type(e).__name__}: {str(e)[:120]})") from e
        langs.append(lang_code(got.get("language")))
    seen = [x for x in langs if x]
    lang = language or (max(dict.fromkeys(seen), key=seen.count) if seen else None)
    return raw, lang
