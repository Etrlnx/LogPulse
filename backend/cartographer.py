"""
Cartographer, LLM half: give every important message template a meaning.

The LLM reads templates, never raw lines. A dataset with millions of lines has
tens to hundreds of templates, so annotating the ones that matter costs a
handful of calls, and results are cached by template text so re-runs cost none.

Each annotation: meaning, severity, subsystem, whether the message tends to
signal a failure, and what each mined numeric slot measures.
"""
from __future__ import annotations

import hashlib
import json
from typing import Awaitable, Callable

from . import llm
from .config import CACHE, DATASETS, processed_dir

BATCH = 6
MAX_TEMPLATES = 60
CACHE_FILE = CACHE / "annotations.json"

SEVERITIES = ["info", "notice", "warning", "error", "critical"]
SIGNALS = ["none", "weak", "strong"]
SLOT_KINDS = ["latency", "duration", "size", "count", "percent", "code", "identifier", "other"]

SCHEMA = {
    "type": "object",
    "properties": {
        "templates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "meaning": {"type": "string"},
                    "severity": {"type": "string", "enum": SEVERITIES},
                    "subsystem": {"type": "string"},
                    "failure_signal": {"type": "string", "enum": SIGNALS},
                    "slots": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "metric": {"type": "string"},
                                "kind": {"type": "string", "enum": SLOT_KINDS},
                                "unit": {"type": "string"},
                            },
                            "required": ["metric", "kind", "unit"],
                        },
                    },
                },
                "required": ["id", "meaning", "severity", "subsystem", "failure_signal", "slots"],
            },
        }
    },
    "required": ["templates"],
}

SYSTEM = (
    "You are a site reliability engineer reading log message templates. In a template, <*> marks "
    "a variable part. For each template, reply with: meaning (one plain sentence, at most 20 words, "
    "what happened in operational terms); severity (info, notice, warning, error or critical, judged "
    "from the message itself, not only its log level); subsystem (one or two words such as network, "
    "storage, memory, kernel, scheduler, api, compute, auth, hardware, application); failure_signal "
    "(strong if this message usually means something is failing or about to fail, weak if it can "
    "precede trouble, none if routine); and slots: for each listed metric id, what that number "
    "measures (kind) and its unit (or empty). Use only the information given. Do not invent ids."
)


def _key(ds: str, template: str) -> str:
    return hashlib.sha1(f"{ds}\n{template}".encode()).hexdigest()[:16]


def _load_cache() -> dict:
    if CACHE_FILE.exists():
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    return {}


def _save_cache(c: dict) -> None:
    CACHE_FILE.write_text(json.dumps(c, indent=1), encoding="utf-8")


def select_templates(ds: str) -> list[dict]:
    """The templates worth a model call: most frequent, most error-prone, and every
    template that appears in the top anomalies' evidence."""
    out = processed_dir(ds)
    templates = json.loads((out / "templates.json").read_text(encoding="utf-8"))
    by_id = {t["id"]: t for t in templates}
    chosen: list[int] = []

    def add(tid: int) -> None:
        if tid in by_id and tid not in chosen:
            chosen.append(tid)

    anomalies_p = out / "anomalies.json"
    if anomalies_p.exists():
        for a in json.loads(anomalies_p.read_text(encoding="utf-8"))[:30]:
            for t in a.get("templates", [])[:3]:
                add(t["id"])
            for k in ("burst_template",):
                if a.get(k) is not None:
                    add(a[k])
            for tid in a.get("new_templates", [])[:3]:
                add(tid)
    for t in sorted(templates, key=lambda t: -(t["n_error"] + t["n_warn"]))[:20]:
        if t["n_error"] + t["n_warn"]:
            add(t["id"])
    for t in templates[:20]:
        add(t["id"])
    return [by_id[i] for i in chosen[:MAX_TEMPLATES]]


def _prompt(ds: str, batch: list[dict], slots_by_t: dict[int, list[dict]]) -> str:
    lines = [f"System: {DATASETS[ds]['title']}. {DATASETS[ds]['description']}", "", "Templates:"]
    for t in batch:
        lvl = []
        if t["n_error"]:
            lvl.append(f"{t['n_error']} at error level")
        if t["n_warn"]:
            lvl.append(f"{t['n_warn']} at warning level")
        lines.append(f"- id {t['id']}: {t['template']}")
        lines.append(f"  seen {t['count']:,} times{(', ' + ', '.join(lvl)) if lvl else ''}; "
                     f"components: {', '.join(t['components'][:3]) or 'unknown'}")
        lines.append(f"  example line: {t['example'][:220]}")
        for s in slots_by_t.get(t["id"], []):
            lines.append(f"  metric {s['id']}: the number after/near '{s['name']}' "
                         f"(median {s['sample_median']:g}, p95 {s['sample_p95']:g})")
    return "\n".join(lines)


async def annotate(
    ds: str,
    on_call: Callable[[dict], Awaitable[None]] | None = None,
    on_progress: Callable[[dict], Awaitable[None]] | None = None,
) -> dict:
    """Annotate selected templates (cache first). Returns {template_id: annotation}."""
    out = processed_dir(ds)
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    slots_by_t: dict[int, list[dict]] = {}
    for s in metrics:
        slots_by_t.setdefault(s["template_id"], []).append(s)

    cache = _load_cache()
    chosen = select_templates(ds)
    result: dict[int, dict] = {}
    todo = []
    for t in chosen:
        hit = cache.get(_key(ds, t["template"]))
        if hit:
            result[t["id"]] = {**hit, "cached": True}
        else:
            todo.append(t)

    calls, failures = 0, []
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        want = {t["id"]: t for t in batch}
        for attempt in (1, 2):
            pending = [t for t in batch if t["id"] not in result]
            if not pending:
                break
            try:
                r = await llm.chat_json(SYSTEM, _prompt(ds, pending, slots_by_t), SCHEMA,
                                        max_tokens=180 * len(pending) + 200, on_progress=on_progress)
            except llm.LLMError as e:
                failures.append(str(e)[:200])
                if on_call:
                    await on_call({"ok": False, "error": str(e)[:200], "attempt": attempt,
                                   "templates": [t["id"] for t in pending]})
                if isinstance(e, llm.LLMConnectionError):
                    break
                continue
            calls += 1
            got = 0
            for a in r.data.get("templates", []):
                tid = a.get("id")
                if tid not in want or tid in result:
                    continue  # the model may not invent or repeat ids
                ann = {
                    "meaning": str(a.get("meaning", "")).strip()[:200],
                    "severity": a.get("severity") if a.get("severity") in SEVERITIES else "info",
                    "subsystem": str(a.get("subsystem", "")).strip().lower()[:30],
                    "failure_signal": a.get("failure_signal") if a.get("failure_signal") in SIGNALS else "none",
                    "slots": [
                        s for s in a.get("slots", [])
                        if s.get("metric") in {m["id"] for m in slots_by_t.get(tid, [])}
                    ],
                    "model": r.model,
                }
                result[tid] = ann
                cache[_key(ds, want[tid]["template"])] = ann
                got += 1
            if on_call:
                await on_call({"ok": True, "attempt": attempt, "ms": r.latency_ms,
                               "tokens_in": r.tokens_in, "tokens_out": r.tokens_out,
                               "templates": [t["id"] for t in pending], "annotated": got})
        _save_cache(cache)

    payload = {str(k): v for k, v in result.items()}
    (out / "annotations.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return {"selected": len(chosen), "annotated": len(result),
            "from_cache": sum(1 for v in result.values() if v.get("cached")),
            "llm_calls": calls, "failures": failures}
