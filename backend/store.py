"""Read-side access to everything a run produced, plus raw-line lookups for evidence."""
from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import pandas as pd

from .config import DATASETS, events_glob, processed_dir


def _read(ds: str, name: str):
    p = processed_dir(ds) / name
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    return v


def records(df: pd.DataFrame) -> list[dict]:
    return [{k: _clean(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def status(ds: str) -> dict:
    out = processed_dir(ds)
    ev = _read(ds, "evaluation.json")
    brief = _read(ds, "brief.json")
    return {
        "id": ds,
        **{k: DATASETS[ds][k] for k in ("title", "kind", "window", "label_kind")},
        "ingested": (out / "ingest.json").exists(),
        "analyzed": (out / "anomalies.json").exists(),
        "annotated": (out / "annotations.json").exists(),
        "briefed": bool(brief and brief.get("headline")),
        "profile": _read(ds, "profile.json"),
        "headline": ev.get("headline") if ev else None,
    }


def profile(ds: str):
    return _read(ds, "profile.json")


def evaluation(ds: str):
    return _read(ds, "evaluation.json")


def brief(ds: str):
    return _read(ds, "brief.json")


def metrics(ds: str):
    return _read(ds, "metrics.json") or []


def windows(ds: str) -> list[dict]:
    p = processed_dir(ds) / "windows.parquet"
    if not p.exists():
        return []
    return records(pd.read_parquet(p))


def component_windows(ds: str, top: int = 6) -> dict:
    p = processed_dir(ds) / "component_windows.parquet"
    if not p.exists():
        return {"components": [], "rows": []}
    df = pd.read_parquet(p)
    keep = df.groupby("component")["n"].sum().sort_values(ascending=False).head(top).index.tolist()
    df = df[df["component"].isin(keep)]
    return {"components": keep, "rows": records(df)}


def templates(ds: str) -> list[dict]:
    t = _read(ds, "templates.json") or []
    ann = _read(ds, "annotations.json") or {}
    slots: dict[int, list] = {}
    for m in metrics(ds):
        slots.setdefault(m["template_id"], []).append({k: m[k] for k in ("id", "name", "sample_median",
                                                                         "sample_p95", "position")})
    for x in t:
        x["annotation"] = ann.get(str(x["id"]))
        x["metrics"] = slots.get(x["id"], [])
    return t


def template_series(ds: str, tid: int) -> list[dict]:
    p = processed_dir(ds) / "template_windows.parquet"
    df = pd.read_parquet(p, filters=[("template_id", "==", tid)])
    return records(df[["w", "n"]])


def anomalies(ds: str, detector: str | None = None, severity: str | None = None,
              limit: int = 200) -> dict:
    a = _read(ds, "anomalies.json") or []
    total = len(a)
    if detector:
        a = [x for x in a if x["detector"] == detector]
    if severity:
        a = [x for x in a if x["severity"] == severity]
    return {"total": total, "matched": len(a), "items": a[:limit]}


def incidents(ds: str, limit: int = 200) -> dict:
    inc = _read(ds, "incidents.json") or []
    return {"total": len(inc), "items": inc[:limit]}


def anomaly(ds: str, aid: str):
    for x in _read(ds, "anomalies.json") or []:
        if x["id"] == aid:
            return x
    return None


LINE_COLS = "line_id, ts, component, module, host, level, session_id, template_id, content"


def lines(ds: str, ids: list[int] | None = None, start: str | None = None, end: str | None = None,
          template_ids: list[int] | None = None, session: str | None = None,
          errors_only: bool = False, limit: int = 50) -> list[dict]:
    """Raw log lines: the evidence behind every claim. Labels are not returned."""
    where = []
    params: list = []
    if ids:
        where.append(f"line_id in ({','.join(str(int(i)) for i in ids[:500])})")
    if start:
        where.append("ts >= ?::timestamp")
        params.append(start)
    if end:
        where.append("ts < ?::timestamp")
        params.append(end)
    if template_ids:
        where.append(f"template_id in ({','.join(str(int(t)) for t in template_ids[:50])})")
    if session:
        where.append("session_id = ?")
        params.append(session)
    if errors_only:
        where.append("(is_error or is_warn)")
    sql = f"select {LINE_COLS} from read_parquet('{events_glob(ds)}')"
    if where:
        sql += " where " + " and ".join(where)
    sql += f" order by ts limit {max(1, min(int(limit), 500))}"
    return records(duckdb.connect().execute(sql, params).fetchdf())


def anomaly_lines(ds: str, aid: str, limit: int = 12) -> list[dict]:
    """Representative raw lines for an anomaly: its evidence templates inside its window,
    errors first; for session anomalies, the flagged sessions' own lines."""
    a = anomaly(ds, aid)
    if not a:
        return []
    if a.get("sessions"):
        out: list[dict] = []
        for s in a["sessions"][:2]:
            out += lines(ds, session=s, limit=limit)
        return out[:limit * 2]
    # evidence templates are ordered by relevance (a metric's own message first), so
    # each gets a share of the lines, most relevant first, errors before the rest
    tids = [t["id"] for t in a.get("templates", [])[:3]]
    share = max(2, -(-limit // max(1, len(tids))))
    got: list[dict] = []
    seen: set[int] = set()
    for tid in tids:
        for errors in (True, False):
            if sum(1 for g in got if g["template_id"] == tid) >= share:
                break
            for x in lines(ds, start=a["start"], end=a["end"], template_ids=[tid], errors_only=errors,
                           limit=share):
                if x["line_id"] not in seen and sum(1 for g in got if g["template_id"] == tid) < share:
                    got.append(x)
                    seen.add(x["line_id"])
    return got[:limit]


def exists(ds: str) -> bool:
    return ds in DATASETS


def path_of(ds: str) -> Path:
    return processed_dir(ds)


def terrain(ds: str, cols: int = 72, rows: int = 8, max_anoms: int = 36, max_links: int = 14) -> dict:
    """A compact time x component grid for the home page's 3D log terrain:
    log volume per cell (log scale, 0..1), error share, and where the top
    anomalies and early-signal links fall. Real data, downsampled."""
    import numpy as np

    p = processed_dir(ds) / "component_windows.parquet"
    if not p.exists():
        return {}
    df = pd.read_parquet(p)
    wins = sorted(df["w"].unique())
    if not wins:
        return {}
    keep = df.groupby("component")["n"].sum().sort_values(ascending=False).head(rows).index.tolist()
    widx = {w: i for i, w in enumerate(wins)}
    col_of = lambda i: min(cols - 1, int(i * cols / len(wins)))  # noqa: E731
    n = np.zeros((len(keep), cols))
    err = np.zeros((len(keep), cols))
    rix = {c: i for i, c in enumerate(keep)}
    sub = df[df["component"].isin(keep)]
    for c, w, cnt, e in zip(sub["component"], sub["w"], sub["n"], sub["err"].fillna(0)):
        j = col_of(widx[w])
        n[rix[c], j] += cnt
        err[rix[c], j] += e
    vol = np.log1p(n)
    vol = vol / vol.max() if vol.max() > 0 else vol
    share = np.divide(err, n, out=np.zeros_like(err), where=n > 0)

    items = anomalies(ds, None, None, 5000)["items"]
    by_id = {}
    for a in items:
        lo, hi = col_of(a["i_start"]), col_of(a["i_end"])
        r = int(np.argmax(err[:, lo:hi + 1].sum(axis=1) + 1e-6 * n[:, lo:hi + 1].sum(axis=1)))
        by_id[a["id"]] = {"id": a["id"], "col": lo, "row": r, "severity": a["severity"],
                          "title": a["title"], "score": a["score"]}
    seen, marks = set(), []
    quota = {"high": round(max_anoms * 0.7), "medium": max_anoms - round(max_anoms * 0.7)}
    for sev, n_max in quota.items():  # mostly high, some medium; one mark per cell keeps it readable
        got = 0
        for a in sorted((x for x in by_id.values() if x["severity"] == sev), key=lambda x: -x["score"]):
            if (a["col"], a["row"]) in seen:
                continue
            seen.add((a["col"], a["row"]))
            marks.append(a)
            got += 1
            if got >= n_max:
                break
    links = []
    for a in items:
        for later in a.get("precedes") or []:  # a is the precursor; `later` is the anomaly it came before
            s, t = by_id.get(a["id"]), by_id.get(later["id"])
            if s and t and s["col"] < t["col"]:
                links.append({"from": [s["col"], s["row"]], "to": [t["col"], t["row"]], "lead": later["lead"],
                              "from_id": a["id"], "to_id": later["id"]})
    by_target = {}
    for l in links:  # noqa: E741 - one arc per failure, the longest lead
        k = tuple(l["to"])
        if k not in by_target or (l["to"][0] - l["from"][0]) > (by_target[k]["to"][0] - by_target[k]["from"][0]):
            by_target[k] = l
    links = sorted(by_target.values(), key=lambda l: l["to"][0])  # noqa: E741
    if len(links) > max_links:  # spread along time
        step = len(links) / max_links
        links = [links[int(i * step)] for i in range(max_links)]
    prof = profile(ds) or {}
    return {
        "dataset": ds, "rows": keep, "cols": cols,
        "volume": np.round(vol, 3).tolist(), "errors": np.round(share, 3).tolist(),
        "anomalies": marks, "links": links,
        "start": str(wins[0]), "end": str(wins[-1]), "windows": len(wins),
        "window": prof.get("window"), "lines": prof.get("lines"), "total_anomalies": len(items),
    }
