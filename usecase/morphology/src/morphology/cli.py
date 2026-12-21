"""morphology: 3D shape indices of buildings from a CityParquet package.

  morphology fetch OUT_DIR     read the hosted package in place
  morphology solids OUT_DIR    measure the LoD 2.2 solids where they are read
  morphology indices OUT_DIR   compute the indices from what was fetched
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

from morphology import measure, queries, runs


def _profiled(name: str, sql: str, out_dir: Path, repeat: int,
              geometry: bool = False) -> None:
    """Run a query `repeat` times, each on a new connection, and keep the
    DuckDB profile of every run and their summary in `runs.json`."""
    measured = []
    for number in range(1, repeat + 1):
        con = measure.connect() if geometry else duckdb.connect()
        conditions = runs.conditions(con)
        start = time.perf_counter()
        profile = "\n".join(
            row[1] for row in con.sql("EXPLAIN ANALYZE " + sql).fetchall())
        elapsed = time.perf_counter() - start
        con.close()
        suffix = "" if number == 1 else f".run{number}"
        (out_dir / f"{name}{suffix}.profile.txt").write_text(
            f"wall_seconds: {elapsed:.2f}\n{profile}")
        measured.append({"wall_seconds": round(elapsed, 2),
                         **runs.http_stats(profile)})
        print(f"{name}, run {number} of {repeat}: {elapsed:.1f} s", flush=True)
    path = out_dir / "runs.json"
    record = json.loads(path.read_text()) if path.exists() else {}
    record[name] = {"conditions": conditions, **runs.summarise(measured)}
    path.write_text(json.dumps(record, indent=2))
    print(f"{name}: median {record[name]['median_wall_seconds']} s of {repeat}; "
          f"summary in {path}", flush=True)


def fetch(args: argparse.Namespace) -> None:
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.only in (None, "national"):
        _profiled("national", queries.national_sql(
            args.url, str(out_dir / "national.parquet")), out_dir, args.repeat)
    if args.only in (None, "window"):
        _profiled("window", queries.window_sql(
            args.url, str(out_dir / "window.parquet"), tuple(args.window)),
            out_dir, args.repeat)


def solids(args: argparse.Namespace) -> None:
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.country:
        name, bounds = "solids_country", None
    else:
        name, bounds = "solids_extent", tuple(args.extent)
    _profiled(name, queries.solids_sql(
        args.url, str(out_dir / f"{name}.parquet"), measure.MEASURED_SQL, bounds),
        out_dir, args.repeat, geometry=True)


def indices(args: argparse.Namespace) -> None:
    out_dir: Path = args.out_dir
    con = measure.connect()
    national_idx = out_dir / "national_indices.parquet"
    measure.national_indices(con, str(out_dir / "national.parquet"), str(national_idx))
    window = out_dir / "window.parquet"
    window_idx = out_dir / "window_indices.parquet" if window.exists() else None
    if window_idx is not None:
        measure.window_indices(con, str(window), str(window_idx))
    solids_idx = None
    for name in ("solids_country", "solids_extent"):
        if (out_dir / f"{name}.parquet").exists():
            solids_idx = out_dir / f"{name}_indices.parquet"
            measure.solids_indices(con, str(out_dir / "national.parquet"),
                                   str(out_dir / f"{name}.parquet"), str(solids_idx))
            break
    summary = measure.summarise(con, str(national_idx),
                                str(window_idx) if window_idx else None,
                                str(solids_idx) if solids_idx else None)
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
    p.add_argument("--repeat", type=int, default=3, metavar="N",
                   help="runs of each query (default 3)")
    p.set_defaults(func=fetch)
    p = sub.add_parser("solids", help="measure the LoD 2.2 solids where they are read")
    p.add_argument("out_dir", type=Path)
    p.add_argument("--url", default=queries.URL)
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--extent", type=float, nargs=4, default=queries.AMSTERDAM_AREA,
                       metavar=("XMIN", "YMIN", "XMAX", "YMAX"),
                       help="a rectangle (default: 25 km by 18 km around Amsterdam)")
    scope.add_argument("--country", action="store_true", help="the whole table")
    p.add_argument("--repeat", type=int, default=1, metavar="N",
                   help="runs of the query (default 1)")
    p.set_defaults(func=solids)
    p = sub.add_parser("indices", help="compute the indices from what was fetched")
    p.add_argument("out_dir", type=Path)
    p.set_defaults(func=indices)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
