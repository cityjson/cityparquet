"""Plain bar charts for the manuscript, under ``<figures>/paper/``.

The heatmaps in ``figures.py`` are written for the HTML summary: they carry a
title, printed values, factors and footnotes. A journal figure gets its
explanation from the caption in the manuscript, so these charts carry only the
axes, the bars and a small legend, on a white background, at the width of a
text column. Each file shows one quantity:

- ``read_time``     read time per query and format, local disk;
- ``network_time``  the same over the simulated network;
- ``network_bytes`` bytes fetched per query and format;
- ``read_time_all`` read time of all ten queries, for the appendix;
- ``network_all``   time, bytes and HTTP requests of all ten queries over the
  simulated network, for the appendix;
- ``db_storage``    storage of the database comparison, data and indexes;
- ``db_query_time`` its query time, single thread.

All of them show the manifest's slice dataset (``meta.slice_dataset``). A
quantity the run did not measure produces no file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.patches import Patch

PAPER_DIR = "paper"
INK = "#1E1E1E"
RULE = "#D9D9D9"
SUBJECT = "#0072B2"  # CityParquet: the one highlight of the manuscript's diagrams
FORMAT_FILL = {
    "citygml": "#E6E6E6",
    "cityjson": "#C4C4C4",
    "cityjsonseq": "#9E9E9E",
    "flatcitybuf": "#6E6E6E",
    "cityparquet": SUBJECT,
}
FORMAT_LABELS = {
    "citygml": "CityGML-XML",
    "cityjson": "CityJSON",
    "cityjsonseq": "CityJSONSeq",
    "flatcitybuf": "FlatCityBuf",
    "cityparquet": "CityParquet",
}
FORMAT_QUERIES = (
    ("full-read", "Read all"),
    ("bbox-1pct", "Spatial\nwindow, 1 %"),
    ("attr-filter", "Attribute\nfilter"),
    ("attr-stats", "Attribute\nstatistics"),
    ("id-50pct", "Identifier\nlookup"),
)
# Every query of the format comparison, numbered as in the manuscript's appendix.
ALL_FORMAT_QUERIES = (
    ("full-read", "Q1\nRead all"),
    ("bbox-1pct", "Q2\nSpatial,\n1 %"),
    ("bbox-5pct", "Q3\nSpatial,\n5 %"),
    ("bbox-25pct", "Q4\nSpatial,\n25 %"),
    ("attr-filter", "Q5\nAttribute\nfilter"),
    ("attr-stats", "Q6\nAttribute\nstatistics"),
    ("id-10pct", "Q7\nIdentifier\nat 10 %"),
    ("id-50pct", "Q8\nIdentifier\nat 50 %"),
    ("id-90pct", "Q9\nIdentifier\nat 90 %"),
    ("id-miss", "Q10\nIdentifier,\nmissing"),
)
DATABASE_FILL = {"3dcitydb": "#E6E6E6", "cjdb": "#9E9E9E", "duckdb-cityparquet": SUBJECT}
DATABASE_LABELS = {
    "3dcitydb": "3DCityDB",
    "cjdb": "cjdb",
    "duckdb-cityparquet": "CityParquet (DuckDB)",
}
DATABASE_QUERIES = (
    ("geometry-scan", "Read all\ngeometry"),
    # The 5 % and 25 % windows are measured and stay in the tables; the
    # manuscript chart shows one window.
    ("bbox-1pct", "Spatial\nwindow, 1 %"),
    ("attr-filter", "Attribute\nfilter"),
    ("attr-range", "Attribute\nrange"),
    ("attr-stats", "Attribute\nstatistics"),
    ("id-lookup", "Identifier\nlookup"),
    ("id-miss", "Identifier,\nmissing"),
    ("lod-query", "One LoD"),
    ("parts-per-building", "Parts per\nbuilding"),
)
RC = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 8,
    "axes.labelsize": 8,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "legend.fontsize": 7.5,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "axes.edgecolor": INK,
    "axes.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "svg.hashsalt": "benchviz",
}
# A bar drawn from another query's value: hatched, and named in the legend.
REUSED_HATCH = "////"


def _save(fig: plt.Figure, name: str, out: Path) -> list[Path]:
    folder = out / PAPER_DIR
    folder.mkdir(parents=True, exist_ok=True)
    files = [folder / f"{name}.svg", folder / f"{name}.png"]
    fig.savefig(files[0], bbox_inches="tight", metadata={"Date": None})
    fig.savefig(files[1], dpi=300, bbox_inches="tight")
    plt.close(fig)
    return files


def _value(value: float) -> str:
    """Three significant figures, with thousands separators and no exponent."""
    if value >= 100:
        return f"{value:,.0f}"
    if value >= 10:
        return f"{value:.1f}"
    if value >= 1:
        return f"{value:.2f}"
    return f"{value:.3f}" if value >= 0.01 else f"{value:.4f}"


def _grouped(
    ax: Axes,
    groups: list[str],
    series: list[tuple[str, str, list[tuple[float | None, bool]]]],
    ylabel: str,
    reused_label: str | None,
    *,
    value_size: float = 6,
    number: Callable[[float], str] = _value,
    legend: bool = True,
) -> None:
    """Log-scale grouped bars: one group per query, one bar per series.

    Each value is ``(number, reused)``; ``None`` leaves a gap, and a reused
    value is hatched.
    """
    width = 0.8 / len(series)
    handles = []
    any_reused = False
    for index, (label, colour, values) in enumerate(series):
        offset = (index - (len(series) - 1) / 2) * width
        for position, (value, reused) in enumerate(values):
            if value is None or value <= 0:
                continue
            any_reused = any_reused or reused
            ax.bar(
                position + offset,
                value,
                width * 0.92,
                color=colour,
                edgecolor=INK,
                linewidth=0.4,
                hatch=REUSED_HATCH if reused else None,
                zorder=2,
            )
            if not reused:
                # The measured value, upright above its bar; a reused bar
                # repeats the value printed on the read-all bar.
                ax.text(
                    position + offset,
                    value * 1.12,
                    number(value),
                    rotation=90,
                    ha="center",
                    va="bottom",
                    fontsize=value_size,
                    color=INK,
                )
        handles.append(Patch(facecolor=colour, edgecolor=INK, linewidth=0.4, label=label))
    if any_reused and reused_label:
        handles.append(
            Patch(facecolor="white", edgecolor=INK, linewidth=0.4, hatch=REUSED_HATCH, label=reused_label)
        )
    ax.set_yscale("log")
    ax.set_ylabel(ylabel)
    low, high = ax.get_ylim()
    ax.set_ylim(low, high * 5)  # room for the printed values
    ax.set_xticks(range(len(groups)), groups)
    ax.tick_params(axis="x", length=0)
    ax.yaxis.grid(True, color=RULE, linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    if not legend:
        return
    ax.legend(
        handles=handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=len(handles),
        frameon=False,
        handlelength=1.2,
        columnspacing=1.2,
    )


def _slice(data: dict[str, Any]) -> str | None:
    return (data.get("meta") or {}).get("slice_dataset")


def _read_series(data: dict[str, Any], queries: tuple[tuple[str, str], ...]) -> list:
    """Local read time per format over ``queries``, on the slice dataset."""
    dataset = _slice(data)
    records = {
        (r["format"], r["scenario_key"]): r
        for r in data.get("read", [])
        if r["dataset"] == dataset and not r.get("unavailable")
    }
    return [
        (
            FORMAT_LABELS[fmt],
            FORMAT_FILL[fmt],
            [
                (
                    (records.get((fmt, key)) or {}).get("time_s"),
                    bool((records.get((fmt, key)) or {}).get("reused")),
                )
                for key, _ in queries
            ],
        )
        for fmt in FORMAT_FILL
        if any((fmt, key) in records for key, _ in queries)
    ]


def read_time(data: dict[str, Any], out: Path) -> list[Path]:
    """Local read time of the paper's five queries on the slice dataset."""
    series = _read_series(data, FORMAT_QUERIES)
    if not series:
        return []
    fig, ax = plt.subplots(figsize=(6.3, 2.5))
    _grouped(ax, [label for _, label in FORMAT_QUERIES], series, "Read time (s)", "read-all time")
    return _save(fig, "read_time", out)


