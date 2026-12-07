"""
Scout: turn raw log files into one canonical, queryable table.

Each built-in dataset has an adapter that splits a raw line into canonical
fields. A dataset added through the upload screen has no adapter: its format
was learned and checked by backend/learn.py, and that spec parses its lines.
Every line's content is then reduced to a template with Drain3. Speed trick:
tokens containing a digit are masked first and Drain3 only sees each distinct
masked string once, so millions of lines cost thousands of Drain3 calls.

Output: data/processed/<ds>/events/part-*.parquet with columns
  line_id, ts, component, module, host, level, session_id, template_id,
  content, label, label_detail, is_error, is_warn
and data/processed/<ds>/templates.json.
"""
from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path
from typing import Callable, Iterator

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

from . import learn
from .config import DATASETS, ERROR_LEVELS, RAW, WARN_LEVELS, events_glob, processed_dir

CHUNK = 500_000
_WS = re.compile(r"\s+")
_DIGIT_TOKEN = re.compile(r"\S*\d\S*")

Row = tuple  # (ts_str, component, module, host, level, session_id, content, label, label_detail)
Progress = Callable[[int, int], None]

# ---------------------------------------------------------------- adapters


def _read_lines(path: Path) -> Iterator[tuple[str, int]]:
    with open(path, "rb") as f:
        for raw in f:
            yield raw.decode("utf-8", errors="replace").rstrip("\r\n"), len(raw)


_OS_RE = re.compile(r"^(\S+) (\S+ \S+) (\d+) (\w+) (\S+) \[([^\]]*)\] ?(.*)$")
_OS_RE2 = re.compile(r"^(\S+) (\S+ \S+) (\d+) (\w+) (\S+) (.*)$")
_OS_INST = re.compile(
    r"(?:\[instance: |/servers/)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
)
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def openstack_files() -> list[Path]:
    d = RAW / "openstack"
    return [d / n for n in ("openstack_abnormal.log", "openstack_normal1.log", "openstack_normal2.log")]


def openstack_rows(progress: Progress | None = None) -> Iterator[Row]:
    d = RAW / "openstack"
    bad = {m.group(0) for m in _UUID.finditer((d / "anomaly_labels.txt").read_text(encoding="utf-8"))}
    for path in openstack_files():
        for line, _ in _read_lines(path):
            m = _OS_RE.match(line)
            if m:
                rec, ts, _pid, level, module, _addr, content = m.groups()
            else:
                m = _OS_RE2.match(line)
                if not m:
                    continue
                rec, ts, _pid, level, module, content = m.groups()
            service = rec.split(".log")[0]
            im = _OS_INST.search(content)
            sid = im.group(1) if im else None
            lab = 1 if sid in bad else 0
            yield (ts, service, module, None, level.upper(), sid, content, lab, "injected" if lab else None)


def bgl_rows(progress: Progress | None = None) -> Iterator[Row]:
    for line, _ in _read_lines(RAW / "bgl" / "BGL.log"):
        parts = line.split(" ", 9)
        if len(parts) < 9:
            continue
        tag, unix, _date, node, tstr, _node2, _typ, comp, level = parts[:9]
        content = parts[9] if len(parts) > 9 else ""
        # time field is 2005-06-03-15.42.50.363779; fall back to the unix second
        ts = tstr if len(tstr) >= 19 else unix
        lab = 0 if tag == "-" else 1
        yield (ts, comp, node.split("-")[0] if "-" in node else None, node, level.upper(), None,
               content, lab, None if lab == 0 else tag)


_BLK = re.compile(r"blk_-?\d+")
_IP = re.compile(r"/(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})")


def hdfs_rows(progress: Progress | None = None) -> Iterator[Row]:
    d = RAW / "hdfs"
    labels: dict[str, int] = {}
    with open(d / "preprocessed" / "anomaly_label.csv", newline="") as f:
        for row in csv.DictReader(f):
            labels[row["BlockId"]] = 1 if row["Label"] == "Anomaly" else 0
    for line, _ in _read_lines(d / "HDFS.log"):
        parts = line.split(" ", 5)
        if len(parts) < 6:
            continue
        date, tm, _pid, level, comp, content = parts
        comp = comp.rstrip(":")
        bm = _BLK.search(content)
        sid = bm.group(0) if bm else None
        ipm = _IP.search(content)
        lab = labels.get(sid, 0) if sid else 0
        yield (f"{date} {tm}", comp.split("$")[0], comp, ipm.group(1) if ipm else None,
               level.upper(), sid, content, lab, "anomaly" if lab else None)


ADAPTERS = {
    "openstack": (openstack_rows, "%Y-%m-%d %H:%M:%S.%f", openstack_files),
    "bgl": (bgl_rows, "%Y-%m-%d-%H.%M.%S.%f", lambda: [RAW / "bgl" / "BGL.log"]),
    "hdfs": (hdfs_rows, "%y%m%d %H%M%S", lambda: [RAW / "hdfs" / "HDFS.log"]),
}


def adapter(ds: str):
    """(rows_fn, timestamp format, files_fn) for a built-in or a learned dataset."""
    if ds in ADAPTERS:
        return ADAPTERS[ds]
    entry = DATASETS[ds]
    spec = entry["spec"]
    files = lambda: [Path(p) for p in entry["files"]]  # noqa: E731
    return (lambda progress=None: learn.iter_rows(spec, files()), spec["ts_format"], files)


def raw_present(ds: str) -> bool:
    files = adapter(ds)[2]()
    return all(Path(p).exists() for p in files)


