"""LocatorInfo: one locator that a portal lists."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self

from archibald.exceptions import ServiceError


@dataclass(frozen=True)
class LocatorInfo:
    """A locator that a portal lists for its users to geocode with.

    Attributes:
        name: The name the portal shows. The same locator can have a
            different one on another portal.
        url: The locator's URL, for ``GeocodeService.from_url()``.
        item_id: The id of the locator's portal item; None when the portal
            doesn't give one, as ArcGIS Online doesn't.
    """

    name: str
    url: str
    item_id: str | None

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, entry: dict) -> Self:
        """Parse one entry of ``helperServices.geocode`` in ``portals/self``.

        Args:
            entry: The entry's JSON.

        Returns:
            The locator.

        Raises:
            ServiceError: If the JSON lacks a required key (code ``-1``; the
                JSON is in ``raw_response``).
        """
        missing = sorted({"name", "url"} - entry.keys())
        if missing:
            raise ServiceError(
                code=-1,
                message=f"Locator JSON is missing required keys {missing}.",
                raw_response=entry,
            )
        return cls(
            name=entry["name"], url=entry["url"], item_id=entry.get("itemId") or None
        )
