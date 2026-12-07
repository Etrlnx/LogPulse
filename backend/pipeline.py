"""
The LogPulse agent graph (LangGraph).

  scout ──> baseline ──┬─> detect (error_spike)   ─┐
                       ├─> detect (metric_shift)  ─┤
                       ├─> ...one per detector...  ─┼─> triage ──> END
                       └─> detect (sequence)      ─┘

- scout     (I Scout)         raw logs -> canonical Parquet + templates (skipped if cached)
- baseline  (II Cartographer) per-window baselines and mined metrics
- detect    (III Sentinel)    one parallel branch per detector, fanned out with Send
- triage    (III Sentinel)    rank, corroborate, score against labels, persist

Heavy work runs in worker threads so the API stays responsive. Every step
publishes start/end events with real durations to the event bus. A
checkpointer is attached from the start: each run is a thread whose state can
be inspected, and the human review gate will pause on it.
"""
from __future__ import annotations

import asyncio
import operator
import time
import uuid
from typing import Annotated, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from . import baseline, events, ingest, sentinel
from .config import DATASETS

AGENTS = {
    "scout": ("I", "Scout"),
    "baseline": ("II", "Cartographer"),
    "detect": ("III", "Sentinel"),
    "triage": ("III", "Sentinel"),
}


class RunState(TypedDict, total=False):
    run_id: str
    dataset: str
    force_ingest: bool
    ingest: dict
    profile: dict
    candidates: Annotated[list, operator.add]  # each detector branch appends
    triage: dict


async def _emit(kind: str, node: str, state: dict, **extra) -> None:
    num, name = AGENTS[node]
    await events.publish({
        "type": kind, "agent": name, "numeral": num, "node": node,
        "dataset": state.get("dataset"), "run_id": state.get("run_id"), **extra,
    })


async def _step(node: str, state: dict, fn, summary, **label):
    """Run fn in a thread, wrapped in agent_start / agent_end (or agent_fail) events."""
    await _emit("agent_start", node, state, **label)
    t0 = time.monotonic()
    try:
        result = await asyncio.to_thread(fn)
    except Exception as e:
        await _emit("agent_fail", node, state, error=f"{type(e).__name__}: {e}"[:400],
                    ms=round((time.monotonic() - t0) * 1000), **label)
        raise
    await _emit("agent_end", node, state, ms=round((time.monotonic() - t0) * 1000),
                summary=summary(result), **label)
    return result


# ---------------------------------------------------------------- nodes

async def scout(state: RunState) -> dict:
    ds = state["dataset"]
    if ingest.is_ingested(ds) and not state.get("force_ingest"):
        import json
        from .config import processed_dir
        info = json.loads((processed_dir(ds) / "ingest.json").read_text(encoding="utf-8"))
        await _emit("agent_end", "scout", state, ms=0, cached=True,
                    summary=f"Using parsed data: {info['lines']:,} lines, {info['templates']} templates")
        return {"ingest": info}

    def progress(done: int, total: int) -> None:
        events.publish_threadsafe({"type": "progress", "agent": "Scout", "numeral": "I", "node": "scout",
                                   "dataset": ds, "run_id": state["run_id"], "done": done, "total": total})

    info = await _step("scout", state, lambda: ingest.ingest(ds, progress=progress),
                       lambda r: f"Parsed {r['lines']:,} lines into {r['templates']} templates in {r['seconds']}s")
    return {"ingest": info}


async def build_baseline(state: RunState) -> dict:
    ds = state["dataset"]
    prof = await _step("baseline", state, lambda: baseline.build(ds),
                       lambda p: (f"{p['windows']:,} windows of {p['window']}, "
                                  f"{p['metric_slots']} metrics mined from log parameters"))
    return {"profile": prof}


def fan_out(state: RunState) -> list[Send]:
    return [Send("detect", {"dataset": state["dataset"], "run_id": state["run_id"], "detector": name})
            for name in sentinel.DETECTORS]


async def detect(payload: dict) -> dict:
    name = payload["detector"]
    found = await _step("detect", payload, lambda: sentinel.run_detector(payload["dataset"], name),
                        lambda c: f"{name}: {len(c)} candidate{'s' if len(c) != 1 else ''}",
                        detector=name)
    return {"candidates": found}


async def triage(state: RunState) -> dict:
    ds = state["dataset"]
    res = await _step("triage", state, lambda: sentinel.triage(ds, state.get("candidates", [])),
                      lambda r: (f"{r['anomalies']} anomalies ranked; window recall "
                                 f"{r['evaluation']['overall']['recall']}, precision "
                                 f"{r['evaluation']['overall']['precision']}"))
    return {"triage": res}


# ---------------------------------------------------------------- graph

def build_graph():
    g = StateGraph(RunState)
    g.add_node("scout", scout)
    g.add_node("baseline", build_baseline)
    g.add_node("detect", detect)
    g.add_node("triage", triage)
    g.add_edge(START, "scout")
    g.add_edge("scout", "baseline")
    g.add_conditional_edges("baseline", fan_out, ["detect"])
    g.add_edge("detect", "triage")
    g.add_edge("triage", END)
    return g.compile(checkpointer=InMemorySaver())


GRAPH = build_graph()

TOPOLOGY = {
    "nodes": [{"id": k, "numeral": v[0], "agent": v[1]} for k, v in AGENTS.items()],
    "edges": [["scout", "baseline"], ["baseline", "detect"], ["detect", "triage"]],
    "fan_out": {"detect": list(sentinel.DETECTORS)},
}


async def run(dataset: str, force_ingest: bool = False) -> dict:
    if dataset not in DATASETS:
        raise ValueError(f"Unknown dataset {dataset!r}")
    run_id = f"RUN-{uuid.uuid4().hex[:8]}"
    await events.publish({"type": "run_start", "dataset": dataset, "run_id": run_id})
    t0 = time.monotonic()
    try:
        final = await GRAPH.ainvoke(
            {"run_id": run_id, "dataset": dataset, "force_ingest": force_ingest, "candidates": []},
            config={"configurable": {"thread_id": run_id}},
        )
    except Exception as e:
        await events.publish({"type": "run_fail", "dataset": dataset, "run_id": run_id,
                              "error": f"{type(e).__name__}: {e}"[:400]})
        raise
    await events.publish({"type": "run_end", "dataset": dataset, "run_id": run_id,
                          "ms": round((time.monotonic() - t0) * 1000),
                          "anomalies": final["triage"]["anomalies"]})
    return {"run_id": run_id, "triage": final["triage"], "profile": final["profile"]}


if __name__ == "__main__":
    import sys

    async def _main(ds: str) -> None:
        q = events.subscribe()
        task = asyncio.create_task(run(ds))
        while not (task.done() and q.empty()):
            try:
                ev = await asyncio.wait_for(q.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if ev["type"] in ("agent_end", "agent_fail", "run_end", "run_fail"):
                tag = f"{ev.get('numeral', '')} {ev.get('agent', '')}".strip()
                print(f"[{ev['hash']}] {ev['type']:<11} {tag:<16} {ev.get('ms', '')}ms  "
                      f"{ev.get('summary') or ev.get('error') or ''}", flush=True)
        task.result()

    asyncio.run(_main(sys.argv[1] if len(sys.argv) > 1 else "openstack"))