def read_time_all(data: dict[str, Any], out: Path) -> list[Path]:
    """Local read time of all ten queries on the slice dataset."""
    series = _read_series(data, ALL_FORMAT_QUERIES)
    if not series:
        return []
    fig, ax = plt.subplots(figsize=(6.3, 2.7))
    _grouped(
        ax,
        [label for _, label in ALL_FORMAT_QUERIES],
        series,
        "Read time (s)",
        "read-all time",
        value_size=5,
    )
    ax.tick_params(axis="x", labelsize=6.5)
    return _save(fig, "read_time_all", out)


def _network_records(data: dict[str, Any]) -> dict[tuple[str, str], dict]:
    block = data.get("network") or {}
    if not block.get("measured") or not block.get("profiles"):
        return {}
    profile = block["profiles"][0]["name"]
    dataset = _slice(data)
    return {
        (r["format"], r["query"]): r
        for r in block["records"]
        if r["network_profile"] == profile and r["dataset"] == dataset and not r.get("unavailable")
    }


def _network(data: dict[str, Any], out: Path, field: str, scale: float, ylabel: str, name: str) -> list[Path]:
    records = _network_records(data)
    if not records:
        return []

    def cell(fmt: str, key: str) -> tuple[float | None, bool]:
        record = records.get((fmt, key))
        if record is None:
            return (None, False)
        if record.get(field) is None and record.get("derived"):
            # A whole-file reader was not timed on this query: its transfer is
            # the one of read all, which is what the hatched bar shows.
            whole = records.get((fmt, "full-read")) or {}
            value = whole.get(field)
            return (None if value is None else value / scale, True)
        value = record.get(field)
        return (None if value is None else value / scale, bool(record.get("derived")) and field == "time_s")

    series = [
        (FORMAT_LABELS[fmt], FORMAT_FILL[fmt], [cell(fmt, key) for key, _ in FORMAT_QUERIES])
        for fmt in FORMAT_FILL
        if any((fmt, key) in records for key, _ in FORMAT_QUERIES)
    ]
    fig, ax = plt.subplots(figsize=(6.3, 2.5))
    _grouped(ax, [label for _, label in FORMAT_QUERIES], series, ylabel, "read-all time, not timed")
    return _save(fig, name, out)


