"""The queries that read the hosted package in place.

All are plain DuckDB SQL over the URL of a CityParquet `building.parquet`.
The national query reads attributes only; the window query also reads the
LoD 0 footprint and the LoD 2.2 solid of every building in a rectangle; the
solids query measures the LoD 2.2 solids where they are read, for a rectangle
or for the whole table, and keeps the volume and the area of each building.
"""
from __future__ import annotations

URL = "https://cityparquet.open3d.city/data/3dbag/building.parquet"

# A rectangle of 1 km in the centre of Amsterdam, in the CRS of the package
# (EPSG:7415, metres): xmin, ymin, xmax, ymax.
AMSTERDAM = (121000.0, 486500.0, 122000.0, 487500.0)

# A rectangle of 25 km by 18 km around Amsterdam, which holds the city and
# parts of its neighbours. It is the first step in scale for the solids query.
AMSTERDAM_AREA = (110000.0, 476000.0, 135000.0, 494000.0)

# Every building of the country: the volume and the five surface areas that
# 3DBAG records as attributes, the validity report of the LoD 2.2 solid, the
# construction year and the south-west corner of the bounding box, which is
# enough to place a building in a grid cell and costs two of its six columns.
NATIONAL = """
COPY (
  SELECT id AS building_id,
         oorspronkelijkbouwjaar AS construction_year,
         b3_volume_lod22 AS volume_m3,
         b3_opp_dak_plat AS roof_flat_m2,
         b3_opp_dak_schuin AS roof_sloped_m2,
         b3_opp_buitenmuur AS exterior_wall_m2,
         b3_opp_scheidingsmuur AS party_wall_m2,
         b3_opp_grond AS ground_m2,
         b3_val3dity_lod22 AS val3dity,
         bbox.xmin AS x,
         bbox.ymin AS y
  FROM read_parquet('{url}')
  WHERE object_type = 'Building'
) TO '{out}' (FORMAT parquet)
"""

# The buildings whose bounding box meets the window, and their parts. In
# 3DBAG the Building carries the attributes and the footprint, and its
# BuildingParts carry the solids. Parts are searched in a window 500 m wider,
# so a building keeps all of its parts.
WINDOW = """
COPY (
  WITH b AS (
    SELECT id FROM read_parquet('{url}')
    WHERE object_type = 'Building'
      AND bbox.xmin < {xmax} AND bbox.xmax > {xmin}
      AND bbox.ymin < {ymax} AND bbox.ymax > {ymin}
  )
  SELECT p.id, p.parents[1] AS parent_id, p.object_type,
         p.oorspronkelijkbouwjaar AS construction_year,
         p.b3_volume_lod22 AS volume_m3,
         p.b3_opp_dak_plat AS roof_flat_m2,
         p.b3_opp_dak_schuin AS roof_sloped_m2,
         p.b3_opp_buitenmuur AS exterior_wall_m2,
         p.b3_opp_scheidingsmuur AS party_wall_m2,
         p.b3_opp_grond AS ground_m2,
         p.b3_val3dity_lod22 AS val3dity,
         ST_AsWKB(p.geometry_lod0_0) AS footprint_wkb,
         p.geometry_lod2_2 AS solid_wkb
  FROM read_parquet('{url}') p
  WHERE p.bbox.xmin < {xmax} + 500 AND p.bbox.xmax > {xmin} - 500
    AND p.bbox.ymin < {ymax} + 500 AND p.bbox.ymax > {ymin} - 500
    AND (p.id IN (SELECT id FROM b) OR p.parents[1] IN (SELECT id FROM b))
) TO '{out}' (FORMAT parquet)
"""

# The volume and the surface area of every building, measured from its LoD 2.2
# solids with the `three_d` extension while the table is read. A building has
# a value only if every one of its parts could be measured (see
# `measure.MEASURED_SQL`). `{where}` selects the parts: none for the whole
# table, or those of the buildings whose bounding box meets a rectangle.
SOLIDS = """
COPY (
  WITH {buildings}parts AS (
    SELECT coalesce(p.parents[1], p.id) AS building_id,
           ST_3DTryFromWKB(p.geometry_lod2_2) AS solid
    FROM read_parquet('{url}') p
    WHERE p.geometry_lod2_2 IS NOT NULL{where}
  )
  {measured}
) TO '{out}' (FORMAT parquet)
"""

SOLIDS_BUILDINGS = """b AS (
    SELECT id FROM read_parquet('{url}')
    WHERE object_type = 'Building'
      AND bbox.xmin < {xmax} AND bbox.xmax > {xmin}
      AND bbox.ymin < {ymax} AND bbox.ymax > {ymin}
  ), """

SOLIDS_WHERE = """
      AND p.bbox.xmin < {xmax} + 500 AND p.bbox.xmax > {xmin} - 500
      AND p.bbox.ymin < {ymax} + 500 AND p.bbox.ymax > {ymin} - 500
      AND (p.id IN (SELECT id FROM b) OR p.parents[1] IN (SELECT id FROM b))"""


def national_sql(url: str, out: str) -> str:
    return NATIONAL.format(url=url, out=out)


def window_sql(url: str, out: str, bounds: tuple[float, float, float, float]) -> str:
    xmin, ymin, xmax, ymax = bounds
    return WINDOW.format(url=url, out=out, xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax)


def solids_sql(url: str, out: str, measured: str,
               bounds: tuple[float, float, float, float] | None) -> str:
    """The solids query for a rectangle, or for the whole table if none."""
    if bounds is None:
        return SOLIDS.format(url=url, out=out, measured=measured,
                             buildings="", where="")
    xmin, ymin, xmax, ymax = bounds
    box = dict(url=url, xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax)
    return SOLIDS.format(url=url, out=out, measured=measured,
                         buildings=SOLIDS_BUILDINGS.format(**box),
                         where=SOLIDS_WHERE.format(**box))
