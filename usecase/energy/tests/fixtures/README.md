`tile_slice.parquet` is a deterministic 150-building slice (plus their
BuildingPart children) of 3DBAG tile 10-756-44 as CityParquet, regenerated with
`make_fixture.py SOURCE_PARQUET` (the source tile's `building.parquet` path is
required — there is no default). Committed so the test suite runs without the
18 GB tile set. 3DBAG data: CC-BY 4.0, © 3DBAG / TU Delft.

`open_solid.parquet` holds four buildings (plus their BuildingPart children)
of the national 3DBAG package in Delft. The LoD 2.2 solid of
`NL.IMBAG.Pand.0503100000034790` is not closed, that of
`NL.IMBAG.Pand.0503100000019968` is closed but not manifold and has
degenerate faces, and the other two are valid. It pins what the tool reports
for solids that `ST_3DVolume` and `ST_3DSurfaceArea` refuse.