def network_time(data: dict[str, Any], out: Path) -> list[Path]:
    return _network(data, out, "time_s", 1.0, "Read time over the network (s)", "network_time")


def network_bytes(data: dict[str, Any], out: Path) -> list[Path]:
    return _network(data, out, "bytes_read", 1e6, "Bytes fetched (MB)", "network_bytes")


def network_all(data: dict[str, Any], out: Path) -> list[Path]:
    """Time, bytes and requests of all ten queries over the simulated network.

    A whole-file reader was not timed on the queries it answers by fetching the
    file; its bars repeat read all in the three panels and are hatched.
    """
    records = _network_records(data)
    if not records:
        return []
    panels = (
        ("time_s", 1.0, "Read time (s)", _value),
        ("bytes_read", 1e6, "Bytes fetched (MB)", _value),
        ("http_requests", 1.0, "HTTP requests", lambda value: f"{value:,.0f}"),
    )
    formats = [f for f in FORMAT_FILL if any((f, key) in records for key, _ in ALL_FORMAT_QUERIES)]

    def cell(fmt: str, key: str, field: str, scale: float) -> tuple[float | None, bool]:
        record = records.get((fmt, key)) or {}
        derived = bool(record.get("derived"))
        source = (records.get((fmt, "full-read")) or {}) if derived else record
        value = source.get(field)
        return (None if value is None else value / scale, derived)

    fig, axes = plt.subplots(
        len(panels), 1, figsize=(6.3, 6.0), sharex=True, gridspec_kw={"hspace": 0.08}
    )
    for index, (ax, (field, scale, ylabel, number)) in enumerate(zip(axes, panels)):
        series = [
            (
                FORMAT_LABELS[fmt],
                FORMAT_FILL[fmt],
                [cell(fmt, key, field, scale) for key, _ in ALL_FORMAT_QUERIES],
            )
            for fmt in formats
        ]
        _grouped(
            ax,
            [label for _, label in ALL_FORMAT_QUERIES],
            series,
            ylabel,
            "read-all value, not timed",
            value_size=5,
            number=number,
            legend=index == 0,
        )
        ax.tick_params(axis="x", labelsize=6.5)
    axes[-1].set_ylim(bottom=0.5)  # one request is a bar, not the axis
    fig.align_ylabels(axes)
    return _save(fig, "network_all", out)


