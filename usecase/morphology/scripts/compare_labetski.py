"""Compare the indices with those that Labetski et al. published, per building.

Usage: uv run --no-dev python scripts/compare_labetski.py LOD22_CSV NATIONAL_PARQUET

LOD22_CSV is `lod2.2.csv` of doi:10.7910/DVN/6QCRRF (1.98 GB, not fetched by
this tool). It has one row per BuildingPart; NATIONAL_PARQUET is the output of
`morphology fetch`, with one row per Building. The comparison therefore covers
the buildings of the study that have one part, that pass its validity and
volume rules, and whose identifier is in the national table.
"""
from __future__ import annotations

import sys

import duckdb

from morphology.indices import CUBENESS_SQL, HEMISPHERICALITY_SQL, MIN_VOLUME_M3
from morphology.measure import AREA_SQL

QUANTILES = "[0.05, 0.25, 0.5, 0.75, 0.95]"


def main() -> None:
    csv, national = sys.argv[1:3]
    con = duckdb.connect()
    con.execute(f"""
        CREATE TABLE theirs AS
        SELECT regexp_replace(id, '-[0-9]+$', '') AS building_id,
               count(*) AS n_parts, bool_and(valid) AS valid,
               sum(actual_volume) AS volume, sum(surface_area) AS area,
               any_value(hemisphericality_3d) AS hemisphericality,
               any_value(cubeness_3d) AS cubeness
        FROM read_csv('{csv}', header = true, sample_size = 100000)
        GROUP BY 1""")
    con.execute(f"""
        CREATE TABLE ours AS
        SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
               {CUBENESS_SQL} AS cubeness
        FROM (SELECT building_id, volume_m3, {AREA_SQL} AS area_m2
              FROM '{national}')""")
    n_theirs, n_matched = con.sql("""
        SELECT count(*), count(o.building_id)
        FROM theirs t LEFT JOIN ours o USING (building_id)""").fetchall()[0]
    print(f"buildings of the study: {n_theirs:,}; in the national table: {n_matched:,}")
    row = con.sql(f"""
        SELECT count(*),
               quantile_cont((o.volume_m3 - t.volume) / t.volume, {QUANTILES}),
               quantile_cont((o.area_m2 - t.area) / t.area, {QUANTILES}),
               median(abs(o.hemisphericality - t.hemisphericality)),
               avg((abs(o.hemisphericality - t.hemisphericality) < 0.02)::INT),
               median(abs(o.cubeness - t.cubeness)),
               avg((abs(o.cubeness - t.cubeness) < 0.02)::INT),
               quantile_cont(o.hemisphericality, [0.25, 0.5, 0.75]),
               quantile_cont(t.hemisphericality, [0.25, 0.5, 0.75]),
               quantile_cont(o.cubeness, [0.25, 0.5, 0.75]),
               quantile_cont(t.cubeness, [0.25, 0.5, 0.75])
        FROM theirs t JOIN ours o USING (building_id)
        WHERE t.n_parts = 1 AND t.valid AND t.volume >= {MIN_VOLUME_M3}
          AND o.hemisphericality IS NOT NULL""").fetchall()[0]
    labels = ("buildings compared", "volume, relative difference (5, 25, 50, 75, 95 %)",
              "area, relative difference (5, 25, 50, 75, 95 %)",
              "hemisphericality, median absolute difference",
              "hemisphericality, share within 0.02",
              "cubeness, median absolute difference", "cubeness, share within 0.02",
              "hemisphericality quartiles, ours", "hemisphericality quartiles, study",
              "cubeness quartiles, ours", "cubeness quartiles, study")
    for label, value in zip(labels, row):
        print(f"{label}: {value}")


if __name__ == "__main__":
    main()
