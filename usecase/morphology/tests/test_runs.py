"""Reading the cost of a run from a DuckDB profile, as `fetch` records it."""
from morphology import runs

# The head of the profile of the national query, as DuckDB 2.0.0 printed it.
PROFILE = """\
┌─────────────────────────────────────┐
│┌───────────────────────────────────┐│
││         HTTPFS HTTP Stats         ││
││                                   ││
││           in: 486.7 MiB           ││
││            out: 0 bytes           ││
││              #HEAD: 1             ││
││             #GET: 2586            ││
││              #PUT: 0              ││
│└───────────────────────────────────┘│
└─────────────────────────────────────┘
"""


def test_bytes_and_requests_are_read_from_the_profile():
    assert runs.http_stats(PROFILE) == {"http_in_bytes": 510_341_939, "get_requests": 2586}


def test_a_profile_without_http_stats_gives_nothing():
    assert runs.http_stats("Total Time: 0.01s") == {"http_in_bytes": None, "get_requests": None}


def test_units_of_the_profile():
    assert runs.to_bytes("0 bytes") == 0
    assert runs.to_bytes("6.6 KiB") == 6758
    assert runs.to_bytes("1.5 GiB") == 1_610_612_736


def test_a_query_is_summarised_by_its_median():
    summary = runs.summarise([
        {"wall_seconds": 12.9, "http_in_bytes": 510, "get_requests": 2586},
        {"wall_seconds": 12.1, "http_in_bytes": 510, "get_requests": 2586},
        {"wall_seconds": 30.0, "http_in_bytes": 512, "get_requests": 2590},
    ])
    assert summary["n_runs"] == 3
    assert summary["median_wall_seconds"] == 12.9
    assert summary["median_http_in_bytes"] == 510
    assert summary["wall_seconds"] == [12.9, 12.1, 30.0]
