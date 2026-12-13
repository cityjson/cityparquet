"""The rebuilt database family, and the format family's retired `project` rows."""

import json
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import pytest

from benchviz import figures, html, prep

FIXTURES = Path(__file__).parent / "fixtures"
LIVE = Path(__file__).parents[2] / "formats"


def _bench(tmp_path: Path, *, databases: bool) -> Path:
    bench = tmp_path / "benchmark" / "formats"
    shutil.copytree(FIXTURES / "benchviz", bench)
    shutil.copy(LIVE / "READ_BENCHMARK.md", bench / "READ_BENCHMARK.md")
    if databases:
        shutil.copytree(FIXTURES / "benchviz-databases", tmp_path / "benchmark" / "databases")
    return bench


def _records(db: dict, **match) -> list[dict]:
    return [r for r in db["records"] if all(r.get(k) == v for k, v in match.items())]


def test_every_row_is_keyed_by_system_scenario_and_thread_configuration(tmp_path: Path):
    db = prep.load_databases(prep.Inputs(_bench(tmp_path, databases=True)))
    assert db["dataset"] == "3dbag_n10000" and db["objects"] == 10004
    keys = [(r["format"], r["scenario"], r["threads"]) for r in db["records"]]
    assert len(keys) == len(set(keys))
    reads = _records(db, tier="read")
    assert {r["threads"] for r in reads} == {"single", "parallel"}
    # The database family has no `count` row: every system answers it from
    # metadata. The format family keeps its own.
    assert "count" not in prep.DB_READ_SCENARIOS
    assert "count" in prep.QUERY_ORDER
    assert "count" not in {r["scenario"] for r in reads}
    # One hit plus the miss per system and configuration; the format
    # family's positional hits are not database rows.
    for config in ("single", "parallel"):
        probes = {r["scenario"] for r in _records(db, format="cjdb", threads=config)}
        assert {"id-lookup", "id-miss"} <= probes
        assert not probes & {"id-10pct", "id-50pct", "id-90pct"}
    assert [q for q in prep.DB_READ_SCENARIOS if q.startswith("id-")] == ["id-lookup", "id-miss"]
    # The join control is DuckDB's.
    assert {r["format"] for r in _records(db, scenario="parts-per-building-join")} == {
        "duckdb-cityparquet"
    }
    window = _records(db, format="cjdb", scenario="bbox-5pct", threads="single")[0]
    assert window["achieved"] == 0.049980


def test_the_write_tier_is_its_own_tier_and_storage_comes_from_reads(tmp_path: Path):
    db = prep.load_databases(prep.Inputs(_bench(tmp_path, databases=True)))
    writes = _records(db, tier="write")
    assert {r["scenario"] for r in writes} == set(prep.DB_WRITE_SCENARIOS)
    assert {r["format"] for r in writes} == {
        "duckdb-cityparquet",
        "duckdb-cityparquet-writeback",
        "cjdb",
        "3dcitydb",
    }
    assert "duckdb-cityparquet-writeback" not in {s["format"] for s in db["sizes"]}
    error = _records(db, format="duckdb-cityparquet", scenario="append-object")[0]
    assert error["status"] == "error" and error["time_s"] is None


def test_an_ok_deviation_row_is_citable_and_footnoted(tmp_path: Path):
    db = prep.load_databases(prep.Inputs(_bench(tmp_path, databases=True)))
    deviated = _records(db, scenario="bbox-25pct", threads="single")
    assert {r["status"] for r in deviated} == {"ok-deviation"}
    assert all(r["deviation"].endswith("spread=0.000400") for r in deviated)
    assert all(r["time_s"] is not None for r in deviated)
    assert _records(db, scenario="bbox-25pct", threads="parallel")[0]["status"] == "ok"


def test_database_conditions_carry_the_windows_and_predicates(tmp_path: Path):
    data, _ = prep.build(prep.Inputs(_bench(tmp_path, databases=True)))
    conditions = data["meta"]["conditions"]
    assert "databases-write" not in conditions
    lines = conditions["databases"]
    windows = next(line for line in lines if line.startswith("Spatial windows"))
    assert "bbox-1pct achieved 1 %" in windows and "bbox-25pct achieved 25 %" in windows
    assert any("b3_dak_type = 'slanted'" in line for line in lines)
    assert any(line.startswith("Attribute range: b3_h_dak_max > ") for line in lines)
    # The write tier's conditions follow the reads' in the same list.
    assert any(line.startswith("Write rows: different operations, not one scale") for line in lines)
    assert any("feature-rows-added 9" in line for line in lines)


