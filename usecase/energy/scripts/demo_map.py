"""Draw the figure of the workflow demonstration from the outputs of demo_3dbag.py.

Usage: uv run --no-dev --with matplotlib --with shapely python scripts/demo_map.py \
           GRID_PARQUET WINDOW_PARQUET FEATURES_PARQUET OUT_STEM

Panel (a) is the national grid: the median construction year of the buildings
in each cell of 1 km. Panel (b) is the Delft window: each building footprint,
coloured by the ratio of envelope area to volume computed from its LoD 2.2 solid.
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


def main() -> None:
    grid_path, window_path, features_path, out_stem = sys.argv[1:5]
    con = duckdb.connect()
    plt.rcParams.update({"font.size": 7, "font.family": "sans-serif"})
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(7.0, 3.9), gridspec_kw={"width_ratios": [1, 1.05]})

    cells = con.sql(
        f"SELECT cell_x, cell_y, median_year FROM '{grid_path}' "
        "WHERE median_year BETWEEN 1500 AND 2030").fetchnumpy()
    x0, y0 = cells["cell_x"].min(), cells["cell_y"].min()
    image = np.full((cells["cell_y"].max() - y0 + 1,
                     cells["cell_x"].max() - x0 + 1), np.nan)
    image[cells["cell_y"] - y0, cells["cell_x"] - x0] = cells["median_year"]
    shown = ax_a.imshow(
        image, origin="lower", cmap="viridis", vmin=1900, vmax=2020,
        extent=(x0, x0 + image.shape[1], y0, y0 + image.shape[0]),
        interpolation="nearest")
    ax_a.add_patch(Rectangle((WINDOW[0] / 1000 - 4, WINDOW[1] / 1000 - 4), 9, 9,
                             fill=False, edgecolor="#d62728", linewidth=1.0))
    ax_a.annotate("Delft", (WINDOW[0] / 1000 - 5, WINDOW[1] / 1000 + 0.5),
                  ha="right", va="center", color="#d62728")
    ax_a.set_aspect("equal")
    ax_a.set_axis_off()
    ax_a.set_title("(a) Median construction year per 1 km cell", loc="left")
    bar = fig.colorbar(shown, ax=ax_a, fraction=0.035, pad=0.02, extend="both")
    bar.outline.set_visible(False)

    rows = con.sql(f"""
        SELECT w.geometry_lod0_0, f.sv_ratio
        FROM '{window_path}' w LEFT JOIN '{features_path}' f
          ON f.building_id = w.id
        WHERE w.object_type = 'Building' AND w.geometry_lod0_0 IS NOT NULL
    """).fetchall()
    polygons, values = [], []
    for wkb, ratio in rows:
        geometry = from_wkb(bytes(wkb))
        parts = getattr(geometry, "geoms", [geometry])
        for part in parts:
            polygons.append(np.asarray(part.exterior.coords)[:, :2])
            values.append(np.nan if ratio is None else ratio)
    values = np.asarray(values)
    drawn = PolyCollection(polygons, array=np.ma.masked_invalid(values),
                           cmap="magma_r", linewidths=0)
    drawn.set_clim(0.2, 1.2)
    drawn.cmap.set_bad("#bbbbbb")
    ax_b.add_collection(drawn)
    ax_b.set_xlim(WINDOW[0] - 60, WINDOW[2] + 60)
    ax_b.set_ylim(WINDOW[1] - 60, WINDOW[3] + 60)
    ax_b.set_aspect("equal")
    ax_b.set_axis_off()
    ax_b.set_title("(b) Envelope area per volume (m²/m³), Delft", loc="left")
    ax_b.plot([WINDOW[0], WINDOW[0] + 200], [WINDOW[1] - 40] * 2, color="black",
              linewidth=1.0)
    ax_b.text(WINDOW[0] + 100, WINDOW[1] - 50, "200 m", ha="center", va="top")
    bar = fig.colorbar(drawn, ax=ax_b, fraction=0.035, pad=0.02, extend="both")
    bar.outline.set_visible(False)

    fig.tight_layout()
    fig.savefig(out_stem + ".png", dpi=300)
    fig.savefig(out_stem + ".svg")


if __name__ == "__main__":
    main()
