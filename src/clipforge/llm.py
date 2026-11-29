"""Language model providers (M14b): one way for all stages to call an LLM.

Providers come from config/llm.toml (presets) and the run's llm settings (profiles.toml, or config/local.toml
from `clipforge setup`). Kinds:
  ollama     local Ollama (/api/chat with a JSON schema), the default
  openai     any OpenAI-compatible server: OpenAI, OpenRouter, Groq, LM Studio, llama.cpp, vLLM, ...
  anthropic  Claude via the official anthropic SDK (structured output)
  gemini     Google Gemini (generateContent with a JSON schema)

make() returns a function prompt -> JSON text. The stages still validate every answer (the LLM picks ids,
the code computes times). Keys are read from the environment (.env), never stored elsewhere.
A call that fails after the retries raises LlmCallError (a ValueError: the stages count it like a bad
answer and fall back as they do for one); a missing key or server raises LlmUnavailable before any call.
"""

from __future__ import annotations

import json
import os
import time
import tomllib
from typing import Callable
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from .config import CONFIG_DIR

LlmFn = Callable[[str], str]


class LlmUnavailable(RuntimeError):
    """The provider cannot be used (no key, server not running, model missing)."""


class LlmCallError(ValueError):
    """A call failed after the retries (network, rate limit, refused). permanent: trying again cannot help
    (key rejected, no permission, model not found)."""

    def __init__(self, message: str, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


def presets() -> dict:
    return tomllib.loads((CONFIG_DIR / "llm.toml").read_text(encoding="utf-8"))


# what a run (config/local.toml, profiles.toml, options.json) may set; key_env and kind come only from llm.toml
RUN_FIELDS = ("provider", "backend", "model", "base_url", "num_ctx", "temperature", "effort", "max_tokens")


def resolve(llm: dict, ollama_url: str | None = None) -> dict:
    """The run's llm settings merged over the provider preset: kind, model, base_url, key, ..."""
    cfg = presets()
    name = llm.get("provider") or llm.get("backend") or "ollama"
    pre = cfg["providers"].get(name)
    if pre is None:
        raise LlmUnavailable(f"unknown LLM provider '{name}', choose one of: {', '.join(cfg['providers'])}")
    own = {k: v for k, v in llm.items() if k in RUN_FIELDS and v not in (None, "")}
    if not (pre.get("local") or name == "custom"):
        own.pop("base_url", None)          # a cloud key only ever goes to that provider's own address
    out = {**pre, **own, "provider": name}
    if out["kind"] == "ollama" and ollama_url and not llm.get("base_url"):
        out["base_url"] = ollama_url
    if name == "custom" and not out.get("base_url"):
        out["base_url"] = os.environ.get("CLIPFORGE_LLM_BASE_URL", "")
    env = out.get("key_env")
    out["key"] = os.environ.get(env, "").strip() if env else ""
    # on this computer (LM Studio, llama.cpp, a custom server on localhost): no key needed, checked before use
    host = urlsplit(out.get("base_url") or "").hostname or ""
    out["local"] = bool(pre.get("local")) or host in ("127.0.0.1", "localhost", "::1") or host.endswith(".localhost")
    out["call"] = cfg.get("call", {})
    return out


def describe(llm: dict) -> str:
    """Short name for logs and pages, e.g. "anthropic claude-opus-5-5"."""
    name = llm.get("provider") or llm.get("backend") or "ollama"
    return f"{name} {llm.get('model') or '?'}"


def is_local(llm: dict) -> bool:
    try:
        return bool(resolve(llm).get("local"))
    except LlmUnavailable:
        return False


def make(llm: dict, timeout_s: float, schema: type[BaseModel], ollama_url: str | None = None) -> LlmFn:
    """Check the provider (no paid call) and return prompt -> JSON text."""
    c = resolve(llm, ollama_url)
    if not c.get("model"):
        raise LlmUnavailable(f"no model chosen for {c['provider']}. Run: uv run clipforge setup")
    if c.get("key_env") and not c["key"] and not c["local"]:
        raise LlmUnavailable(f"{c['provider']}: key {c['key_env']} missing in .env. Run: uv run clipforge setup")
    kind = c["kind"]
    if kind == "ollama":
        _ollama_preflight(c)
        call = _ollama(c, timeout_s, schema)
    elif kind == "openai":
        if not c.get("base_url"):
            raise LlmUnavailable(f"{c['provider']}: no server address (base_url). Run: uv run clipforge setup")
        if c["local"]:
            _openai_preflight(c)
        call = _openai(c, timeout_s, schema)
    elif kind == "anthropic":
        call = _anthropic(c, timeout_s, schema)
    elif kind == "gemini":
        call = _gemini(c, timeout_s, schema)
    else:
        raise LlmUnavailable(f"unknown provider kind '{kind}'")
    return _with_retries(call, c["call"])


# --- retries ------------------------------------------------------------------

def _transient(e: Exception) -> bool:
    if isinstance(e, httpx.TimeoutException):
        return isinstance(e, httpx.ConnectTimeout)   # a read timeout (often 30 min) is not tried again
    if isinstance(e, httpx.TransportError):
        return True
    if isinstance(e, httpx.HTTPStatusError):
        return e.response.status_code == 429 or e.response.status_code >= 500
    return False


def _with_retries(call: LlmFn, cfg: dict) -> LlmFn:
    tries, wait = int(cfg.get("retries", 3)), float(cfg.get("backoff_s", 4.0))

    def run(prompt: str) -> str:
        for i in range(tries + 1):
            try:
                return call(prompt)
            except LlmCallError:
                raise
            except Exception as e:  # noqa: BLE001 - mapped to LlmCallError below
                if _transient(e) and i < tries:
                    time.sleep(wait * (2 ** i))
                    continue
                permanent = isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403, 404)
                raise LlmCallError(_explain(e), permanent) from e
        raise LlmCallError("no answer")
    return run