def test_the_current_schema_reads_working_memory_and_the_index_split(tmp_path: Path):
    db = prep.load_databases(prep.Inputs(_bench(tmp_path, databases=True)))
    assert all("peak_rss_bytes" not in r for r in db["records"])
    geometry = _records(db, format="cjdb", scenario="geometry-scan", threads="single")[0]
    assert geometry["peak_memory_bytes"] is not None
    sizes = {s["format"]: s for s in db["sizes"]}
    assert sizes["cjdb"]["index_bytes"] == 16744448
    assert sizes["duckdb-cityparquet"]["bloom_filter_bytes"] == 20000
    mismatched = _records(db, format="cjdb", scenario="id-lookup", threads="single")[0]
    assert mismatched["status"] == "id-mismatch"


def test_a_csv_without_the_working_memory_column_is_refused(tmp_path: Path):
    bench = _bench(tmp_path, databases=True)
    csv_path = bench.parent / "databases" / "results" / "3dbag_n10000.csv"
    text = csv_path.read_text(encoding="utf-8")
    csv_path.write_text(text.replace("peak_working_mem_bytes", "peak_rss_bytes", 1), encoding="utf-8")
    with pytest.raises(prep.PrepError, match="no `peak_working_mem_bytes` column"):
        prep.load_databases(prep.Inputs(bench))


def test_a_header_the_manifest_contradicts_is_refused(tmp_path: Path):
    bench = _bench(tmp_path, databases=True)
    manifest_path = bench.parent / "databases" / "results" / "3dbag_n10000.manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["memory_measurement"]["metric"] = "peak_rss_bytes"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    try:
        prep.load_databases(prep.Inputs(bench))
    except prep.PrepError as error:
        assert "memory metric" in str(error)
    else:
        raise AssertionError("a contradicted header must not load")


def _row(layout: dict, scenario: str) -> int:
    return layout["rows"].index(scenario)


def test_the_write_tier_is_rows_of_the_single_panel_and_n_a_in_parallel(tmp_path: Path):
    data, _ = prep.build(prep.Inputs(_bench(tmp_path, databases=True)))
    layout = figures.database_blocks(data)
    rows, systems = layout["rows"], layout["systems"]
    # Reads, one blank separator, then the write tier in the catalogue's order.
    separator = rows.index(figures.DB_WRITE_SEPARATOR)
    assert rows[separator + 1 :] == list(prep.DB_WRITE_SCENARIOS)
    assert all(q not in prep.DB_WRITE_SCENARIOS for q in rows[:separator])
    # The write-back tag is stacked inside the CityParquet (DuckDB) cell, not a column.
    assert "duckdb-cityparquet-writeback" not in systems
    duck, base = systems.index("duckdb-cityparquet"), systems.index("3dcitydb")
    for field in ("time_s", "peak_memory_bytes"):
        single = layout["blocks"][(field, "single")]
        parallel = layout["blocks"][(field, "parallel")]
        for scenario in prep.DB_WRITE_SCENARIOS:
            assert {c[1] for c in parallel[_row(layout, scenario)]} == {"n/a"}
        ratio, text, stacked, low = single[_row(layout, "attr-add")][duck]
        assert stacked and text.count("\n") == 1 and text.count("\u00d7") == 2
        assert text.split("\n")[1].startswith("+wb ")
        assert ratio is not None and low is not None and low > ratio
        # The baseline's own write cell is coloured at a ratio of one.
        assert single[_row(layout, "attr-add")][base][0] == 1.0
    time = layout["blocks"][("time_s", "single")]
    assert time[_row(layout, "append-object")][duck][1] == "error\n+wb error"
    rss = layout["blocks"][("peak_memory_bytes", "single")]
    assert rss[_row(layout, "append-object")][base][1] == "not sampled"


def test_one_database_figure_carries_reads_writes_and_the_write_footnote(tmp_path: Path):
    data, _ = prep.build(prep.Inputs(_bench(tmp_path, databases=True)))
    out = tmp_path / "figures"
    with plt.rc_context({"svg.fonttype": "none"}):
        figures.databases(data, out)
    assert not (out / "databases-write.svg").exists()
    assert not hasattr(figures, "databases_write")
    svg = (out / "databases.svg").read_text(encoding="utf-8")
    for text in (
        "threads=single (primary)",
        "threads=parallel (disclosed second pass)",
        "Spatial 25 %",
        "Id lookup (miss)",
        "Parts per building (join)",
        "(DuckDB)",
        "*1",
        "ok-deviation, Spatial 25 %, threads=single",
        ">mismatch<",
        "skipped †1",
        "†1 skipped, Attribute range: fixture skip",
        ">id-mismatch<",
        "Peak working memory",
        "Storage with and without indexes",
        "no index 7.6 MB",
        "indexes 30 kB",
        ">n/a<",
        "write tier",
        "Add attribute",
        "Update attribute",
        "Delete attribute",
        "Append one building",
        ">error<",
        "not one scale",
        "each system does different",
        "Area expression",
        "feature-rows-added 9",
        "duckdb-cityparquet-writeback",
    ):
        assert text in svg, text


