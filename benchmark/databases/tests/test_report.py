import csv

from citybench.config import Measurement
import pytest

from citybench.report import COLUMNS, merge_retake, row_from_measurement, write_csv


def test_columns_match_the_inherited_contract_exactly():
    assert COLUMNS == (
        "dataset", "format", "scenario", "selectivity", "result_count",
        "time_mean_s", "time_std_s", "time_median_s", "time_min_s",
        "time_max_s", "time_q1_s", "time_q3_s", "peak_heap_bytes", "peak_working_mem_bytes",
        "repeat", "notes", "bytes_read", "http_requests",
        "server_time_mean_s", "server_time_std_s", "server_time_median_s",
        "server_time_min_s", "server_time_max_s", "server_time_q1_s",
        "server_time_q3_s", "size_bytes", "size_bytes_no_index",
        "status", "raw_time_samples_s", "raw_server_time_samples_s",
    )


def test_size_columns_are_stamped_onto_the_row():
    m = Measurement(result_count=1, times_s=[1.0], server_times_s=[], peak_working_mem_bytes=None)
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
        size_bytes=5000, size_bytes_no_index=4000,
    )
    assert row["size_bytes"] == "5000"
    assert row["size_bytes_no_index"] == "4000"


def test_size_columns_blank_when_unknown():
    m = Measurement(result_count=1, times_s=[1.0], server_times_s=[], peak_working_mem_bytes=None)
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    assert row["size_bytes"] == ""
    assert row["size_bytes_no_index"] == ""


def test_row_reports_the_mean_and_population_std_dev_at_six_decimals():
    # [0.1, 0.1, 0.4] has mean 0.2 but median 0.1, so a mean/median swap
    # would change `time_mean_s`; its population std dev is sqrt(0.06/3).
    m = Measurement(
        result_count=42,
        times_s=[0.1, 0.1, 0.4],
        server_times_s=[],
        peak_working_mem_bytes=None,
    )
    row = row_from_measurement(
        dataset="delft", fmt="cjdb", scenario="geometry-scan",
        measurement=m, selectivity=None,
    )
    assert row["time_mean_s"] == "0.200000"
    assert row["time_std_s"] == "0.141421"
    assert row["result_count"] == "42"
    assert row["repeat"] == "3"


def test_row_reports_median_quartiles_and_range_by_linear_interpolation():
    # Even n: the median is the mean of the two middle values; q1/q3 sit at
    # p*(n-1) on the sorted samples (positions 0.75 and 2.25 for n = 4).
    m = Measurement(
        result_count=1,
        times_s=[0.4, 0.1, 0.3, 0.2],
        server_times_s=[0.8, 0.2, 0.6, 0.4],
        peak_working_mem_bytes=None,
    )
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    assert row["time_median_s"] == "0.250000"
    assert row["time_q1_s"] == "0.175000"
    assert row["time_q3_s"] == "0.325000"
    assert (row["time_min_s"], row["time_max_s"]) == ("0.100000", "0.400000")
    assert row["server_time_median_s"] == "0.500000"
    assert row["server_time_q1_s"] == "0.350000"
    assert row["server_time_q3_s"] == "0.650000"
    assert (row["server_time_min_s"], row["server_time_max_s"]) == ("0.200000", "0.800000")


def test_local_transport_columns_are_always_empty():
    m = Measurement(result_count=1, times_s=[1.0], server_times_s=[], peak_working_mem_bytes=None)
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    assert row["bytes_read"] == ""
    assert row["http_requests"] == ""


def test_server_time_reported_when_present():
    m = Measurement(
        result_count=1, times_s=[1.0], server_times_s=[0.4, 0.6], peak_working_mem_bytes=None,
    )
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    assert row["server_time_mean_s"] == "0.500000"


def test_selectivity_formatted_or_blank():
    m = Measurement(result_count=1, times_s=[1.0], server_times_s=[], peak_working_mem_bytes=None)
    with_sel = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="bbox-query", measurement=m, selectivity=0.25,
    )
    assert with_sel["selectivity"] == "0.250000"
    without = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    assert without["selectivity"] == ""


def test_write_csv_roundtrips(tmp_path):
    m = Measurement(result_count=7, times_s=[0.5], server_times_s=[], peak_working_mem_bytes=None)
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="geometry-scan", measurement=m, selectivity=None,
    )
    out = tmp_path / "r.csv"
    write_csv(out, [row])
    with out.open() as fh:
        got = list(csv.DictReader(fh))
    assert got[0]["result_count"] == "7"
    assert list(got[0].keys()) == list(COLUMNS)


