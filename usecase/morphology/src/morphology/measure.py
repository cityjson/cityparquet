"""Compute the shape indices from the fetched tables, locally.

The national table gives volume and area as 3DBAG attributes. The window table
also gives the solids, so volume and area are measured from the geometry with
the `three_d` extension and set beside the attribute values.
"""
from __future__ import annotations

import duckdb

from morphology.indices import (CUBENESS_SQL, HEMISPHERICALITY_SQL,
                                MAX_HEMISPHERICALITY, MIN_VOLUME_M3)

# The total surface area of a building: roof, walls (exterior and party) and
# ground, as the boundary of its solid.
AREA_SQL = ("roof_flat_m2 + roof_sloped_m2 + exterior_wall_m2 "
            "+ party_wall_m2 + ground_m2")

# The municipality code that starts a pand identifier, for the four cities of
# Labetski et al. A pand keeps the code of the municipality that registered
# it, so buildings of a municipality merged in later carry another code.
CITIES = {"0363": "Amsterdam", "0599": "Rotterdam",
          "0518": "The Hague", "0344": "Utrecht"}
CITY_SQL = ("CASE regexp_extract(building_id, '([0-9]{4})[0-9]{12}$', 1) "
            + " ".join(f"WHEN '{code}' THEN '{name}'" for code, name in CITIES.items())
            + " END")

# One row per building from a relation `parts(building_id, solid)`: the sum of
# the volume and of the area of its parts, or NULL if a part has none.
MEASURED_SQL = """SELECT building_id,
                   CASE WHEN count(TRY(ST_3DVolume(solid))) = count(*)
                        THEN sum(TRY(ST_3DVolume(solid))) END AS volume_m3,
                   CASE WHEN count(TRY(ST_3DSurfaceArea(solid))) = count(*)
                        THEN sum(TRY(ST_3DSurfaceArea(solid))) END AS area_m2
            FROM parts GROUP BY building_id"""


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("INSTALL three_d FROM community")
    con.execute("LOAD three_d")
    return con


def national_indices(con: duckdb.DuckDBPyConnection, national: str, out: str) -> None:
    """One row per building with a volume and an area, and its two indices.

    `consistent` is false where the recorded volume and areas cannot belong
    to one solid, because the pair is more compact than a sphere.
    """
    con.execute(f"""
        COPY (
          WITH a AS (
            SELECT building_id, construction_year, x, y, volume_m3,
                   {AREA_SQL} AS area_m2,
                   val3dity = '[]' AS valid,
                   {CITY_SQL} AS city
            FROM '{national}'
          )
          SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
                 {CUBENESS_SQL} AS cubeness,
                 {HEMISPHERICALITY_SQL} <= {MAX_HEMISPHERICALITY} AS consistent
          FROM a
          WHERE volume_m3 >= {MIN_VOLUME_M3} AND area_m2 > 0
        ) TO '{out}' (FORMAT parquet)
    """)


def window_indices(con: duckdb.DuckDBPyConnection, window: str, out: str) -> None:
    """One row per building of the window, measured from its LoD 2.2 solids.

    A building has no volume or area from geometry unless every one of its
    parts could be measured: `ST_3DVolume` raises on a solid that is not
    closed or not manifold, and `ST_3DSurfaceArea` on degenerate faces.
    """
    con.execute(f"""
        COPY (
          WITH parts AS (
            SELECT coalesce(parent_id, id) AS building_id,
                   ST_3DTryFromWKB(solid_wkb) AS solid
            FROM '{window}' WHERE solid_wkb IS NOT NULL
          ), measured AS (
            {MEASURED_SQL}
          ), solid AS (
            SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
                   {CUBENESS_SQL} AS cubeness
            FROM measured
          ), attribute AS (
            SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
                   {CUBENESS_SQL} AS cubeness
            FROM (SELECT id AS building_id, construction_year, footprint_wkb,
                         val3dity = '[]' AS valid, volume_m3,
                         {AREA_SQL} AS area_m2
                  FROM '{window}' WHERE object_type = 'Building')
          )
          SELECT a.building_id, a.construction_year, a.footprint_wkb, a.valid,
                 a.volume_m3 AS attr_volume_m3, a.area_m2 AS attr_area_m2,
                 a.hemisphericality AS attr_hemisphericality,
                 a.cubeness AS attr_cubeness,
                 s.volume_m3, s.area_m2, s.hemisphericality, s.cubeness
          FROM attribute a LEFT JOIN solid s USING (building_id)
        ) TO '{out}' (FORMAT parquet)
    """)


