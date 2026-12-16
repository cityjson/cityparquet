# Benchmark figure contract

`benchviz` renders benchmark evidence; it does not run measurements. The canonical
data root is `benchmark/runs/`:

- `formats/results/` holds the format-comparison CSVs and `sizes.csv`.
- `formats/bloom_results/` holds the bloom-filter configuration experiment
  over the slice dataset and the corpus datasets.
- `databases/results/` holds the database summary CSVs and size summaries.
- `summary/` holds prepared JSON, the self-contained `bench-summary.html`, and
  individual paper figures. `--figures` can export those figures elsewhere.

Run `python -m benchviz summary --data-root ROOT`. A smoke run uses its own
result and summary directories; it must never be combined with a full run.

The static output set is `formats/sizes`, `formats/<dataset>/time` and
`formats/<dataset>/rss` for every dataset id in the results, `bloom` and
`databases`, each as SVG and 300 dpi PNG,
plus the format comparison's ratio tables `formats/size_factors.csv`,
`formats/size_extremes.csv` and `formats/query_factors.csv`. `--figures DIR`
moves the whole tree. The HTML index embeds the same SVGs, each followed by the
conditions it was measured under (`meta.conditions`: attribute predicates,
achieved window selectivities, thread configurations), and the three tables; it
has no external dependencies.

`paper/` holds the manuscript's charts (`benchviz/paper.py`): plain bar charts on
a white background with a small legend and no title, footnote or printed factor,
because the manuscript's caption explains them. Each file shows one quantity on
the slice dataset: `read_time`, `network_time`, `network_bytes`, `db_storage`
and `db_query_time`. Two more serve the appendix and show all ten queries:
`read_time_all`, and `network_all` with one panel each for time, bytes and
requests. Memory is measured and stays in the tables and heatmaps,
but has no chart here, and the database chart shows the single-thread run only.
A hatched bar is a whole-file reader's read-all value standing in for a query it
answers by the same full pass.

The format comparison's baseline is CityGML (`meta.baseline`). Every relative
value is a **factor**, CityGML's value divided by the format's — read time,
read peak RSS and on-disk bytes alike — so a larger factor is better and a
sentence such as "CityParquet is 5× faster than CityGML" reads straight off the
figure and the tables. A cell whose row is absent, or whose `notes` report a
skip, an error or a failed cross-format check, carries no value; a format cell
whose CityGML cell is unavailable keeps its own value and its factor is
unavailable (`× n/a` in a figure, an empty cell with a `note` in a table) —
never zero, and never a factor against another format. Nothing names a
dataset: the figures and tables follow the results.

Format size panels use actual on-disk bytes (a GB unit once a bar clears a
gigabyte, a MB unit otherwise), with the factor against CityGML in each bar
label, and run from CityGML to CityParquet so the subject is the last bar. The
per-dataset heatmaps put the formats across the top and the queries down the
side; each cell prints the absolute value over its factor and colours the
logarithmic factor — teal is better than CityGML, the warm accent worse. Each
metric's colour bound is shared across the datasets, so a colour means the same
factor in every figure, and saturates at 1024× either way; the printed factor
carries the precision. Missing, unsupported, failed and unverified measurements
remain labelled cells. A slice's title names the size it was cut to; its exact
CityObject count, which can exceed that because a feature is indivisible, is
stated beneath the figure. The `cityparquet` format is the Hilbert-ordered
package, displayed as **CityParquet**.

Configuration panels use the default CityParquet configuration as baseline.
The `bloom` figure shows the manifest's slice dataset (`[suite] slice_dataset`,
carried as `meta.slice_dataset`) and is a labelled placeholder when the run did
not measure it. The bloom axis measures the slice alone, because a filter rules
out whole row groups and every corpus dataset but Zurich is a single group at
the default row-group size; the earlier `bloom-corpus` figure is retired, and a
copy left in a re-used figures directory is removed. Its queries are
`bloom.measures` in `bench_data.json`: the identifier and feature lookups, then
a hit (`attr-<column>-50pct`) and a miss (`attr-<column>-miss`) for each column
of the slice's `bloom_attributes` in `benchmark/manifest.toml` and for any
other attribute column the CSVs carry. A query no row answers is listed in
`bloom.not_measured` and keeps its column, every cell reading "not measured",
with the figure's note naming it — never dropped. Beside the size bar and the
read time (ms) and peak RSS heatmaps, a text-only panel prints each lookup's
pruning counts as `bloom_pruned + stats_pruned of row_groups_total`; the
records carry those counters, `filter_bytes` and `probe_value` (the value the
probe looked up, from the run's `.params.json`). The page reports a manifest `corpus` or `slice`
dataset without format results as a missing section.
Database panels use 3DCityDB as baseline. The loader reads the run's
`.manifest.json` beside the CSV. When its `sizes.<tag>` blocks carry
`index_bytes`, the storage panel stacks the data without indexes under the
indexes and annotates the total, the size without indexes and the index bytes,
quoting the manifest's `size_definitions` in the notes. Without that split, the
panel shows the total including indexes. The memory panel plots
`peak_working_mem_bytes`, titled "Peak working memory"; a CSV without that
column, or whose manifest's `memory_measurement.metric` names another, is
refused. Every read
cell is keyed by system, scenario and thread configuration: `threads=single`
is the primary column, `threads=parallel` a separately labelled second column,
and no ratio crosses the two. `ok-deviation` cells are citable and carry a
`*n` marker whose footnote quotes the count decomposition. A non-citable cell
prints its status (`error`, `mismatch`, `id-mismatch`, `skipped`) and is
uncoloured, never zero; a `skipped` cell carries a `†n` marker whose footnote
gives the skip reason. The write tier
shares the `databases` figure: its four rows sit below the reads, under a rule
and a "write tier" label, in the `threads=single` panels only (it runs once;
the `threads=parallel` cells say `n/a`), coloured by ratio to 3DCityDB like
the reads. Its footnote keeps Caveat 19 — different operations, not one scale
— with the area expressions and the rows each importer added. The
`duckdb-cityparquet-writeback` tag has no column of its own: each
CityParquet (DuckDB) write cell stacks the in-engine value (upper line and
half) over the value with package write-back (lower line and half), each with
its own ratio and colour.