def _explain(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        body = e.response.text[:200]
        if code in (401, 403):
            return f"key rejected ({code}): check the key in .env. {body}"
        if code == 404:
            return f"model or address not found (404): {body}"
        if code == 429:
            return f"rate limit or credit used up (429): {body}"
        return f"HTTP {code}: {body}"
    return f"{type(e).__name__}: {str(e)[:300]}"


# --- Ollama ---------------------------------------------------------------------

def _ollama_preflight(c: dict) -> None:
    url = c["base_url"]
    try:
        r = httpx.get(f"{url}/api/tags", timeout=5)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LlmUnavailable(f"Ollama is not reachable at {url}. Start the Ollama app. ({e})") from e
    names = {m.get("name") for m in r.json().get("models", [])}
    if c["model"] not in names:
        raise LlmUnavailable(f"Ollama model '{c['model']}' not installed. Run: ollama pull {c['model']}")


def _ollama(c: dict, timeout_s: float, schema: type[BaseModel]) -> LlmFn:
    def call(prompt: str) -> str:
        body = {
            "model": c["model"],
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "format": schema.model_json_schema(),
            "keep_alive": 0,  # unload right after: RAM is the bottleneck (Whisper and the LLM never together)
            "options": {"num_ctx": c.get("num_ctx", 32768), "temperature": c.get("temperature", 0.2)},
        }
        r = httpx.post(f"{c['base_url']}/api/chat", json=body, timeout=timeout_s)
        r.raise_for_status()
        return r.json()["message"]["content"]
    return call


# --- OpenAI-compatible ------------------------------------------------------------

def _headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['key']}"} if c.get("key") else {}


def _openai_preflight(c: dict) -> None:
    """Local servers (LM Studio, llama.cpp, vLLM): is it running? (Free; cloud providers are not asked.)"""
    try:
        r = httpx.get(f"{c['base_url'].rstrip('/')}/models", headers=_headers(c), timeout=5)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LlmUnavailable(f"{c['provider']} is not reachable at {c['base_url']}: start the server. ({e})") from e


def _openai(c: dict, timeout_s: float, schema: type[BaseModel]) -> LlmFn:
    # servers differ: try a JSON schema first, then plain JSON mode, then nothing (the stages validate anyway)
    state = {"mode": 0, "temperature": c.get("temperature", 0.2)}
    modes = [
        {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}},
        {"type": "json_object"},
        None,
    ]

    def call(prompt: str) -> str:
        while True:
            body = {"model": c["model"], "messages": [{"role": "user", "content": prompt}]}
            if modes[state["mode"]] is not None:
                body["response_format"] = modes[state["mode"]]
            if state["temperature"] is not None:
                body["temperature"] = state["temperature"]
            r = httpx.post(f"{c['base_url'].rstrip('/')}/chat/completions", json=body, headers=_headers(c),
                           timeout=timeout_s)
            if r.status_code in (400, 422):
                text = r.text.lower()
                if "temperature" in text and state["temperature"] is not None:
                    state["temperature"] = None        # e.g. reasoning models accept only the default
                    continue
                if state["mode"] < len(modes) - 1 and ("response_format" in text or "json" in text or "schema" in text):
                    state["mode"] += 1
                    continue
            r.raise_for_status()
            msg = r.json()["choices"][0]["message"]
            return msg.get("content") or ""
    return call


# --- Anthropic (official SDK) ---------------------------------------------------------

