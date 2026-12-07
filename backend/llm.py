"""
Ollama client. Every call is a real HTTP request to the local Ollama server.
Failures raise (never return a placeholder string), so callers can retry or
degrade visibly. Structured output: the JSON schema goes in `format`, which
makes a small local model return valid JSON reliably.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

import httpx


def _base() -> str:
    host = os.environ.get("OLLAMA_HOST", "").strip()
    if not host or host.startswith("0.0.0.0"):
        return "http://127.0.0.1:11434"  # 127.0.0.1, not localhost: avoids an IPv6 miss on Windows
    if not host.startswith(("http://", "https://")):
        host = f"http://{host}"
    if host.count(":") < 2:
        host = f"{host}:11434"
    return host.rstrip("/")


BASE = _base()
MODEL = os.environ.get("LOGPULSE_MODEL", "qwen3.5:9b")
TIMEOUT_S = float(os.environ.get("LOGPULSE_LLM_TIMEOUT", "240"))
# qwen3.5 is a thinking model; with thinking on, hidden reasoning eats the
# token budget. Off unless LOGPULSE_THINK=1.
THINK = os.environ.get("LOGPULSE_THINK", "0").lower() in ("1", "true", "yes")


class LLMError(RuntimeError):
    pass


class LLMConnectionError(LLMError):
    pass


class LLMTimeoutError(LLMError):
    pass


@dataclass
class LLMResult:
    data: dict | list
    text: str
    model: str
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    raw: dict = field(default_factory=dict, repr=False)


async def chat_json(
    system: str,
    user: str,
    schema: dict,
    max_tokens: int = 900,
    temperature: float = 0.2,
    timeout: float = TIMEOUT_S,
) -> LLMResult:
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "format": schema,
        "stream": False,
        "think": THINK,
        "keep_alive": "30m",
        "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": 8192},
    }
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"{BASE}/api/chat", json=payload)
    except httpx.ConnectError as e:
        raise LLMConnectionError(f"Ollama not reachable at {BASE}") from e
    except httpx.TimeoutException as e:
        raise LLMTimeoutError(f"Ollama did not answer within {timeout:.0f}s") from e
    latency_ms = round((time.monotonic() - started) * 1000)
    if r.status_code == 404:
        raise LLMError(f"Model '{MODEL}' not found. Run: ollama pull {MODEL}")
    if r.status_code != 200:
        raise LLMError(f"Ollama HTTP {r.status_code}: {r.text[:300]}")
    raw = r.json()
    if "error" in raw:
        raise LLMError(f"Ollama error: {raw['error']}")
    text = (raw.get("message") or {}).get("content", "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError(f"Model returned invalid JSON ({e}); first 200 chars: {text[:200]!r}") from e
    return LLMResult(
        data=data,
        text=text,
        model=MODEL,
        latency_ms=latency_ms,
        tokens_in=raw.get("prompt_eval_count", 0),
        tokens_out=raw.get("eval_count", 0),
        raw=raw,
    )


async def health() -> dict:
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"{BASE}/api/tags")
            r.raise_for_status()
            models = [m["name"] for m in r.json().get("models", [])]
        return {"reachable": True, "model": MODEL, "model_present": MODEL in models, "models": models}
    except Exception as e:  # noqa: BLE001 - health is a probe, report whatever happened
        return {"reachable": False, "model": MODEL, "model_present": False, "error": str(e)[:200]}
