"""
Cartographer, deterministic half: map what "normal" looks like.

- Per-window series: volume, errors, warnings, distinct templates, labelled lines.
- Per-window, per-component and per-template counts.
- Metric mining: numeric parameter slots inside templates (for example the
  `time: <*>` slot in OpenStack API lines) become per-window metric series,
  so logs yield metrics without a separate metrics feed.

Labels are stored for scoring only. No detector reads them.
"""
from __future__ import annotations

import json
import re
from collections import Counter

import duckdb
import numpy as np
import pandas as pd

from .config import DATASETS, events_glob, processed_dir

_NUM = re.compile(r"^-?\d+(?:\.\d+)?$")
_STRIP = "[](),;\"'"
# a number followed by one of these is a measurement ("finished in 120 ms")
_UNITS = {"ms", "msec", "millis", "milliseconds", "s", "sec", "secs", "seconds", "us", "ns",
          "bytes", "b", "kb", "mb", "gb", "%", "percent", "items", "rows", "records"}


def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect()


def _ev(ds: str) -> str:
    return f"read_parquet('{events_glob(ds)}')"


def windows(ds: str) -> pd.DataFrame:
    w = DATASETS[ds]["window"]
    df = _con().execute(f"""
        select time_bucket(INTERVAL '{w}', ts) as w,
               count(*) as n,
               sum(is_error::int) as err,
               sum(is_warn::int) as warn,
               count(distinct template_id) as ntpl,
               sum(label::int) as lab_lines,
               count(distinct case when label = 1 then coalesce(session_id, host, '') end) as lab_units
        from {_ev(ds)} group by 1 order by 1
    """).fetchdf()
    return df

def add_rolling(win: pd.DataFrame, ds: str) -> pd.DataFrame:
    """Sum of the last N windows for every window (N = rolling_windows in config).

    Time-based, so silent windows (no rows) count as zero without inserting rows:
    existing columns and window count stay exactly the same.
    """
    n = DATASETS[ds].get("rolling_windows", 5)
    span = f"{n * DATASETS[ds]['window_s']}s"
    win = win.sort_values("w").reset_index(drop=True)
    r = win.set_index("w")[["n", "err", "warn"]].rolling(span).sum()
    for c in ["n", "err", "warn"]:
        win[f"{c}_roll"] = r[c].to_numpy()
    return win

def component_windows(ds: str) -> pd.DataFrame:
    w = DATASETS[ds]["window"]
    return _con().execute(f"""
        select time_bucket(INTERVAL '{w}', ts) as w, component, count(*) n, sum(is_error::int) err
        from {_ev(ds)} group by 1, 2 order by 1
    """).fetchdf()


def template_windows(ds: str) -> pd.DataFrame:
    w = DATASETS[ds]["window"]
    return _con().execute(f"""
        select time_bucket(INTERVAL '{w}', ts) as w, template_id, count(*) n
        from {_ev(ds)} group by 1, 2 order by 1
    """).fetchdf()


def mine_metric_slots(ds: str, templates: list[dict], top: int = 80, per_template: int = 300) -> list[dict]:
    """Find numeric slots in templates that behave like measurements."""
    cand = [t for t in templates[:top] if "<*>" in t["template"]]
    learned = bool(DATASETS[ds].get("user"))
    if not cand:
        return []
    ids = ",".join(str(t["id"]) for t in cand)
    sample = _con().execute(f"""
        select template_id, content from {_ev(ds)}
        where template_id in ({ids})
        qualify row_number() over (partition by template_id) <= {per_template}
    """).fetchdf()
    by_t = sample.groupby("template_id")["content"].apply(list).to_dict()
    slots = []
    for t in cand:
        toks = t["template"].split()
        rows = [c.split() for c in by_t.get(t["id"], [])]
        rows = [r for r in rows if len(r) == len(toks)]
        if len(rows) < 20:
            continue
        for pos, tok in enumerate(toks):
            if tok != "<*>":
                continue
            vals = [r[pos].strip(_STRIP) for r in rows]
            nums = [v for v in vals if _NUM.match(v)]
            if len(nums) < 0.95 * len(vals):
                continue
            fl = np.array([float(v) for v in nums])
            decimals = sum("." in v for v in nums) / len(nums)
            prev = toks[pos - 1] if pos > 0 else ""
            nxt = toks[pos + 1] if pos + 1 < len(toks) else ""
            keyed = prev.endswith((":", "="))
            distinct = len(set(nums))
            # unit words count only for added logs, so the built-in datasets' scored results stay fixed
            unit = learned and nxt.lower().rstrip(".,;") in _UNITS
            if distinct < 5 or not (decimals > 0.5 or keyed or unit):
                continue
            # identifiers: integers that are nearly all distinct and huge
            if decimals == 0 and distinct > 0.9 * len(nums) and np.median(np.abs(fl)) > 1e5:
                continue
            p_ok = prev and prev != "<*>"
            n_ok = nxt and nxt != "<*>"
            if keyed:
                name = prev.rstrip(":=")
            elif p_ok and n_ok:
                name = f"{prev} N {nxt}"
            else:
                name = prev if p_ok else nxt
            slots.append({
                "template_id": t["id"],
                "position": pos,
                "name": name or f"slot {pos}",
                "unit_hint": nxt if unit else None,
                "rows": t["count"],
                "sample_median": float(np.median(fl)),
                "sample_p95": float(np.percentile(fl, 95)),
                "template": t["template"],
            })
    slots.sort(key=lambda s: -s["rows"])
    for i, s in enumerate(slots):
        s["id"] = f"M{i + 1}"
    return slots


