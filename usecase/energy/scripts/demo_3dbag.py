"""Query the hosted national 3DBAG package in place, for the workflow demonstration.

Usage: uv run --no-dev python scripts/demo_3dbag.py OUT_DIR [--url URL]

Step 1 reads the envelope inputs that 3DBAG records as attributes for every
building in the country. Step 2 aggregates them to cells of 1 km for a
national map. Step 3 extracts a 1 km window in Delft with all columns and
geometry, as input for `energy features`. Each step writes its
result and the DuckDB profile (time, bytes fetched, request counts) to OUT_DIR.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import duckdb

URL = "https://cityparquet.open3d.city/data/3dbag/building.parquet"

NATIONAL = """
COPY (
  SELECT id AS building_id,
         oorspronkelijkbouwjaar AS construction_year,
         b3_volume_lod22 AS volume_m3,
         b3_opp_dak_plat + b3_opp_dak_schuin AS roof_m2,
         b3_opp_buitenmuur AS external_wall_m2,
         b3_opp_scheidingsmuur AS party_wall_m2,
         b3_opp_grond AS ground_m2
  FROM read_parquet('{url}')
  WHERE object_type = 'Building'
) TO '{out}' (FORMAT parquet)
"""

# One row per cell of 1 km: the number of buildings, their volume and their
# median construction year, for a national map.
GRID = """
COPY (
  SELECT floor((bbox.xmin + bbox.xmax) / 2000)::INTEGER AS cell_x,
         floor((bbox.ymin + bbox.ymax) / 2000)::INTEGER AS cell_y,
         count(*) AS n_buildings,
         sum(b3_volume_lod22) AS volume_m3,
         median(oorspronkelijkbouwjaar) AS median_year
  FROM read_parquet('{url}')
  WHERE object_type = 'Building'
  GROUP BY ALL
) TO '{out}' (FORMAT parquet)
"""

# The window is given in the CRS of the package (EPSG:7415), in metres. Parts
# are searched in a window 500 m wider, so a building keeps all of its parts.
WINDOW = """
COPY (
  WITH b AS (
    SELECT id FROM read_parquet('{url}')
    WHERE object_type = 'Building'
      AND bbox.xmin < 85000 AND bbox.xmax > 84000
      AND bbox.ymin < 447000 AND bbox.ymax > 446000
  )
  SELECT p.* FROM read_parquet('{url}') p
  WHERE bbox.xmin < 85500 AND bbox.xmax > 83500
    AND bbox.ymin < 447500 AND bbox.ymax > 445500
    AND (p.id IN (SELECT id FROM b) OR p.parents[1] IN (SELECT id FROM b))
) TO '{out}' (FORMAT parquet)
"""


def run(name: str, sql: str, out_dir: Path) -> None:
    con = duckdb.connect()
    start = time.perf_counter()
    profile = con.sql("EXPLAIN ANALYZE " + sql).fetchall()
    elapsed = time.perf_counter() - start
    (out_dir / f"{name}.profile.txt").write_text(
        f"wall_seconds: {elapsed:.2f}\n" + "\n".join(row[1] for row in profile)
    )
    print(f"{name}: {elapsed:.1f} s; profile in {out_dir / (name + '.profile.txt')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--url", default=URL)
    parser.add_argument("--only", choices=("national", "grid", "window"),
                        help="run one step instead of all three")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "window").mkdir(exist_ok=True)

    outputs = {
        "national": (NATIONAL, args.out_dir / "national_inputs.parquet"),
        "grid": (GRID, args.out_dir / "national_grid.parquet"),
        "window": (WINDOW, args.out_dir / "window" / "building.parquet"),
    }
    for name, (sql, out) in outputs.items():
        if args.only in (None, name):
            run(name, sql.format(url=args.url, out=out), args.out_dir)
            print(f"{name} rows:", duckdb.sql(
                f"SELECT count(*) FROM '{out}'").fetchall()[0][0])


if __name__ == "__main__":
    main()
