"""ReverseGeocodeItem: the address a locator found for one input point."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Self, cast

from shapely.geometry import Point

from archibald.models._literals import ReverseGeocodeStatus
from archibald.models.located_item import LocatedItem
from archibald.serializers._geometry import convert_sr, geometry_from_esri


@dataclass(frozen=True)
class ReverseGeocodeItem(LocatedItem):
    """The address at or near one input point, or why there is none.

    ``x`` and ``y`` are where the address is, not the input point.

    Attributes:
        x: The location's x coordinate, in ``crs``; None without a location.
        y: The location's y coordinate, in ``crs``; None without a location.
        crs: WKID or WKT of ``x`` and ``y``, as the server reported it.
        position: Row position of the point in the input, from 0.
        status: ``"matched"``; ``"unmatched"`` when the locator found no
            address near the point; ``"screened"`` when the point was missing,
            so nothing was sent; or ``"failed"`` when its request did.
        address: The address found, as the locator writes it; None without a
            match.
        attributes: The requested fields and their values, named as the
            locator does. Coordinates in here, such as ``X`` and ``Y``, are
            always in the locator's own spatial reference, whatever
            ``out_sr`` was.
        error: Error dict for the request, when ``"failed"``.
    """

    position: int
    status: ReverseGeocodeStatus
    address: str | None = None
    attributes: dict = field(default_factory=dict)
    error: dict | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def address_type(self) -> str | None:
        """What kind of place matched, e.g. ``"PointAddress"``.

        The ``Addr_type`` attribute, or None when it wasn't requested, the
        locator doesn't have it, or nothing matched.
        """
        return self.attributes.get("Addr_type") or None

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, data: dict, *, position: int) -> Self:
        """Parse a reverseGeocode response that found an address.

        Args:
            data: The response, ``{address, location}``. Its address must
                include ``Match_addr``.
            position: Row position of the point it answers.

        Returns:
            The ``"matched"`` item, with the response's ``address`` as its
            attributes.
        """
        location = data["location"]
        point = cast("Point | None", geometry_from_esri(location))
        return cls(
            x=None if point is None else point.x,
            y=None if point is None else point.y,
            crs=convert_sr(location.get("spatialReference"), direction="from_esri"),
            position=position,
            status="matched",
            address=data["address"]["Match_addr"],
            attributes=dict(data["address"]),
        )
