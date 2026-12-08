import math

import duckdb
import pytest

from morphology.indices import MAX_HEMISPHERICALITY, CUBENESS_SQL, HEMISPHERICALITY_SQL, cubeness, hemisphericality


def test_hemisphere_has_hemisphericality_one():
    radius = 7.0
    volume = 2 / 3 * math.pi * radius**3
    # The reference area of the formula is the dome alone, without the base.
    area = 2 * math.pi * radius**2
    assert hemisphericality(volume, area) == pytest.approx(1.0)


def test_cube_has_cubeness_one():
    side = 4.0
    assert cubeness(side**3, 6 * side**2) == pytest.approx(1.0)


def test_elongated_box_is_less_compact_than_cube():
    volume, area = 1 * 1 * 50, 2 * (1 + 50 + 50)
    assert cubeness(volume, area) < 0.5
    assert hemisphericality(volume, area) < 0.2


@pytest.mark.parametrize("volume, area", [(438.76, 386.54), (40.0, 65.96), (1.0e6, 3.7e5)])
def test_sql_expressions_match_the_functions(volume, area):
    hemi, cube = duckdb.sql(
        f"SELECT {HEMISPHERICALITY_SQL}, {CUBENESS_SQL} "
        f"FROM (SELECT {volume}::DOUBLE AS volume_m3, {area}::DOUBLE AS area_m2)"
    ).fetchall()[0]
    assert hemi == pytest.approx(hemisphericality(volume, area))
    assert cube == pytest.approx(cubeness(volume, area))


def test_no_index_without_volume_or_area():
    assert hemisphericality(None, 10.0) is None
    assert cubeness(10.0, 0.0) is None
    hemi, cube = duckdb.sql(
        f"SELECT {HEMISPHERICALITY_SQL}, {CUBENESS_SQL} "
        "FROM (SELECT NULL::DOUBLE AS volume_m3, 0::DOUBLE AS area_m2)"
    ).fetchall()[0]
    assert hemi is None and cube is None


def test_sphere_bounds_the_hemisphericality_of_a_solid():
    radius = 3.0
    sphere = hemisphericality(4 / 3 * math.pi * radius**3, 4 * math.pi * radius**2)
    assert sphere == pytest.approx(MAX_HEMISPHERICALITY)
    assert hemisphericality(4.0**3, 6 * 4.0**2) < MAX_HEMISPHERICALITY
