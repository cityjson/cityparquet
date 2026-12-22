---
name: cityparquet-query
description: Use when reading, filtering or aggregating CityParquet data with DuckDB — querying building.parquet or another module table over HTTPS or from disk, loading a package into DuckDB, finding which LoDs or attributes a dataset has, or reading CityJSON, CityJSONSeq or FlatCityBuf as tables.
---

# Querying CityParquet

Everything is SQL through `cityparquet_query`, which splits a script and runs
its statements one at a time. It caps rows at 100 by default and prints
geometry as `<BLOB n bytes>`.

## Opening a package: `cityparquet_read` to query, `cityparquet_load` to change

Both turn a package into a schema and **keep each file's Parquet footer**, which
holds the CRS. `read_parquet` gives the same rows but discards the footer, and it
cannot be recovered afterwards. A package loaded with `read_parquet` therefore
states no CRS: inserts and merges skip the CRS check, and a later write stores
the CRS as an explicit `null`.

```sql
PRAGMA cityparquet_read('https://cityparquet.open3d.city/data/delft', 'delft');   -- a URL or a local directory
SELECT table_name, role, city IS NOT NULL AS has_footer FROM delft.__cityparquet;
```

- A package becomes a schema, and its relations are named after the files
  (`delft.building`).
- `cityparquet_read` makes each file a **view** over `read_parquet`. Nothing is
  downloaded until a query runs, and a query fetches only the columns it
  projects and the row groups its filters keep. Select the columns you need and
  filter on `bbox`; `SELECT *` over a large remote table reads all of it.
- The views are read-only. They can be queried, validated
  (`cityparquet_validate`), written out (`cityparquet_write`) and merged from.
  Inserting, deleting or updating needs tables: `PRAGMA
cityparquet_load('<dir or URL>', '<schema>')`, which reads every file in full.
- Over `http(s)://` the files are found through the package's `metadata.json`
  assets. `read_parquet` on one file URL also works for a read-only question,
  without the footer.

## Reading one table remotely

```sql
SELECT object_type, count(*) AS n
FROM read_parquet('https://cityparquet.open3d.city/data/delft/building.parquet')
GROUP BY ALL;
```

- **Never `SELECT *`** on an object table. Name the columns you need: geometry
  cells are kilobytes each, and projecting fewer columns means fewer bytes over
  HTTP.
- **Filter on `bbox`** for spatial windows, e.g.
  `WHERE bbox.xmin < 85000 AND bbox.xmax > 84000 AND bbox.ymin < 447000 AND bbox.ymax > 446000`.
  The coordinates are in the package CRS; check it with `cityparquet_describe`.
- To find which geometry columns exist without downloading data:
  `SELECT name FROM parquet_schema('<url>') WHERE name LIKE 'geometry_lod%'`.
- To read the footer: `SELECT decode(value) FROM parquet_kv_metadata('<url>') WHERE decode(key) = 'city'`.
  Keys and values come back as `BLOB`, so `decode()` both.

## Rows are objects, not buildings

A `Building` and its `BuildingPart`s are separate rows, and they share a
`feature_id`, which is the root object's `id`. Which rows carry which LoD
depends on the dataset, so check it (last bullet) before aggregating. On
3DBAG data the `Building` row has only the LoD0 footprint. Each
`BuildingPart` has LoD0 **as well**, plus the LoD 1.2 to 2.2 solids. So, on
such data:

- Take solids from all rows, and report per building with `GROUP BY feature_id`.
  Filtering to `object_type = 'Building'` finds no solids at all.
- Take LoD0 from **one** of the two kinds of row. Summing it over every row
  counts each footprint twice: on Delft that gives 643 626 m² instead of
  323 154 m².
- Check how a dataset spreads its LoDs with
  `SELECT object_type, count(geometry_lod0_0), count(geometry_lod2_2) FROM … GROUP BY 1`.

## Other sources, same column layout

```sql
SELECT id, b3_h_dak_max
FROM read_cityjsonseq('https://cityjson.open3d.city/cityjsonseq/delft.city.jsonl')
WHERE object_type = 'Building'
ORDER BY b3_h_dak_max DESC LIMIT 3;
```

- `read_cityjson` reads a `.city.json` document, and `read_cityjsonseq` reads a
  `.city.jsonl` stream. Both push equality filters on `id`, `feature_id` and
  `object_type` into the scan. Pass `lod => '2.2'` to keep one LoD.
- `read_flatcitybuf` reads `.fcb`. It uses its R-tree when you pass all four of
  `xmin =>`, `ymin =>`, `xmax =>` and `ymax =>`.
- `cityjsonseq_metadata(url)` and its siblings return the dataset's CRS and
  object count in one row.

## Common mistakes

| Mistake                                                              | Fix                                                                                                                                                                                                    |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `object_id`, `geometry`, `geometry_lod0`                             | The columns are `id` and `geometry_lod0_0`; take the names from `cityparquet_describe`                                                                                                                 |
| `read_parquet` load, then insert, merge or write                     | Load with `cityparquet_load`. After a `read_parquet` load, inserts and merges run **without** a CRS check, so data in another CRS mixes in silently, and `crs =>` on the write only labels the mixture |
| Insert, delete or update after `cityparquet_read`                    | The views are read-only; open the package with `cityparquet_load`                                                                                                                                      |
| `CREATE SCHEMA d; PRAGMA …('d')` sent to the DuckDB CLI in one batch | DuckDB expands every pragma before running any statement, so send them separately. `cityparquet_query` already does this                                                                               |
| Assuming a function exists                                           | `SELECT function_name FROM duckdb_functions() WHERE function_name ILIKE '…'`                                                                                                                           |

Measurements (volume, area, height) are covered in `cityparquet-3d-analysis`.
Without the server, use the same SQL in `duckdb` v2.0.0 or v1.5.6 after
`INSTALL cityjson FROM community; LOAD cityjson;`.
