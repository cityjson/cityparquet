"""The geometry path, on four buildings from the centre of Amsterdam (3DBAG).

One of them, Pand 0363100012165051, has a solid that val3dity reports as
non-manifold (error 303); the other three are valid.
"""
from pathlib import Path

import duckdb
import pytest

from morphology import measure

FIXTURE = Path(__file__).parent / "fixtures" / "amsterdam_window.parquet"
INVALID = "NL.IMBAG.Pand.0363100012165051"


@pytest.fixture(scope="module")
def rows(tmp_path_factory):
    out = tmp_path_factory.mktemp("morphology") / "window_indices.parquet"
    try:
        con = measure.connect()
    except duckdb.Error as error:  # no network for the community extension
        pytest.skip(f"three_d extension unavailable: {error}")
    measure.window_indices(con, str(FIXTURE), str(out))
    table = con.sql(f"SELECT * FROM '{out}' ORDER BY building_id")
    return [dict(zip(table.columns, row)) for row in table.fetchall()]


def test_one_row_per_building(rows):
    assert len(rows) == 4
    assert all(row["footprint_wkb"] is not None for row in rows)


def test_geometry_agrees_with_the_attributes(rows):
    for row in rows:
        if row["building_id"] == INVALID:
            continue
        assert row["volume_m3"] == pytest.approx(row["attr_volume_m3"], rel=1e-2)
        # In the Amsterdam window the area of the solid lies within 4 % of the
        # recorded areas for 98 % of the buildings; the cause is not known.
        assert row["area_m2"] == pytest.approx(row["attr_area_m2"], rel=5e-2)
        assert row["hemisphericality"] == pytest.approx(
            row["attr_hemisphericality"], abs=0.03)
        assert 0 < row["cubeness"] < 1.2


def test_unmeasurable_solid_has_no_volume_and_no_index(rows):
    row = next(row for row in rows if row["building_id"] == INVALID)
    assert row["valid"] is False
    assert row["volume_m3"] is None
    assert row["hemisphericality"] is None and row["cubeness"] is None
    assert row["attr_volume_m3"] is not None


def test_cities_are_read_from_the_pand_identifier():
    city = duckdb.sql(
        f"SELECT {measure.CITY_SQL} FROM (VALUES ('{INVALID}'), "
        "('NL.IMBAG.Pand.0503100000013054')) t(building_id)").fetchall()
    assert city == [("Amsterdam",), (None,)]