def test_the_page_lists_one_database_figure_with_its_conditions(tmp_path: Path):
    data, _ = prep.build(prep.Inputs(_bench(tmp_path, databases=True)))
    data_path = tmp_path / "bench_data.json"
    data_path.write_text(json.dumps(data), encoding="utf-8")
    figures_dir = tmp_path / "figures"
    figures.databases(data, figures_dir)
    page = html.main(data_path, tmp_path / "index.html", figures_dir).read_text(encoding="utf-8")
    paths = [path for path, _title, _lines in html.sections(data)]
    assert "Database write tier" not in page and "databases-write" not in paths
    section = page.split("<h2>Database comparison</h2>", 1)[1].split("</section>", 1)[0]
    assert "<img" in section and "bbox-5pct achieved" in section and "not one scale" in section


def test_retired_project_rows_are_ignored_not_fatal(tmp_path: Path):
    bench = _bench(tmp_path, databases=False)
    assert ",project," in (bench / "results" / "delft.csv").read_text()
    data, anomalies = prep.build(prep.Inputs(bench))
    assert "project" not in {r["scenario_key"] for r in data["read"]}
    assert any("retired scenario 'project'" in note for note in anomalies)
    assert "project" not in prep.QUERY_ORDER and "project" not in figures.SCENARIO_LABELS


def test_format_conditions_print_the_predicate_and_the_windows(tmp_path: Path):
    bench = _bench(tmp_path, databases=False)
    inputs = prep.Inputs(bench)
    (inputs.read_dir / "delft.csv.params.json").write_text(
        json.dumps(
            {
                "attr_filter": {
                    "column": "TerrainHeight",
                    "pred": {"ge": 2.45},
                    "matched": 217,
                    "share": 0.2544,
                    "hand_picked": True,
                },
                "windows": [{"tag": "bbox-1pct", "achieved": 0.0106, "approx": False}],
            }
        )
    )
    records = [
        {"dataset": "delft", "scenario_key": "attr-filter", "notes": "attr=TerrainHeight>=2.45"},
        {"dataset": "nyc", "scenario_key": "attr-filter", "notes": "attr=BIN=1000000;no-attr-index"},
    ]
    lines = prep.format_conditions(inputs, records)
    delft = next(line for line in lines if line.startswith("delft:"))
    assert "TerrainHeight >= 2.45 (217 matched, share 25.4 %, hand-picked)" in delft
    assert "bbox-1pct achieved 1.06 %" in delft
    assert delft == (
        "delft: attribute filter TerrainHeight >= 2.45 (217 matched, share 25.4 %, hand-picked); "
        "windows bbox-1pct achieved 1.06 %"
    )
    # Without a sidecar the predicate comes from the notes, disclosures dropped.
    assert next(line for line in lines if line.startswith("nyc:")) == (
        "nyc: attribute filter attr=BIN=1000000"
    )


def test_format_conditions_keep_a_predicate_value_with_a_space_whole(tmp_path: Path):
    """3DBAG's `b3_dak_type == "multiple horizontal"`: the value contains a
    space, in the sidecar and in the `notes` tag alike, and neither path may
    cut it at the space."""
    bench = _bench(tmp_path, databases=False)
    inputs = prep.Inputs(bench)
    (inputs.read_dir / "3dbag_n1000.csv.params.json").write_text(
        json.dumps(
            {
                "attr_filter": {
                    "column": "b3_dak_type",
                    "pred": {"eq": "multiple horizontal"},
                    "matched": 202,
                    "share": 0.0905,
                    "hand_picked": True,
                }
            }
        )
    )
    tag = "attr=b3_dak_type=multiple horizontal;no-attr-index"
    records = [
        {"dataset": "3dbag_n1000", "scenario_key": "attr-filter", "notes": tag},
        {"dataset": "no_sidecar", "scenario_key": "attr-filter", "notes": tag},
    ]
    lines = prep.format_conditions(inputs, records)
    assert next(line for line in lines if line.startswith("3dbag_n1000:")) == (
        "3dbag_n1000: attribute filter b3_dak_type = 'multiple horizontal' "
        "(202 matched, share 9.05 %, hand-picked)"
    )
    assert next(line for line in lines if line.startswith("no_sidecar:")) == (
        "no_sidecar: attribute filter attr=b3_dak_type=multiple horizontal"
    )
