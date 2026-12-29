"""Option names and attribute matching for a locator's geocoding endpoints."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from archibald.exceptions import InvalidParameterError

ESRI_FEATURE_TYPES: dict[str, str] = {
    "distance_marker": "DistanceMarker",
    "locality": "Locality",
    "parcel": "Parcel",
    "poi": "POI",
    "point_address": "PointAddress",
    "postal": "Postal",
    "street_address": "StreetAddress",
    "street_intersection": "StreetInt",
    "street_name": "StreetName",
    "subaddress": "Subaddress",
}

ESRI_PREFERRED_LABELS: dict[str, str] = {
    "local_city": "localCity",
    "matched_city": "matchedCity",
    "postal_city": "postalCity",
    "matched_street": "matchedStreet",
    "primary_street": "primaryStreet",
}


def attribute_filter(
    records: Sequence[Mapping[str, object]], criteria: Mapping[str, object]
) -> Callable[[Mapping[str, object]], bool]:
    """Build a check for whether a match's attributes have the values wanted.

    Args:
        records: The attributes of every match, to look the names up in.
        criteria: One or more values to accept, by attribute name. Names
            ignore case and underscores, so ``st_name`` finds ``StName``.
            Values must match exactly, including case, except that None
            accepts a missing value, null or blank.

    Returns:
        A function that takes one match's attributes and returns whether they
        meet every criterion.

    Raises:
        InvalidParameterError: If no record has an attribute by a given name.
            Never raised when there are no records.
    """

    def simplify(name: str) -> str:
        """Return *name* without case and underscores."""
        return name.replace("_", "").lower()

    names = {simplify(name): name for record in records for name in record}
    unknown = [name for name in criteria if simplify(name) not in names]
    if records and unknown:
        raise InvalidParameterError(
            f"No match has the attribute(s) {', '.join(map(repr, unknown))}. "
            f"Available: {', '.join(names.values()) or 'none'}. Attributes left "
            "out of out_fields aren't returned."
        )

    def accepts(value: object, accepted: list) -> bool:
        """Whether *value* is one of those accepted, or is missing and None is."""
        missing = value is None or (isinstance(value, str) and not value.strip())
        return value in accepted or (missing and None in accepted)

    wanted = {
        names.get(simplify(name), name): list(value)
        if isinstance(value, (list, tuple, set, frozenset))
        else [value]
        for name, value in criteria.items()
    }
    return lambda attributes: all(
        name in attributes and accepts(attributes[name], values)
        for name, values in wanted.items()
    )
