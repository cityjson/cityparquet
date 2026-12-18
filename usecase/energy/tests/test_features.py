import duckdb
import pytest

from energy.errors import MissingColumns, MissingLoD
from energy.features import available_lods, build_features, lod_to_suffix
from .conftest import requires_extensions


def test_lod_to_suffix():
    assert lod_to_suffix("2.2") == "lod2_2"
    assert lod_to_suffix("1.3") == "lod1_3"
    with pytest.raises(MissingLoD):
        lod_to_suffix("22")


def test_available_lods(fixture_path):
    con = duckdb.connect()
    assert available_lods(con, str(fixture_path)) == ["0.0", "1.2", "1.3", "2.2"]


def test_missing_lod_lists_available(fixture_path):
    con = duckdb.connect()
    with pytest.raises(MissingLoD, match="2.2"):
        build_features(con, str(fixture_path), "9.9")


def test_build_features_rejects_non_3dbag_input(fixture_path, tmp_path):
    """Non-3DBAG CityParquet input (missing oorspronkelijkbouwjaar / b3_*
    reference columns) must fail with a clear MissingColumns error, not a
    raw BinderException from the SQL referencing those columns."""
    con = duckdb.connect()
    tmp_input = tmp_path / "no_bouwjaar.parquet"
    con.execute(
        """
        COPY (
          SELECT * EXCLUDE (oorspronkelijkbouwjaar)
          FROM read_parquet($fixture)
        ) TO $out (FORMAT PARQUET, COMPRESSION ZSTD)
        """,
        {"fixture": str(fixture_path), "out": str(tmp_input)},
    )

    with pytest.raises(MissingColumns, match="oorspronkelijkbouwjaar"):
        build_features(con, str(tmp_input), "2.2")


@requires_extensions
def test_build_features_volumes_match_3dbag(fixture_path):
    from energy.db import connect

    table = build_features(connect(), str(fixture_path), "2.2")
    assert table.num_rows == 150
    rows = table.to_pylist()
    rel_errs = sorted(
        abs(r["volume_m3"] - r["b3_volume_lod22"]) / r["b3_volume_lod22"]
        for r in rows if r["b3_volume_lod22"]
    )
    median = rel_errs[len(rel_errs) // 2]
    assert median < 0.01, f"median volume error {median:.4f}"
    assert all(r["height_m"] > 0 for r in rows)
    assert all(r["sv_ratio"] and r["sv_ratio"] > 0 for r in rows)


@requires_extensions
def test_build_features_unmeasurable_solids_are_null():
    """A solid that is not closed or not manifold has no volume. The building
    keeps its row, and the measure the extension refuses is null rather than
    an error that stops the run or a sum over the remaining parts."""
    from energy.db import connect
    from .conftest import FIXTURES

    table = build_features(connect(), str(FIXTURES / "open_solid.parquet"), "2.2")
    rows = {r["building_id"]: r for r in table.to_pylist()}
    assert len(rows) == 4

    # Not closed: no volume, but the area of its faces is still defined.
    opened = rows.pop("NL.IMBAG.Pand.0503100000034790")
    assert opened["is_closed"] is False
    assert opened["volume_m3"] is None
    assert opened["sv_ratio"] is None
    assert opened["envelope_m2"] > 0
    assert opened["height_m"] > 0
    assert opened["footprint_m2"] > 0

    # Closed but not manifold, with degenerate faces: neither measure.
    broken = rows.pop("NL.IMBAG.Pand.0503100000019968")
    assert broken["is_closed"] is True
    assert broken["volume_m3"] is None
    assert broken["envelope_m2"] is None
    assert broken["sv_ratio"] is None
    assert broken["height_m"] > 0

    for r in rows.values():
        assert r["is_closed"] is True
        assert r["volume_m3"] > 0
        assert r["envelope_m2"] > 0
