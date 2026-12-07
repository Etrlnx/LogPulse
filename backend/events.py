"""
Event bus. Every agent step, LLM call, finding and failure goes through
publish() as one schema; the dashboard is a live view over this stream.
Each event is chained to the previous one with SHA-256 (prev_hash -> hash),
so the ledger is tamper-evident.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from itertools import count

_counter = count(1)
_history: list[dict] = []
_subscribers: set[asyncio.Queue] = set()
_last_hash = "GENESIS"
_loop: asyncio.AbstractEventLoop | None = None
MAX_HISTORY = 5000


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def _chain(prev: str, event: dict) -> str:
    payload = json.dumps(event, sort_keys=True, default=str).encode()
    return hashlib.sha256(prev.encode() + b":" + payload).hexdigest()[:12]


def _publish_sync(event: dict) -> dict:
    global _last_hash
    event = dict(event)
    event["id"] = next(_counter)
    event["ts"] = round(time.time(), 3)
    event["prev_hash"] = _last_hash
    event["hash"] = _chain(_last_hash, event)
    _last_hash = event["hash"]
    _history.append(event)
    if len(_history) > MAX_HISTORY:
        del _history[: len(_history) - MAX_HISTORY]
    for q in list(_subscribers):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            _subscribers.discard(q)
    return event


async def publish(event: dict) -> dict:
    return _publish_sync(event)


async def broadcast(event: dict) -> None:
    """Ephemeral event (live token stream): sent to subscribers now, but not
    chained or kept, so the ledger holds decisions, not keystrokes."""
    event = {**event, "ts": round(time.time(), 3), "ephemeral": True}
    for q in list(_subscribers):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            _subscribers.discard(q)


def publish_threadsafe(event: dict) -> None:
    """Publish from a worker thread (CPU-heavy steps run off the event loop)."""
    if _loop is None or _loop.is_closed():
        _publish_sync(event)
        return
    _loop.call_soon_threadsafe(_publish_sync, event)


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=2000)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def history(limit: int | None = None) -> list[dict]:
    return _history[-limit:] if limit else list(_history)


def verify_chain() -> dict:
    """Recompute every hash in the retained window."""
    ok = 0
    for i, ev in enumerate(_history):
        body = {k: v for k, v in ev.items() if k != "hash"}
        if _chain(ev["prev_hash"], body) != ev["hash"]:
            return {"ok": False, "checked": i, "broken_at": ev["id"]}
        if i and ev["prev_hash"] != _history[i - 1]["hash"]:
            return {"ok": False, "checked": i, "broken_at": ev["id"]}
        ok += 1
    return {"ok": True, "checked": ok}