def solids_indices(con: duckdb.DuckDBPyConnection, national: str, solids: str,
                   out: str) -> None:
    """The buildings of the solids table with both paths to their indices.

    `national` gives the attributes of every building and `solids` the volume
    and the area that the solids query measured from the geometry.
    """
    con.execute(f"""
        COPY (
          WITH solid AS (
            SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
                   {CUBENESS_SQL} AS cubeness
            FROM '{solids}'
          ), attribute AS (
            SELECT *, {HEMISPHERICALITY_SQL} AS hemisphericality,
                   {CUBENESS_SQL} AS cubeness
            FROM (SELECT building_id, construction_year, x, y,
                         val3dity = '[]' AS valid, volume_m3,
                         {AREA_SQL} AS area_m2
                  FROM '{national}')
          )
          SELECT s.building_id, a.construction_year, a.x, a.y, a.valid,
                 a.volume_m3 AS attr_volume_m3, a.area_m2 AS attr_area_m2,
                 a.hemisphericality AS attr_hemisphericality,
                 a.cubeness AS attr_cubeness,
                 s.volume_m3, s.area_m2, s.hemisphericality, s.cubeness
          FROM solid s LEFT JOIN attribute a USING (building_id)
        ) TO '{out}' (FORMAT parquet)
    """)


def _two_paths(con: duckdb.DuckDBPyConnection, table: str) -> dict:
    """How far the geometry and the attributes differ over one table."""
    n, n_vol, n_area, dv, da, dh, dc = con.sql(f"""
        SELECT count(*), count(volume_m3), count(area_m2),
               median(abs(volume_m3 - attr_volume_m3) / attr_volume_m3),
               median(abs(area_m2 - attr_area_m2) / attr_area_m2),
               median(abs(hemisphericality - attr_hemisphericality)),
               median(abs(cubeness - attr_cubeness))
        FROM '{table}'
    """).fetchall()[0]
    return {"n_buildings": n, "n_with_volume": n_vol, "n_with_area": n_area,
            "median_rel_diff_volume": dv, "median_rel_diff_area": da,
            "median_abs_diff_hemisphericality": dh,
            "median_abs_diff_cubeness": dc}


def _quartiles(con, table: str, where: str = "TRUE") -> dict:
    row = con.sql(f"""
        SELECT count(*), quantile_cont(hemisphericality, [0.25, 0.5, 0.75]),
               avg(hemisphericality),
               quantile_cont(cubeness, [0.25, 0.5, 0.75]), avg(cubeness),
               quantile_cont(volume_m3, [0.25, 0.5, 0.75]),
               quantile_cont(area_m2, [0.25, 0.5, 0.75])
        FROM {table} WHERE {where}
    """).fetchall()[0]
    keys = ("n", "hemisphericality_q", "hemisphericality_mean", "cubeness_q",
            "cubeness_mean", "volume_m3_q", "area_m2_q")
    return dict(zip(keys, row))


def summarise(con: duckdb.DuckDBPyConnection, national_idx: str,
              window_idx: str | None, solids_idx: str | None = None) -> dict:
    table = f"(SELECT * FROM '{national_idx}' WHERE consistent)"
    n_all, n_inconsistent = con.sql(
        f"SELECT count(*), count(*) FILTER (NOT consistent) FROM '{national_idx}'"
    ).fetchall()[0]
    summary = {
        "n_buildings_with_volume_and_area": n_all,
        "n_inconsistent_left_out": n_inconsistent,
        "national": _quartiles(con, table),
        "national_valid": _quartiles(con, table, "valid"),
        "four_cities": _quartiles(con, table, "city IS NOT NULL"),
        "four_cities_valid": _quartiles(con, table, "city IS NOT NULL AND valid"),
        "by_city": {city: _quartiles(con, table, f"city = '{city}'")
                    for city in CITIES.values()},
    }
    if window_idx is not None:
        summary["window"] = _two_paths(con, window_idx)
    if solids_idx is not None:
        summary["solids"] = _two_paths(con, solids_idx)
        measured = (f"(SELECT * FROM '{solids_idx}' WHERE volume_m3 >= {MIN_VOLUME_M3} "
                    f"AND area_m2 > 0 AND hemisphericality <= {MAX_HEMISPHERICALITY})")
        summary["solids"]["from_geometry"] = _quartiles(con, measured)
    return summary
