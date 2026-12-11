"""The two size-independent 3D shape indices that need only volume and area.

Definitions follow Labetski et al. (2023), "3D building metrics for urban
morphology", as implemented in tudelft3d/3d-building-metrics:

- hemisphericality compares the volume of a building with the volume of the
  hemisphere whose dome has the same area (1 for a dome measured without its
  base, so a building measured with its ground surface stays below 1);
- cubeness compares the surface area of a building with the surface area of
  the cube of equal volume (1 for a cube).
"""
from __future__ import annotations

import math

# The same expressions for a query; they expect columns volume_m3 and area_m2.
HEMISPHERICALITY_SQL = (
    "CASE WHEN volume_m3 > 0 AND area_m2 > 0 "
    "THEN 3 * sqrt(2) * sqrt(pi()) * volume_m3 / pow(area_m2, 1.5) END"
)
CUBENESS_SQL = (
    "CASE WHEN volume_m3 > 0 AND area_m2 > 0 "
    "THEN 6 * pow(volume_m3, 2.0 / 3.0) / area_m2 END"
)

# No closed solid is more compact than a sphere, whose hemisphericality is
# sqrt(2) / 2. A larger value means that the volume and the area given for a
# building do not belong to one solid.
MAX_HEMISPHERICALITY = math.sqrt(2) / 2

# Labetski et al. exclude volumes below that of a one-car garage.
MIN_VOLUME_M3 = 40.0


def _measurable(volume: float | None, area: float | None) -> bool:
    return volume is not None and area is not None and volume > 0 and area > 0


def hemisphericality(volume: float | None, area: float | None) -> float | None:
    if not _measurable(volume, area):
        return None
    return 3 * math.sqrt(2) * math.sqrt(math.pi) * volume / math.pow(area, 1.5)


def cubeness(volume: float | None, area: float | None) -> float | None:
    if not _measurable(volume, area):
        return None
    return 6 * math.pow(volume, 2 / 3) / area
