"""The two queries that read the hosted package in place.

Both are plain DuckDB SQL over the URL of a CityParquet `building.parquet`.
The national query reads attributes only; the window query also reads the
LoD 0 footprint and the LoD 2.2 solid of every building in a rectangle.
"""
from __future__ import annotations

URL = "https://cityparquet.open3d.city/data/3dbag/building.parquet"

# A rectangle of 1 km in the centre of Amsterdam, in the CRS of the package
# (EPSG:7415, metres): xmin, ymin, xmax, ymax.
AMSTERDAM = (121000.0, 486500.0, 122000.0, 487500.0)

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


def national_sql(url: str, out: str) -> str:
    return NATIONAL.format(url=url, out=out)


def window_sql(url: str, out: str, bounds: tuple[float, float, float, float]) -> str:
    xmin, ymin, xmax, ymax = bounds
    return WINDOW.format(url=url, out=out, xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax)