# --- the `status` override ------------------------------------------------
#
# `ok-deviation` is not visible in `notes`: a deviating row keeps its full
# `count-mismatch: ...` detail, because that decomposition is the row's
# value. Only the runner knows whether the spread was inside the run's
# stated tolerance, so it supplies the status rather than having this
# module re-derive it from the text.


def _measurement(notes: str = "") -> Measurement:
    return Measurement(
        result_count=1, times_s=[0.1], server_times_s=[], peak_working_mem_bytes=None,
        notes=notes,
    )


def test_status_is_taken_from_the_runner_when_supplied():
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="bbox-query",
        measurement=_measurement("count-mismatch: cjdb=9 3dcitydb=10 spread=0.1"),
        selectivity=None, status="ok-deviation",
    )
    assert row["status"] == "ok-deviation"
    # The detail is kept, not dropped.
    assert "count-mismatch" in row["notes"]


def test_error_and_skipped_still_win_over_the_supplied_status():
    # A system that never answered has no count to have deviated.
    for notes, expected in (("error: RuntimeError", "error"),
                            ("skipped: no numeric attribute", "skipped")):
        row = row_from_measurement(
            dataset="d", fmt="cjdb", scenario="attr-stats",
            measurement=_measurement(notes), selectivity=None,
            status="ok-deviation",
        )
        assert row["status"] == expected


def test_status_falls_back_to_the_note_when_the_runner_supplies_none():
    row = row_from_measurement(
        dataset="d", fmt="cjdb", scenario="bbox-query",
        measurement=_measurement("count-mismatch: cjdb=9 3dcitydb=10"),
        selectivity=None,
    )
    assert row["status"] == "mismatch"


def test_partial_results_survive_a_run_that_never_finishes(tmp_path):
    import csv
    import json
    from citybench.report import COLUMNS, PartialResults
    partial = PartialResults(tmp_path, "slice", {"ingest_s": {"cjdb": 2460.0}})
    for scenario in ("geometry-scan", "attr-stats"):
        partial.append([{**dict.fromkeys(COLUMNS, ""), "scenario": scenario}])
        with partial.path.open(newline="") as fh:
            assert list(csv.DictReader(fh))[-1]["scenario"] == scenario
    assert partial.path.parent == tmp_path / "partial"
    assert json.loads(partial.context_path.read_text())["ingest_s"] == {"cjdb": 2460.0}


def test_partial_results_never_overwrite_an_earlier_run_and_go_once_complete(tmp_path):
    from citybench.report import PartialResults
    first, second = PartialResults(tmp_path, "slice", {}), PartialResults(tmp_path, "slice", {})
    assert first.path != second.path
    second.discard()
    assert not second.path.exists() and not second.context_path.exists()
    assert first.path.exists() and first.context_path.exists()


def _cell(fmt, scenario, notes, median):
    row = dict.fromkeys(COLUMNS, "")
    row.update(format=fmt, scenario=scenario, notes=notes, time_median_s=median)
    return row


def test_a_retake_replaces_its_own_cells_and_marks_them():
    base = [_cell("cjdb", "bbox-query", "fetch: binary threads=single bbox-1pct achieved=0.01", "1"),
            _cell("cjdb", "bbox-query", "fetch: binary threads=single bbox-5pct achieved=0.05", "2"),
            _cell("cjdb", "bbox-query", "fetch: binary threads=parallel bbox-1pct achieved=0.01 busy", "3"),
            _cell("3dcitydb", "geometry-scan", "error: OutOfMemory threads=parallel", "")]
    retake = [_cell("cjdb", "bbox-query", "fetch: binary threads=parallel bbox-1pct achieved=0.01", "9"),
              _cell("3dcitydb", "geometry-scan", "fetch: binary threads=parallel", "8")]
    merged = merge_retake(base, retake)
    assert [r["time_median_s"] for r in merged] == ["1", "2", "9", "8"]
    assert [r["notes"].endswith(" retake") for r in merged] == [False, False, True, True]
    assert "busy" not in merged[2]["notes"]


def test_a_retake_of_a_cell_the_run_does_not_have_is_refused():
    with pytest.raises(ValueError, match="id-lookup"):
        merge_retake([_cell("cjdb", "geometry-scan", "threads=single", "1")],
                     [_cell("cjdb", "id-lookup", "threads=single id-miss", "2")])
