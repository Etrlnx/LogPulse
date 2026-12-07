"""
V Correlator: groups the anomalies the Skeptic upheld into incidents, and
names the likely root cause.

Deterministic. Two upheld anomalies belong to the same incident when they are
close in time (at most GAP windows apart) AND share something concrete: a
component, a message template, or an early-signal link (one precedes the
other). Linked pairs are merged with union-find, so chains form naturally.

Two guards keep incidents meaningful: a component that carries most of the
log (KERNEL is 91% of BGL) is not evidence of a link, and an incident may not
grow past MAX_SPAN windows.

Root cause: the earliest anomaly in the incident (ties go to the stronger
one), with its component and its top template. The chain lists every member
with its offset from the root, so an operator can read the incident as a
story: what went first, what followed, and how long it took.
"""
from __future__ import annotations

import json
from collections import Counter

import pandas as pd

from .config import DATASETS, processed_dir

GAP = 2          # windows between linked anomalies
MAX_SPAN = 24    # windows an incident may cover, root to last member
DOMINANT = 0.5   # a component with this share of all lines links nothing (it is everywhere)


def _components(a: dict, templates: dict, skip: set[str] = frozenset()) -> set[str]:
    out = set()
    for t in a.get("templates", [])[:3]:
        out.update(templates.get(t["id"], {}).get("components", [])[:2])
    return out - skip


def correlate(ds: str) -> dict:
    out = processed_dir(ds)
    anomalies = json.loads((out / "anomalies.json").read_text(encoding="utf-8"))
    templates = {t["id"]: t for t in json.loads((out / "templates.json").read_text(encoding="utf-8"))}
    wsec = DATASETS[ds]["window_s"]

    up = [a for a in anomalies if a.get("skeptic", {}).get("verdict", "upheld") == "upheld"]
    up.sort(key=lambda a: (a["i_start"], -a["z"]))
    idx = {a["id"]: i for i, a in enumerate(up)}
    prof = json.loads((out / "profile.json").read_text(encoding="utf-8"))
    dominant = {c["component"] for c in prof.get("components", []) if c["n"] >= DOMINANT * max(1, prof["lines"])}
    comps = [_components(a, templates, dominant) for a in up]
    all_comps = [_components(a, templates) for a in up]  # for display
    tids = [{t["id"] for t in a.get("templates", [])[:3]} for a in up]

    parent = list(range(len(up)))
    lo = [a["i_start"] for a in up]
    hi = [a["i_end"] for a in up]

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int, why: str) -> None:
        ri, rj = find(i), find(j)
        if ri == rj:
            return
        if max(hi[ri], hi[rj]) - min(lo[ri], lo[rj]) > MAX_SPAN:
            return  # would make the incident too long to be one event
        parent[rj] = ri
        lo[ri], hi[ri] = min(lo[ri], lo[rj]), max(hi[ri], hi[rj])
        reasons[(min(i, j), max(i, j))] = why

    reasons: dict[tuple[int, int], str] = {}
    for i, a in enumerate(up):
        for p in a.get("precedes", []):
            j = idx.get(p["id"])
            if j is not None:
                union(i, j, f"early signal, {p['lead']} ahead")
        for j in range(i + 1, len(up)):
            b = up[j]
            if b["i_start"] - a["i_end"] > GAP:
                break  # sorted by start: nothing later can be close
            if comps[i] & comps[j]:
                union(i, j, f"same component ({sorted(comps[i] & comps[j])[0]})")
            elif tids[i] & tids[j]:
                union(i, j, f"same message (T{sorted(tids[i] & tids[j])[0]})")

    groups: dict[int, list[int]] = {}
    for i in range(len(up)):
        groups.setdefault(find(i), []).append(i)

    incidents = []
    for members in groups.values():
        items = sorted((up[i] for i in members), key=lambda a: (a["i_start"], -a["z"]))
        root = items[0]
        t0 = pd.Timestamp(root["start"])
        high = next((a for a in items if a["severity"] == "high"), None)
        comp_count = Counter(c for i in members for c in all_comps[i])
        sev_rank = {"high": 3, "medium": 2, "low": 1}
        top = max(items, key=lambda a: a["score"])
        root_t = root.get("templates", [{}])[0] if root.get("templates") else {}
        links = sorted({reasons[k] for k in reasons if k[0] in members and k[1] in members})
        incidents.append({
            "start": root["start"],
            "end": max(a["end"] for a in items),
            "severity": max((a["severity"] for a in items), key=lambda s: sev_rank[s]),
            "score": round(min(1.0, top["score"] + 0.05 * min(len(items) - 1, 4)), 3),
            "title": top["title"] if len(items) == 1 else f"{top['title']} with {len(items) - 1} related anomal"
                     f"{'y' if len(items) == 2 else 'ies'}",
            "anomalies": [a["id"] for a in items],
            "detectors": sorted({a["detector"] for a in items}),
            "components": [c for c, _ in comp_count.most_common(4)],
            "root": {"anomaly": root["id"], "title": root["title"], "detector": root["detector"],
                     "component": next(iter(sorted(comps[idx[root["id"]]] or all_comps[idx[root["id"]]])), None),
                     "template": root_t.get("id"), "template_text": root_t.get("template", "")[:160]},
            "chain": [{"id": a["id"], "detector": a["detector"], "title": a["title"], "severity": a["severity"],
                       "offset_s": int((pd.Timestamp(a["start"]) - t0).total_seconds())} for a in items[:12]],
            "lead_s": int((pd.Timestamp(high["start"]) - t0).total_seconds())
                      if high and high is not root else None,
            "links": links[:6],
            "sessions": sum(a.get("session_count", 0) for a in items),
            "truth": {"overlaps_label": any(a["truth"]["overlaps_label"] for a in items)},
        })

    incidents.sort(key=lambda x: -x["score"])
    for k, inc in enumerate(incidents):
        inc["id"] = f"I-{k + 1:03d}"
    by_anom = {aid: inc["id"] for inc in incidents for aid in inc["anomalies"]}
    for a in anomalies:
        a["incident"] = by_anom.get(a["id"])
    (out / "anomalies.json").write_text(json.dumps(anomalies, indent=1, default=str), encoding="utf-8")
    (out / "incidents.json").write_text(json.dumps(incidents, indent=1, default=str), encoding="utf-8")

    multi = [i for i in incidents if len(i["anomalies"]) > 1]
    summary = {
        "incidents": len(incidents), "from_anomalies": len(up),
        "multi": len(multi),
        "largest": max((len(i["anomalies"]) for i in incidents), default=0),
        "by_severity": dict(Counter(i["severity"] for i in incidents)),
        "with_lead": sum(1 for i in incidents if i["lead_s"]),
    }
    evp = out / "evaluation.json"
    ev = json.loads(evp.read_text(encoding="utf-8"))
    ev["correlator"] = {**summary, **({"overlapping_labels": sum(i["truth"]["overlaps_label"] for i in incidents)}
                                      if DATASETS[ds].get("labelled", True) else {})}
    evp.write_text(json.dumps(ev, indent=1), encoding="utf-8")
    return summary