def metric_series(ds: str, slot: dict) -> pd.DataFrame:
    w = DATASETS[ds]["window"]
    pos = slot["position"] + 1  # DuckDB lists are 1-based
    return _con().execute(f"""
        select time_bucket(INTERVAL '{w}', ts) as w,
               avg(v) as mean, quantile_cont(v, 0.95) as p95, count(*) as n
        from (
          select ts, try_cast(regexp_replace(
                   string_split(regexp_replace(trim(content), '\\s+', ' ', 'g'), ' ')[{pos}],
                   '[^0-9.\\-]', '', 'g') as double) as v
          from {_ev(ds)} where template_id = {int(slot['template_id'])}
        ) where v is not null group by 1 order by 1
    """).fetchdf()


def build(ds: str, metrics_to_series: int = 4) -> dict:
    """Compute and persist every baseline artifact. Returns the profile."""
    out = processed_dir(ds)
    templates = json.loads((out / "templates.json").read_text(encoding="utf-8"))

    win = add_rolling(windows(ds), ds)
    slots = mine_metric_slots(ds, templates)
    for s in slots[:metrics_to_series]:
        ser = metric_series(ds, s).rename(columns={"mean": f"{s['id']}_mean", "p95": f"{s['id']}_p95",
                                                   "n": f"{s['id']}_n"})
        win = win.merge(ser, on="w", how="left")
        s["series"] = True
    win.to_parquet(out / "windows.parquet", index=False)
    component_windows(ds).to_parquet(out / "component_windows.parquet", index=False)
    template_windows(ds).to_parquet(out / "template_windows.parquet", index=False)
    (out / "metrics.json").write_text(json.dumps(slots, indent=1), encoding="utf-8")

    con = _con()
    ev = _ev(ds)
    levels = con.execute(f"select level, count(*) n from {ev} group by 1 order by 2 desc").fetchall()
    comps = con.execute(f"""
        select component, count(*) n, sum(is_error::int) err, sum(is_warn::int) warn,
               count(distinct template_id) tpl, sum(label::int) lab
        from {ev} group by 1 order by 2 desc limit 40
    """).fetchdf()
    span = con.execute(f"select min(ts), max(ts), count(*), count(distinct host), "
                       f"count(distinct session_id), sum(label::int) from {ev}").fetchone()
    lab_units = con.execute(
        f"select count(distinct session_id) from {ev} where label = 1 and session_id is not null"
    ).fetchone()[0]
    ing = json.loads((out / "ingest.json").read_text(encoding="utf-8"))

    profile = {
        "dataset": ds,
        **{k: DATASETS[ds][k] for k in ("title", "kind", "window", "window_s", "label_kind", "description")},
        "lines": int(span[2]),
        "start": span[0].isoformat(),
        "end": span[1].isoformat(),
        "hours": round((span[1] - span[0]).total_seconds() / 3600, 1),
        "hosts": int(span[3]),
        "sessions": int(span[4]),
        "labelled_lines": int(span[5] or 0),
        "labelled_sessions": int(lab_units or 0),
        "templates": len(templates),
        "windows": int(len(win)),
        "windows_with_labels": int((win["lab_lines"] > 0).sum()),
        "levels": [{"level": l, "n": int(n)} for l, n in levels],
        "components": [
            {"component": r.component, "n": int(r.n), "err": int(r.err), "warn": int(r.warn),
             "templates": int(r.tpl), "labelled": int(r.lab)}
            for r in comps.itertuples(index=False)
        ],
        "error_rate": round(float(win["err"].sum()) / max(1, int(win["n"].sum())), 5),
        "metric_slots": len(slots),
        "ingest_seconds": ing.get("seconds"),
    }
    (out / "profile.json").write_text(json.dumps(profile, indent=1), encoding="utf-8")
    return profile


def top_template_counter(ds: str) -> Counter:
    t = json.loads((processed_dir(ds) / "templates.json").read_text(encoding="utf-8"))
    return Counter({x["id"]: x["count"] for x in t})
