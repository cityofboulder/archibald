"""LocatedItem: base for result items that can have a point location."""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Point

from archibald.exceptions import MissingGeometryError


@dataclass(frozen=True)
class LocatedItem:
    """A result item with a point location, or none.

    Attributes:
        x: The location's x coordinate, in ``crs``; None without a location.
        y: The location's y coordinate, in ``crs``; None without a location.
        crs: WKID or WKT of ``x`` and ``y``, as the server reported it.
    """

    x: float | None
    y: float | None
    crs: int | str | None

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def to_shapely(self) -> Point:
        """Return the location as a shapely point.

        Returns:
            The point. It carries no CRS; see ``crs``.

        Raises:
            MissingGeometryError: If the item has no location.
        """
        if self.x is None or self.y is None:
            raise MissingGeometryError(
                f"{type(self).__name__} has no location to convert."
            )
        return Point(self.x, self.y)
