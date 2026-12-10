"""The cost of a query, read from its DuckDB profile, and the run conditions."""
from __future__ import annotations

import os
import platform
import re
import statistics
from datetime import datetime, timezone

import duckdb

UNITS = {"bytes": 1, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40}


def to_bytes(text: str) -> int:
    """`486.7 MiB`, as the HTTPFS statistics of a profile print it, in bytes."""
    value, unit = text.split()
    return round(float(value) * UNITS[unit])


def http_stats(profile: str) -> dict:
    """The bytes received and the GET requests of one profiled query."""
    received = re.search(r"\bin: ([\d.]+ \w+)", profile)
    gets = re.search(r"#GET: (\d+)", profile)
    return {"http_in_bytes": to_bytes(received.group(1)) if received else None,
            "get_requests": int(gets.group(1)) if gets else None}


def summarise(runs: list[dict]) -> dict:
    """Every run of one query, with the median of its time and of its bytes."""
    walls = [run["wall_seconds"] for run in runs]
    received = [run["http_in_bytes"] for run in runs]
    return {
        "n_runs": len(runs),
        "median_wall_seconds": statistics.median(walls),
        "median_http_in_bytes": (statistics.median(received)
                                 if None not in received else None),
        "wall_seconds": walls,
        "http_in_bytes": received,
        "get_requests": [run["get_requests"] for run in runs],
    }


def conditions(con: duckdb.DuckDBPyConnection) -> dict:
    """What a reader needs to interpret the times: engine, threads, machine."""
    threads, = con.sql("SELECT current_setting('threads')").fetchall()[0]
    return {
        "duckdb_version": duckdb.__version__,
        "duckdb_threads": int(threads),
        "cpu_count": os.cpu_count(),
        "machine": platform.machine(),
        "system": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
