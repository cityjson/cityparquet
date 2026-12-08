"""Draw the figure of the workflow demonstration from the outputs of demo_3dbag.py.

Usage: uv run --no-dev --with matplotlib --with shapely python scripts/demo_map.py \
           GRID_PARQUET WINDOW_PARQUET FEATURES_PARQUET OUT_STEM

Panel (a) is the national grid: the median construction year of the buildings
in each cell of 1 km. Panels (b) and (c) are the Delft window: each building
footprint, coloured by its construction year and by the ratio of envelope area
to volume computed from its LoD 2.2 solid.
"""
from __future__ import annotations

import sys

import duckdb
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Rectangle
from shapely import from_wkb

WINDOW = (84000, 446000, 85000, 447000)


def draw_window(ax, polygons, values, cmap, limits, title):
    drawn = PolyCollection(polygons, array=np.ma.masked_invalid(values),
                           cmap=cmap, linewidths=0)
    drawn.set_clim(*limits)
    drawn.cmap.set_bad("#bbbbbb")
    ax.add_collection(drawn)
    ax.set_xlim(WINDOW[0] - 60, WINDOW[2] + 60)
    ax.set_ylim(WINDOW[1] - 60, WINDOW[3] + 60)
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title(title, loc="left")
    ax.plot([WINDOW[0], WINDOW[0] + 200], [WINDOW[1] - 40] * 2, color="black",
            linewidth=1.0)
    ax.text(WINDOW[0] + 100, WINDOW[1] - 50, "200 m", ha="center", va="top")
    return drawn


def main() -> None:
    grid_path, window_path, features_path, out_stem = sys.argv[1:5]
    con = duckdb.connect()
    plt.rcParams.update({"font.size": 7, "font.family": "sans-serif"})
    fig, (ax_a, ax_b, ax_c) = plt.subplots(
        1, 3, figsize=(7.2, 3.0), layout="constrained",
        gridspec_kw={"width_ratios": [0.86, 1, 1]})

    cells = con.sql(
        f"SELECT cell_x, cell_y, median_year FROM '{grid_path}' "
        "WHERE median_year BETWEEN 1500 AND 2030").fetchnumpy()
    x0, y0 = cells["cell_x"].min(), cells["cell_y"].min()
    image = np.full((cells["cell_y"].max() - y0 + 1,
                     cells["cell_x"].max() - x0 + 1), np.nan)
    image[cells["cell_y"] - y0, cells["cell_x"] - x0] = cells["median_year"]
    ax_a.imshow(
        image, origin="lower", cmap="viridis", vmin=1900, vmax=2020,
        extent=(x0, x0 + image.shape[1], y0, y0 + image.shape[0]),
        interpolation="nearest")
    ax_a.add_patch(Rectangle((WINDOW[0] / 1000 - 4, WINDOW[1] / 1000 - 4), 9, 9,
                             fill=False, edgecolor="#d62728", linewidth=1.0))
    ax_a.annotate("Delft", (WINDOW[0] / 1000 - 10, WINDOW[1] / 1000 + 0.5),
                  ha="right", va="center", color="#d62728")
    ax_a.set_aspect("equal")
    ax_a.set_axis_off()
    ax_a.set_title("(a) Median construction year,\ncells of 1 km", loc="left")

    rows = con.sql(f"""
        SELECT w.geometry_lod0_0, w.oorspronkelijkbouwjaar, f.sv_ratio
        FROM '{window_path}' w LEFT JOIN '{features_path}' f
          ON f.building_id = w.id
        WHERE w.object_type = 'Building' AND w.geometry_lod0_0 IS NOT NULL
    """).fetchall()
    polygons, years, ratios = [], [], []
    for wkb, year, ratio in rows:
        geometry = from_wkb(bytes(wkb))
        for part in getattr(geometry, "geoms", [geometry]):
            polygons.append(np.asarray(part.exterior.coords)[:, :2])
            years.append(np.nan if year is None else year)
            ratios.append(np.nan if ratio is None else ratio)

    by_year = draw_window(ax_b, polygons, np.asarray(years, dtype=float),
                          "viridis", (1900, 2020),
                          "(b) Construction year,\nbuildings in Delft")
    bar = fig.colorbar(by_year, ax=[ax_a, ax_b], location="bottom",
                       fraction=0.04, pad=0.02, shrink=0.6, extend="both")
    bar.outline.set_visible(False)
    by_ratio = draw_window(ax_c, polygons, np.asarray(ratios, dtype=float),
                           "magma_r", (0.2, 1.2),
                           "(c) Envelope area per volume (m²/m³),\nbuildings in Delft")
    bar = fig.colorbar(by_ratio, ax=ax_c, location="bottom",
                       fraction=0.04, pad=0.02, shrink=0.8, extend="both")
    bar.outline.set_visible(False)

    fig.savefig(out_stem + ".png", dpi=300, bbox_inches="tight", pad_inches=0.05)
    fig.savefig(out_stem + ".svg", bbox_inches="tight", pad_inches=0.05)


if __name__ == "__main__":
    main()