def estimate_lines(ds: str) -> int:
    """Cheap line estimate from file size and a sample, for progress bars."""
    total_bytes = 0
    sample_bytes, sample_lines = 0, 0
    for p in adapter(ds)[2]():
        total_bytes += p.stat().st_size
        with open(p, "rb") as f:
            for i, raw in enumerate(f):
                sample_bytes += len(raw)
                sample_lines += 1
                if i > 2000:
                    break
    return int(total_bytes / max(1, sample_bytes / max(1, sample_lines)))


# ---------------------------------------------------------------- parsing


def _miner() -> TemplateMiner:
    cfg = TemplateMinerConfig()
    cfg.drain_sim_th = 0.5
    cfg.drain_depth = 4
    cfg.drain_max_children = 100
    cfg.parametrize_numeric_tokens = True
    cfg.profiling_enabled = False
    cfg.masking_instructions = []
    return TemplateMiner(config=cfg)


def _mask(content: str) -> str:
    return _DIGIT_TOKEN.sub("<*>", _WS.sub(" ", content.strip()))


SCHEMA = pa.schema([
    ("line_id", pa.int64()),
    ("ts", pa.timestamp("us")),
    ("component", pa.string()),
    ("module", pa.string()),
    ("host", pa.string()),
    ("level", pa.string()),
    ("session_id", pa.string()),
    ("template_id", pa.int32()),
    ("content", pa.string()),
    ("label", pa.int8()),
    ("label_detail", pa.string()),
    ("is_error", pa.bool_()),
    ("is_warn", pa.bool_()),
])


def ingest(ds: str, progress: Progress | None = None, max_lines: int | None = None) -> dict:
    rows_fn, ts_fmt, _ = adapter(ds)
    out = processed_dir(ds) / "events"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.parquet"):
        old.unlink()

    started = time.monotonic()
    est = estimate_lines(ds)
    miner = _miner()
    known: dict[str, int] = {}
    buf: list[Row] = []
    line_id = 0
    part = 0
    bad_ts = 0

    def flush() -> None:
        nonlocal part, line_id, bad_ts
        if not buf:
            return
        df = pd.DataFrame(buf, columns=["ts", "component", "module", "host", "level", "session_id",
                                        "content", "label", "label_detail"])
        if ts_fmt in ("epoch_s", "epoch_ms"):
            ts = pd.to_datetime(pd.to_numeric(df["ts"], errors="coerce"), unit="ms" if ts_fmt == "epoch_ms" else "s")
        else:
            ts = pd.to_datetime(df["ts"], format=ts_fmt, errors="coerce")
        if ts.isna().any():
            # BGL rows sometimes carry only the unix second
            fallback = pd.to_datetime(pd.to_numeric(df["ts"], errors="coerce"), unit="s")
            ts = ts.fillna(fallback)
        bad_ts += int(ts.isna().sum())
        df["ts"] = ts
        df = df[df["ts"].notna()]
        masked = [_mask(c) for c in df["content"]]
        for m in set(masked):
            if m not in known:
                known[m] = miner.add_log_message(m)["cluster_id"]
        df["template_id"] = [known[m] for m in masked]
        df["line_id"] = range(line_id + 1, line_id + 1 + len(df))
        line_id += len(df)
        df["label"] = df["label"].astype("int8")
        df["is_error"] = df["level"].isin(ERROR_LEVELS)
        df["is_warn"] = df["level"].isin(WARN_LEVELS)
        table = pa.Table.from_pandas(df[[f.name for f in SCHEMA]], schema=SCHEMA, preserve_index=False)
        pq.write_table(table, out / f"part-{part:04d}.parquet", compression="zstd")
        part += 1
        buf.clear()
        if progress:
            progress(line_id, max(est, line_id))

    n = 0
    for row in rows_fn():
        buf.append(row)
        n += 1
        if len(buf) >= CHUNK:
            flush()
        if max_lines and n >= max_lines:
            break
    flush()

    # final templates: Drain3 clusters keep generalising, so read them at the end
    con = duckdb.connect()
    stats = con.execute(f"""
        select template_id, count(*) n, sum(is_error::int) n_err, sum(is_warn::int) n_warn,
               min(ts) first_ts, max(ts) last_ts, sum(label::int) n_label,
               list(distinct component)[:6] comps, any_value(content) example
        from read_parquet('{events_glob(ds)}') group by template_id order by n desc
    """).fetchdf()
    clusters = {c.cluster_id: c for c in miner.drain.clusters}
    templates = []
    for r in stats.itertuples(index=False):
        c = clusters.get(int(r.template_id))
        templates.append({
            "id": int(r.template_id),
            "template": c.get_template() if c else "",
            "count": int(r.n),
            "n_error": int(r.n_err),
            "n_warn": int(r.n_warn),
            "n_label": int(r.n_label),
            "first_ts": r.first_ts.isoformat(),
            "last_ts": r.last_ts.isoformat(),
            "components": [x for x in r.comps if x],
            "example": r.example[:400],
        })
    (processed_dir(ds) / "templates.json").write_text(json.dumps(templates, indent=1), encoding="utf-8")
    summary = {
        "dataset": ds,
        "lines": line_id,
        "templates": len(templates),
        "distinct_masked": len(known),
        "dropped_bad_ts": bad_ts,
        "seconds": round(time.monotonic() - started, 1),
    }
    (processed_dir(ds) / "ingest.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def is_ingested(ds: str) -> bool:
    return (processed_dir(ds) / "ingest.json").exists()


if __name__ == "__main__":
    import sys

    name = sys.argv[1]
    lim = int(sys.argv[2]) if len(sys.argv) > 2 else None
    t0 = time.time()
    print(ingest(name, progress=lambda a, b: print(f"  {a:,}/{b:,}", flush=True), max_lines=lim))
