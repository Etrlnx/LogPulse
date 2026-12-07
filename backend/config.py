"""Paths and the dataset registry."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
CACHE = DATA / "cache"

for _p in (PROCESSED, CACHE):
    _p.mkdir(parents=True, exist_ok=True)

# window: the time bucket every per-window metric is computed over. Chosen so
# each dataset yields a few hundred to a few thousand windows.
DATASETS: dict[str, dict] = {
    "openstack": {
        "title": "OpenStack",
        "kind": "Cloud infrastructure (Nova: api, compute, scheduler)",
        "window": "1 minute",
        "window_s": 60,
        "label_kind": "Injected failures on 4 VM instances (session labels)",
        "session_name": "instance",
        # words that mark a message as being *about* the session entity
        "session_markers": ["instance"],
        "description": (
            "OpenStack Nova service logs from a test cloud. Services: nova-api "
            "(REST requests with latency), nova-compute (VM lifecycle on hypervisors) "
            "and nova-scheduler. Failures were injected into a few VM instances."
        ),
    },
    "bgl": {
        "title": "BGL",
        "kind": "Supercomputer (Blue Gene/L, LLNL)",
        "window": "1 hour",
        "window_s": 3600,
        "label_kind": "Alert category per line (first column)",
        "session_name": None,
        "description": (
            "RAS logs from the Blue Gene/L supercomputer (131,072 processors) over "
            "215 days. Each line comes from a node location such as R02-M1-N0-C:J12-U11 "
            "(rack-midplane-nodecard-card) and a subsystem such as KERNEL, APP or MMCS."
        ),
    },
    "hdfs": {
        "title": "HDFS",
        "kind": "Distributed file system (Hadoop, 200+ nodes)",
        "window": "5 minutes",
        "window_s": 300,
        "label_kind": "Normal / anomaly per block (session labels)",
        "session_name": "block",
        "session_markers": ["blk_", "block"],
        "description": (
            "Hadoop Distributed File System logs from a 200+ node cluster over 38.7 hours. "
            "Each line concerns a data block (blk_...) moving between NameNode and DataNodes."
        ),
    },
}

ERROR_LEVELS = ("ERROR", "SEVERE", "FATAL", "FAILURE", "CRITICAL")
WARN_LEVELS = ("WARN", "WARNING")


def processed_dir(ds: str) -> Path:
    p = PROCESSED / ds
    p.mkdir(parents=True, exist_ok=True)
    return p


def events_glob(ds: str) -> str:
    return (PROCESSED / ds / "events" / "*.parquet").as_posix()
