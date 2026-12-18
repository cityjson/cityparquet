"""Draw the figure of the workflow demonstration from the outputs of `morphology`.

Usage: uv run --no-dev --extra plot python scripts/figure.py OUT_DIR OUT_STEM

Panel (a) is the country: the median hemisphericality of the buildings in each
cell of 1 km, from the attribute values. Panel (b) is the Amsterdam window:
each footprint coloured by the hemisphericality measured from its LoD 2.2
solid. Panel (c) is the cubeness of the buildings of Amsterdam by century of
construction, from the attribute values.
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

from morphology.indices import MIN_VOLUME_M3
from morphology.queries import AMSTERDAM

MIN_BUILDINGS_PER_CELL = 10
CENTURIES = [(None, 1700, "before 1700"), (1700, 1800, "1700 to 1799"),
             (1800, 1900, "1800 to 1899"), (1900, 2000, "1900 to 1999"),
             (2000, None, "from 2000")]


def main() -> None:
    out_dir, out_stem = sys.argv[1:3]
    con = duckdb.connect()
    national = f"'{out_dir}/national_indices.parquet'"
    plt.rcParams.update({"font.size": 7, "font.family": "sans-serif"})
    fig, (ax_a, ax_b, ax_c) = plt.subplots(
        1, 3, figsize=(7.2, 3.0), layout="constrained",
        gridspec_kw={"width_ratios": [0.86, 1, 0.8]})
    limits = (0.25, 0.55)

    cells = con.sql(f"""
        SELECT floor(x / 1000)::INTEGER AS cx, floor(y / 1000)::INTEGER AS cy,
               median(hemisphericality) AS h
        FROM {national} WHERE consistent GROUP BY ALL
        HAVING count(*) >= {MIN_BUILDINGS_PER_CELL}""").fetchnumpy()
    x0, y0 = cells["cx"].min(), cells["cy"].min()
    image = np.full((cells["cy"].max() - y0 + 1, cells["cx"].max() - x0 + 1), np.nan)
    image[cells["cy"] - y0, cells["cx"] - x0] = cells["h"]
    shown = ax_a.imshow(image, origin="lower", cmap="viridis", vmin=limits[0],
                        vmax=limits[1], interpolation="nearest",
                        extent=(x0, x0 + image.shape[1], y0, y0 + image.shape[0]))
    # The Amsterdam window, drawn larger than its 1 km so that it stays visible.
    wx, wy = AMSTERDAM[0] / 1000, AMSTERDAM[1] / 1000
    ax_a.add_patch(Rectangle((wx - 4, wy - 4), 9, 9, fill=False,
                             edgecolor="#d62728", linewidth=0.8))
    ax_a.text(wx + 7, wy + 6, "Amsterdam", color="#d62728", ha="left", va="bottom")
    ax_a.set_aspect("equal")
    ax_a.set_axis_off()
    ax_a.set_title("(a) Netherlands, median per 1 km cell", loc="left")

    rows = con.sql(f"""
        SELECT footprint_wkb, hemisphericality
        FROM '{out_dir}/window_indices.parquet'
        WHERE attr_volume_m3 >= {MIN_VOLUME_M3}""").fetchall()
    polygons, values = [], []
    for wkb, value in rows:
        shape = from_wkb(bytes(wkb))
        for part in getattr(shape, "geoms", [shape]):
            polygons.append(np.asarray(part.exterior.coords)[:, :2])
            values.append(np.nan if value is None else value)
    drawn = PolyCollection(polygons, array=np.ma.masked_invalid(values),
                           cmap="viridis", linewidths=0)
    drawn.set_clim(*limits)
    drawn.cmap.set_bad("#bbbbbb")
    ax_b.add_collection(drawn)
    ax_b.set_xlim(AMSTERDAM[0] - 60, AMSTERDAM[2] + 60)
    ax_b.set_ylim(AMSTERDAM[1] - 60, AMSTERDAM[3] + 60)
    ax_b.set_aspect("equal")
    ax_b.set_axis_off()
    ax_b.set_title("(b) Centre of Amsterdam, per building", loc="left")
    ax_b.plot([AMSTERDAM[0], AMSTERDAM[0] + 200], [AMSTERDAM[1] - 40] * 2,
              color="black", linewidth=1.0)
    ax_b.text(AMSTERDAM[0] + 100, AMSTERDAM[1] - 50, "200 m", ha="center", va="top")
    fig.colorbar(shown, ax=[ax_a, ax_b], orientation="horizontal", shrink=0.5,
                 aspect=40, pad=0.02, label="hemisphericality")

    boxes, labels = [], []
    for low, high, label in CENTURIES:
        where = " AND ".join(
            ([f"construction_year >= {low}"] if low else [])
            + ([f"construction_year < {high}"] if high else []))
        q = con.sql(f"""
            SELECT quantile_cont(cubeness, [0.05, 0.25, 0.5, 0.75, 0.95])
            FROM {national} WHERE consistent AND city = 'Amsterdam' AND {where}""").fetchall()[0]
        boxes.append({"whislo": q[0][0], "q1": q[0][1], "med": q[0][2],
                      "q3": q[0][3], "whishi": q[0][4], "fliers": []})
        labels.append(label)
    ax_c.bxp(boxes, showfliers=False, widths=0.6,
             medianprops={"color": "black"}, boxprops={"linewidth": 0.6},
             whiskerprops={"linewidth": 0.6}, capprops={"linewidth": 0.6})
    ax_c.set_xticklabels(labels, rotation=30, ha="right")
    ax_c.set_ylabel("cubeness")
    ax_c.spines[["top", "right"]].set_visible(False)
    ax_c.set_title("(c) Amsterdam, by construction year", loc="left")

    for suffix in ("png", "svg"):
        fig.savefig(f"{out_stem}.{suffix}", dpi=300, bbox_inches="tight")


if __name__ == "__main__":
    main()
