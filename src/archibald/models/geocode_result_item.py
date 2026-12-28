"""GeocodeResultItem: what a batch geocode found for one input row."""

from __future__ import annotations

from dataclasses import dataclass, field

from archibald.models._literals import GeocodeStatus, ScreenRule
from archibald.models.located_item import LocatedItem


@dataclass(frozen=True)
class GeocodeResultItem(LocatedItem):
    """The best match for one input address, or why there is none.

    Attributes:
        position: Row position of the address in the input, from 0.
        status: ``"matched"``; ``"tied"`` when other places score the same;
            ``"low_score"`` for a match under ``min_score``; ``"unmatched"``
            when the locator found nothing; ``"screened"`` when a rule held
            the address back; or ``"failed"`` when its request did.
        address: The matched address, as the locator writes it; None without
            a match.
        score: How well it matches, from 0 to 100; None without a match.
        attributes: The requested fields and their values, named as the
            locator does. Coordinates in here, such as ``X`` and ``Y``, are
            always in the locator's own spatial reference, whatever
            ``out_sr`` was.
        screen_rule: The rule that held the address back, when ``"screened"``.
        screen_reason: Why the rule applies, when ``"screened"``.
        error: Error dict for the request, when ``"failed"``.
    """

    position: int
    status: GeocodeStatus
    address: str | None = None
    score: float | None = None
    attributes: dict = field(default_factory=dict)
    screen_rule: ScreenRule | None = None
    screen_reason: str | None = None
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