def _anthropic(c: dict, timeout_s: float, schema: type[BaseModel]) -> LlmFn:
    import anthropic

    client = anthropic.Anthropic(api_key=c["key"], timeout=timeout_s, max_retries=int(c["call"].get("retries", 3)))

    state = {"effort": c.get("effort")}

    def send(prompt: str):
        kw = {"output_config": {"effort": state["effort"]}} if state["effort"] else {}
        return client.messages.parse(model=c["model"], max_tokens=int(c.get("max_tokens", 16000)),
                                     messages=[{"role": "user", "content": prompt}], output_format=schema, **kw)

    def call(prompt: str) -> str:
        try:
            try:
                resp = send(prompt)
            except anthropic.BadRequestError as e:
                if not (state["effort"] and "effort" in str(e.message).lower()):
                    raise
                state["effort"] = None             # older models have no effort setting: once without it
                resp = send(prompt)
        except anthropic.AuthenticationError as e:
            raise LlmCallError(f"Claude key rejected: check ANTHROPIC_API_KEY in .env ({e.message})", permanent=True) from e
        except anthropic.PermissionDeniedError as e:
            raise LlmCallError(f"Claude key lacks permissions: {e.message}", permanent=True) from e
        except anthropic.NotFoundError as e:
            raise LlmCallError(f"Claude model '{c['model']}' not found: {e.message}", permanent=True) from e
        except anthropic.RateLimitError as e:
            raise LlmCallError(f"Claude rate limit (the SDK retried already): {e.message}") from e
        except anthropic.APIStatusError as e:
            raise LlmCallError(f"Claude error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LlmCallError(f"no connection to Claude: {e}") from e
        if resp.stop_reason == "refusal":
            raise LlmCallError("Claude declined this request")
        if resp.stop_reason == "max_tokens":
            raise LlmCallError("Claude answer cut off (max_tokens): raise max_tokens in config/local.toml")
        if resp.parsed_output is not None:
            return resp.parsed_output.model_dump_json()
        return next((b.text for b in resp.content if b.type == "text"), "")
    return call


# --- Gemini --------------------------------------------------------------------------

def _gemini(c: dict, timeout_s: float, schema: type[BaseModel]) -> LlmFn:
    state = {"schema": True}
    model = c["model"].removeprefix("models/")

    def call(prompt: str) -> str:
        while True:
            gen = {"responseMimeType": "application/json"}
            if c.get("temperature") is not None:
                gen["temperature"] = c["temperature"]
            if state["schema"]:
                gen["responseJsonSchema"] = schema.model_json_schema()
            body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
            r = httpx.post(f"{c['base_url'].rstrip('/')}/models/{model}:generateContent", json=body,
                           headers={"x-goog-api-key": c["key"]}, timeout=timeout_s)
            if r.status_code == 400 and state["schema"] and "schema" in r.text.lower():
                state["schema"] = False      # older models: JSON mode only, the stages validate
                continue
            r.raise_for_status()
            data = r.json()
            cands = data.get("candidates") or []
            if not cands:
                reason = (data.get("promptFeedback") or {}).get("blockReason", "no answer")
                raise LlmCallError(f"Gemini gave no answer ({reason})")
            parts = (cands[0].get("content") or {}).get("parts") or []
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
    return call


# --- setup helpers (no paid call except test()) ------------------------------------------

def list_models(llm: dict, ollama_url: str | None = None) -> list[str]:
    """Models the provider offers (free: lists only)."""
    c = resolve(llm, ollama_url)
    kind = c["kind"]
    try:
        if kind == "ollama":
            r = httpx.get(f"{c['base_url']}/api/tags", timeout=10)
            r.raise_for_status()
            return sorted(m["name"] for m in r.json().get("models", []))
        if kind == "openai":
            r = httpx.get(f"{c['base_url'].rstrip('/')}/models", headers=_headers(c), timeout=15)
            r.raise_for_status()
            return sorted(m["id"] for m in r.json().get("data", []))
        if kind == "gemini":
            r = httpx.get(f"{c['base_url'].rstrip('/')}/models", headers={"x-goog-api-key": c["key"]},
                          params={"pageSize": 1000}, timeout=15)
            r.raise_for_status()
            return sorted(m["name"].removeprefix("models/") for m in r.json().get("models", [])
                          if "generateContent" in (m.get("supportedGenerationMethods") or []))
        if kind == "anthropic":
            import anthropic
            return [m.id for m in anthropic.Anthropic(api_key=c["key"], timeout=15).models.list()]
    except LlmUnavailable:
        raise
    except Exception as e:  # noqa: BLE001 - shown to the person in the setup
        raise LlmUnavailable(f"{c['provider']}: model list not available ({_explain(e)})") from e
    return []


class _Ping(BaseModel):
    ok: bool


def test(llm: dict, ollama_url: str | None = None, timeout_s: float = 120) -> tuple[bool, str, float]:
    """One tiny call (a fraction of a cent with paid providers): (works, message, seconds)."""
    t0 = time.time()
    try:
        fn = make(llm, timeout_s, _Ping, ollama_url)
        raw = fn('Reply with this JSON and nothing else: {"ok": true}')
        text = raw.strip().strip("`").removeprefix("json").strip()
        ok = _Ping.model_validate(json.loads(text)).ok
        return ok, "OK" if ok else f"unexpected answer: {raw[:120]}", time.time() - t0
    except (LlmUnavailable, LlmCallError) as e:
        return False, str(e), time.time() - t0
    except (ValueError, KeyError) as e:
        return False, f"unexpected answer: {str(e)[:160]}", time.time() - t0