def db_storage(data: dict[str, Any], out: Path) -> list[Path]:
    """Storage per system: the data and, stacked on it, the indexes."""
    sizes = {s["format"]: s for s in (data.get("databases") or {}).get("sizes", [])}
    systems = [s for s in DATABASE_FILL if s in sizes]
    if not systems:
        return []
    fig, ax = plt.subplots(figsize=(3.1, 1.5))
    positions = range(len(systems))
    base = [sizes[s]["no_index_bytes"] / 1e9 for s in systems]
    index = [sizes[s]["index_bytes"] / 1e9 for s in systems]
    fills = [DATABASE_FILL[s] for s in systems]
    ax.barh(positions, base, color=fills, edgecolor=INK, linewidth=0.4, zorder=2)
    ax.barh(positions, index, left=base, color="white", edgecolor=INK, linewidth=0.4, hatch="////", zorder=2)
    for position, total in zip(positions, (b + i for b, i in zip(base, index))):
        ax.text(total, position, f" {total:.1f}" if total >= 1 else f" {total:.2f}", va="center", fontsize=7.5)
    ax.set_yticks(positions, [DATABASE_LABELS[s] for s in systems])
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Storage (GB)")
    ax.set_xlim(0, max(b + i for b, i in zip(base, index)) * 1.15)
    ax.xaxis.grid(True, color=RULE, linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    ax.legend(
        handles=[
            Patch(facecolor="#9E9E9E", edgecolor=INK, linewidth=0.4, label="data"),
            Patch(facecolor="white", edgecolor=INK, linewidth=0.4, hatch="////", label="indexes"),
        ],
        loc="lower right",
        frameon=False,
        handlelength=1.2,
    )
    return _save(fig, "db_storage", out)


def db_query_time(data: dict[str, Any], out: Path) -> list[Path]:
    """Query time per system on one thread; the parallel run is not drawn."""
    block = data.get("databases") or {}
    records = {
        (r["format"], r["scenario"]): r
        for r in block.get("records", [])
        # "ok-deviation" is a measured query whose result counts differ slightly
        # between the systems; the manuscript states that beside the figure.
        if r.get("tier") == "read"
        and r.get("threads") == "single"
        and str(r.get("status", "")).startswith("ok")
    }
    systems = [s for s in DATABASE_FILL if any(key[0] == s for key in records)]
    if not systems:
        return []
    target = (block.get("params") or {}).get("lod_query_target")
    queries = [
        (key, f"LoD {target}\ngeometry" if key == "lod-query" and target else label)
        for key, label in DATABASE_QUERIES
        if any((s, key) in records for s in systems)
    ]
    series = [
        (
            DATABASE_LABELS[s],
            DATABASE_FILL[s],
            [((records.get((s, key)) or {}).get("time_s"), False) for key, _ in queries],
        )
        for s in systems
    ]
    fig, ax = plt.subplots(figsize=(6.3, 2.5))
    _grouped(ax, [label for _, label in queries], series, "Query time (s)", None)
    ax.tick_params(axis="x", labelsize=6.5)
    return _save(fig, "db_query_time", out)


def render(data: dict[str, Any], out: Path) -> list[Path]:
    """Every manuscript chart the data can support."""
    with plt.rc_context(RC):
        return (
            read_time(data, out)
            + read_time_all(data, out)
            + network_time(data, out)
            + network_bytes(data, out)
            + network_all(data, out)
            + db_storage(data, out)
            + db_query_time(data, out)
        )
