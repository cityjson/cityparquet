# morphology

3D shape indices of buildings, computed from a CityParquet package that DuckDB
reads in place. The tool follows Labetski et al. (2023), "3D building metrics
for urban morphology" (doi:10.1080/13658816.2022.2103818), and computes the
two of their size-independent indices that need only the volume _V_ and the
surface area _A_ of a building:

| Index            | Definition                | Equals 1 for                              |
| ---------------- | ------------------------- | ----------------------------------------- |
| hemisphericality | 3 √(2π) · V / A^(3/2)     | a dome, measured without its base         |
| cubeness         | 6 · V^(2/3) / A           | a cube                                    |

Both definitions are those of
[`tudelft3d/3d-building-metrics`](https://github.com/tudelft3d/3d-building-metrics)
(`shape_index.py`). Following that study, buildings with a volume below 40 m³
are left out.

## Two paths to V and A

- **Attributes.** 3DBAG records the volume of the LoD 2.2 solid
  (`b3_volume_lod22`) and the area of its roof, walls and ground surfaces
  (`b3_opp_*`) on every building. The national query reads these columns only,
  with the construction year, the validity report (`b3_val3dity_lod22`) and
  the south-west corner of the bounding box.
- **Geometry.** The window query also reads the LoD 2.2 solids, and
  `ST_3DVolume` and `ST_3DSurfaceArea` of the `three_d` extension measure
  them. A building has no value from geometry unless every one of its parts
  could be measured. The summary reports how far the two paths differ.

## Run

```sh
uv run morphology fetch OUT_DIR             # the two queries, three runs each
uv run morphology solids OUT_DIR            # solids of 25 km by 18 km around Amsterdam
uv run morphology solids OUT_DIR --country  # solids of the whole table
uv run morphology indices OUT_DIR           # indices, and summary.json
uv run --extra plot python scripts/figure.py OUT_DIR paper_figure
```

`fetch` writes `national.parquet` and `window.parquet`. `--only
national|window` runs one query, `--url` names another package and `--window
XMIN YMIN XMAX YMAX` another rectangle, in the CRS of the package. The default
window is 1 km in the centre of Amsterdam.

`solids` measures the volume and the surface area of every building from its
LoD 2.2 solids while the table is read, and writes one row per building to
`solids_extent.parquet` or `solids_country.parquet`. `--extent XMIN YMIN XMAX
YMAX` names another rectangle. The solids themselves are not kept.

Every query runs on a new connection, `--repeat N` times (3 for `fetch`, 1 for
`solids`). Each run leaves a `.profile.txt` with the wall time and the DuckDB
profile, and `runs.json` records, per query, the run conditions (DuckDB
version, threads, machine), the time, the bytes received and the GET requests
of every run, and their medians.

`indices` writes `national_indices.parquet` (one row per building),
`window_indices.parquet` (one row per building of the window, with both
paths), `solids_*_indices.parquet` if `solids` was run, and `summary.json`
(quartiles for the country, for the four cities of the study and for each of
them, and the comparison of the two paths for the window and for the solids).

## Verification

`scripts/compare_labetski.py LOD22_CSV NATIONAL_PARQUET` compares the indices
with those the study published per building (`lod2.2.csv` of
doi:10.7910/DVN/6QCRRF, 1.98 GB, to be downloaded separately). For the
560,557 buildings compared, the median absolute difference is 0.004 for
hemisphericality and 0.005 for cubeness.

## Limits

- The four cities are selected by the municipality code at the start of the
  pand identifier. The study area of Labetski et al. is larger: it follows
  tiles and includes parts of neighbouring municipalities. Use
  `scripts/compare_labetski.py` for a like-for-like comparison per building.
- The study filtered its input on five rules; this tool applies the volume
  rule and reports the validity rule as a separate variant (`*_valid` in the
  summary).
- The study aggregated per neighbourhood; the figure script aggregates per
  cell of 1 km, which needs no boundary data.

## Test

```sh
uv run pytest
```
