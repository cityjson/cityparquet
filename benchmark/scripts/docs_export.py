#!/usr/bin/env python3
"""Copy a rendered benchmark summary into the documentation site.

`just bench-summary` renders figures, tables and a combined HTML page beneath
`benchmark/runs/summary/<profile>/`. The documentation's benchmark page shows
a copy of them, kept in `documents/public/benchmarks/` so that the site builds
without the data root. This script replaces that copy and writes
`provenance.json`: where the files came from, a note on the run, and every
file's sha256. It copies files unmodified and measures nothing.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TARGET = REPO / "documents" / "public" / "benchmarks"
# Files of the summary directory itself, and the name each takes on the site.
TOP_LEVEL = {"bench_data.json": "bench_data.json", "completeness.json": "completeness.json", "index.html": "summary.html"}
# Beneath the summary's figures directory: the raster figures and the tables.
# The vector figures stay in the summary, whose HTML page embeds every figure.
FIGURE_SUFFIXES = {".png", ".csv"}
# Figure sets laid out for print rather than for the page.
SKIPPED_DIRECTORIES = {"paper"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def selection(summary: Path) -> dict[str, Path]:
    """The site-relative name of every file to copy, and its source."""
    chosen: dict[str, Path] = {}
    for name, site_name in TOP_LEVEL.items():
        source = summary / name
        if not source.is_file():
            raise SystemExit(f"{source} is missing: run `just bench-summary` first")
        chosen[site_name] = source
    figures = summary / "figures"
    for source in sorted(figures.rglob("*")):
        relative = source.relative_to(figures)
        if not source.is_file() or source.suffix not in FIGURE_SUFFIXES:
            continue
        if SKIPPED_DIRECTORIES.intersection(relative.parts):
            continue
        # The format family's files sit at the top of the site copy, as the
        # page has always addressed them (`sizes.png`, `formats/<id>/time.png`).
        if relative.parts[0] == "formats" and len(relative.parts) == 2:
            relative = Path(relative.name)
        chosen[relative.as_posix()] = source
    return chosen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=REPO / "benchmark" / "runs" / "summary" / "full", help="the rendered summary directory (default: benchmark/runs/summary/full)")
    parser.add_argument("--note", required=True, help="what the run is: host, profile, families, and every caveat a reader of the page needs")
    args = parser.parse_args()
    summary = args.summary.expanduser().resolve()
    chosen = selection(summary)
    if TARGET.exists():
        shutil.rmtree(TARGET)
    digests: dict[str, str] = {}
    for site_name, source in chosen.items():
        destination = TARGET / site_name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        digests[site_name] = sha256(destination)
    try:
        origin = summary.relative_to(REPO).as_posix()
    except ValueError:
        origin = str(summary)
    provenance = {"source": origin, "exported": datetime.date.today().isoformat(), "note": args.note, "sha256": digests}
    (TARGET / "provenance.json").write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n")
    print(f"copied {len(digests)} files to {TARGET.relative_to(REPO)}")


if __name__ == "__main__":
    main()
