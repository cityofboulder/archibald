"""AddressCandidate: one possible match a locator found for an address."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self, cast

from shapely.geometry import Point

from archibald.models.located_item import LocatedItem
from archibald.serializers._geometry import geometry_from_esri


@dataclass(frozen=True)
class AddressCandidate(LocatedItem):
    """A place that may be the address searched for.

    Attributes:
        x: The location's x coordinate, in ``crs``; None without a location.
        y: The location's y coordinate, in ``crs``; None without a location.
        crs: WKID or WKT of ``x`` and ``y``, as the server reported it.
        address: The matched address, as the locator writes it.
        score: How well it matches, from 0 to 100. Streets and whole cities
            can score 100 too; ``address_type`` tells them apart.
        attributes: The requested fields and their values, named as the
            locator does. Coordinates in here, such as ``X``, ``Y`` and
            ``Xmin``, are always in the locator's own spatial reference,
            whatever ``out_sr`` was.
    """

    address: str
    score: float
    attributes: dict

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def address_type(self) -> str | None:
        """What kind of place matched, e.g. ``"PointAddress"``.

        The ``Addr_type`` attribute, or None when it wasn't requested or the
        locator doesn't have it.
        """
        return self.attributes.get("Addr_type")

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, entry: dict, crs: int | str | None) -> Self:
        """Parse one entry of a response's ``candidates``.

        Args:
            entry: The entry, ``{address, location, score, attributes}``.
            crs: WKID or WKT of the response's spatial reference.
        """
        point = cast("Point | None", geometry_from_esri(entry.get("location")))
        return cls(
            address=entry["address"],
            score=float(entry["score"]),
            x=None if point is None else point.x,
            y=None if point is None else point.y,
            crs=crs,
            attributes=entry.get("attributes") or {},
        )
