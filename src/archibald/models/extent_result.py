"""ExtentResult: bounding box and count from an extent query."""

from __future__ import annotations

from dataclasses import dataclass

import shapely
from shapely.geometry import Polygon


@dataclass(frozen=True)
class ExtentResult:
    """Bounding box of the features a filter matches, with their count.

    On ArcGIS Enterprise, ``count`` counts only features **with geometry**,
    so it can be less than ``count()`` on a layer with null geometries;
    ArcGIS Online counts every match. When nothing matches, the bounds are
    None and ``count`` is 0.
    """

    xmin: float | None
    ymin: float | None
    xmax: float | None
    ymax: float | None
    crs: int | str | None
    count: int

    def to_shapely(self) -> Polygon:
        """Return the extent as a shapely polygon.

        Returns:
            The bounding box as a rectangle, or an empty ``Polygon`` when the
            extent is empty. The polygon carries no CRS; see ``crs``.
        """
        xmin, ymin, xmax, ymax = self.xmin, self.ymin, self.xmax, self.ymax
        if xmin is None or ymin is None or xmax is None or ymax is None:
            return Polygon()
        return shapely.box(xmin, ymin, xmax, ymax)
