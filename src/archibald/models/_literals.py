"""Named ``Literal`` types shared across archibald, and their runtime validation.

A ``Literal`` lives here once it has a name and is used or exported in more
than one place; one-off parameter ``Literal``s stay inline.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal, get_args

from archibald.exceptions import InvalidParameterError

DistanceUnit = Literal[
    "feet",
    "kilometers",
    "meters",
    "miles",
    "nautical_miles",
    "us_nautical_miles",
]
"""Unit of a query geometry's buffer distance."""

EditKind = Literal["adds", "updates", "deletes"]
"""Kind of edit an applyEdits result item belongs to."""

EditStatus = Literal["succeeded", "failed", "unknown"]
"""Outcome of a single edit, derived from ``success`` and ``error``."""

GeocodeStatus = Literal[
    "matched",
    "tied",
    "low_score",
    "unmatched",
    "screened",
    "failed",
]
"""Outcome of geocoding one address in a batch."""

GroupRole = Literal["admin", "member", "other"]
"""A caller's role in a portal group; ``other`` means not a member."""

LocationType = Literal["rooftop", "street"]
"""Where a match is placed: on the building, or on the street beside it."""

LocatorFeatureType = Literal[
    "distance_marker",
    "locality",
    "parcel",
    "poi",
    "point_address",
    "postal",
    "street_address",
    "street_intersection",
    "street_name",
    "subaddress",
]
"""Kind of place a reverse geocode can look for."""

PreferredLabel = Literal[
    "local_city",
    "matched_city",
    "postal_city",
    "matched_street",
    "primary_street",
]
"""Which city or street name a locator prefers in the addresses it returns."""

ReverseGeocodeStatus = Literal["matched", "unmatched", "screened", "failed"]
"""Outcome of looking up the address at one point."""

ScreenRule = Literal["empty", "po_box", "numeric_only", "alpha_only"]
"""Rule that holds an address back before it is sent to a locator."""

SpatialRel = Literal[
    "contains",
    "crosses",
    "disjoint",
    "envelope_intersects",
    "index_intersects",
    "intersects",
    "overlaps",
    "relation",
    "touches",
    "within",
]
"""Spatial relationship between a query geometry and each layer feature."""

StatisticType = Literal[
    "avg",
    "count",
    "max",
    "mean",
    "median",
    "min",
    "percentile_continuous",
    "percentile_discrete",
    "stddev",
    "sum",
    "var",
]
"""Statistic computed over a field by a statistics query.

``mean`` is an alias for ``avg``; ``median`` is an alias for
``percentile_discrete`` at 0.5.
"""


def validate_literal_values(
    values: str | Iterable[str] | None, literal_type: Any, name: str
) -> set[str] | None:
    """Validate an argument against a ``Literal`` type and return its values as a set.

    Type checkers already reject invalid literals; this catches them at
    runtime for callers who pass untyped strings.

    Args:
        values: One value (e.g. ``"adds"``), an iterable of values, or None.
        literal_type: The ``Literal`` type whose arguments are the valid values.
        name: The argument name (e.g. ``"kinds"``), quoted in the error.

    Returns:
        The values as a set, or None when ``values`` is None.

    Raises:
        InvalidParameterError: If any value is not one of the ``Literal``'s
            arguments. The message lists every invalid value and every valid
            one.
    """
    if values is None:
        return None
    allowed = get_args(literal_type)
    items = {values} if isinstance(values, str) else set(values)
    invalid = sorted(str(v) for v in items - set(allowed))
    if invalid:
        raise InvalidParameterError(
            f"Invalid {name}: {', '.join(invalid)}. "
            f"Expected one of: {', '.join(allowed)}."
        )
    return items
