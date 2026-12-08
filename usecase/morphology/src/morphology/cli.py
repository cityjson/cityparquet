"""morphology: 3D shape indices of buildings from a CityParquet package.

  morphology fetch OUT_DIR     read the hosted package in place
  morphology indices OUT_DIR   compute the indices from what was fetched
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

from morphology import measure, queries


def _profiled(name: str, sql: str, out_dir: Path) -> None:
    """Run a query and keep the DuckDB profile: time, bytes and requests."""
    con = duckdb.connect()
    start = time.perf_counter()
    profile = con.sql("EXPLAIN ANALYZE " + sql).fetchall()
    elapsed = time.perf_counter() - start
    path = out_dir / f"{name}.profile.txt"
    path.write_text(f"wall_seconds: {elapsed:.2f}\n"
                    + "\n".join(row[1] for row in profile))
    print(f"{name}: {elapsed:.1f} s; profile in {path}")


def fetch(args: argparse.Namespace) -> None:
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.only in (None, "national"):
        _profiled("national", queries.national_sql(
            args.url, str(out_dir / "national.parquet")), out_dir)
    if args.only in (None, "window"):
        _profiled("window", queries.window_sql(
            args.url, str(out_dir / "window.parquet"), tuple(args.window)), out_dir)


def indices(args: argparse.Namespace) -> None:
    out_dir: Path = args.out_dir
    con = measure.connect()
    national_idx = out_dir / "national_indices.parquet"
    measure.national_indices(con, str(out_dir / "national.parquet"), str(national_idx))
    window = out_dir / "window.parquet"
    window_idx = out_dir / "window_indices.parquet" if window.exists() else None
    if window_idx is not None:
        measure.window_indices(con, str(window), str(window_idx))
    summary = measure.summarise(con, str(national_idx),
                                str(window_idx) if window_idx else None)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("fetch", help="read the hosted package in place")
    p.add_argument("out_dir", type=Path)
    p.add_argument("--url", default=queries.URL)
    p.add_argument("--only", choices=("national", "window"))
    p.add_argument("--window", type=float, nargs=4, default=queries.AMSTERDAM,
                   metavar=("XMIN", "YMIN", "XMAX", "YMAX"))
    p.set_defaults(func=fetch)
    p = sub.add_parser("indices", help="compute the indices from what was fetched")
    p.add_argument("out_dir", type=Path)
    p.set_defaults(func=indices)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
