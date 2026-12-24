"""Parameters for a locator's geocoding endpoints, checked before any request."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from numbers import Real
from typing import Any, Literal, get_args

from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError, ServiceError
from archibald.models._literals import (
    LocationType,
    PreferredLabel,
    ScreenRule,
    validate_literal_values,
)
from archibald.serializers._addresses import clean_text, normalize_address
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS
from archibald.serializers._geometry import (
    convert_sr,
    envelope_to_esri,
    geometry_from_esri,
    geometry_to_esri,
    parse_geometry,
    sr_param,
)


@dataclass(frozen=True, kw_only=True)
class LocatorSearchParams:
    """Options that suggest and findAddressCandidates share.

    None leaves an attribute out. Construction turns *category* into a tuple of
    stripped names, and both geometries into ESRI JSON dicts that carry their
    spatial reference.

    Attributes:
        location: Point to prefer results near, as shapely or as ESRI JSON (a
            dict or str, or ``"x,y"``).
        search_extent: Area to limit results to, as shapely or as ESRI JSON (a
            dict or str, or ``"xmin,ymin,xmax,ymax"``). Its bounding box is
            used.
        in_sr: WKID or WKT of each geometry that doesn't carry its own spatial
            reference. Shapely geometries never do.
        category: Place or address types to limit results to, in any case. The
            operation checks them against the locator's.
        country_code: Country to limit results to.
    """

    location: BaseGeometry | dict | str | None = None
    search_extent: BaseGeometry | dict | str | None = None
    in_sr: int | str | None = None
    category: str | Sequence[str] | None = None
    country_code: str | None = None

    def __post_init__(self) -> None:
        """Normalize and validate the shared attributes.

        Raises:
            InvalidParameterError: If location is not a point, or is empty.
            InvalidParameterError: If search_extent is not a geometry, or its
                bounding box has no area.
            InvalidParameterError: If a geometry has no spatial reference and
                in_sr isn't given, or in_sr is given and no geometry needs it.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If category is empty or has a blank value.
        """
        object.__setattr__(self, "category", self._resolve_category())
        self._resolve_geometries()

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _read_geometry(
        name: str, value: BaseGeometry | dict | str
    ) -> tuple[BaseGeometry, int | str | None]:
        """Return a geometry as shapely, with the spatial reference it carries.

        Args:
            name: The argument name, quoted in errors.
            value: The geometry, as shapely or ESRI JSON.

        Returns:
            The shapely geometry, and its WKID or WKT, or None without one.

        Raises:
            InvalidParameterError: If value can't be read as a geometry, or is
                empty.
        """
        parsed = parse_geometry(value)
        sr = None
        if isinstance(parsed, dict):
            try:
                geom = geometry_from_esri(parsed)
            except ServiceError as exc:
                raise InvalidParameterError(f"Invalid {name}: {exc.message}") from exc
            esri_sr = parsed.get("spatialReference")
            if esri_sr is not None and not isinstance(esri_sr, dict):
                raise InvalidParameterError(
                    f"Invalid {name}: spatialReference must be a dict such as "
                    f"{{'wkid': 4326}}, got {esri_sr!r}."
                )
            sr = convert_sr(esri_sr, direction="from_esri")
        elif isinstance(parsed, BaseGeometry):
            geom = parsed
        else:
            raise InvalidParameterError(
                f"{name} must be a shapely geometry or ESRI JSON, got {value!r}."
            )
        if geom is None or geom.is_empty:
            raise InvalidParameterError(f"{name} must not be empty.")
        return geom, sr

    def _resolve_category(self) -> tuple[str, ...] | None:
        """Return category as a tuple of stripped names; None for None.

        Raises:
            InvalidParameterError: If it is empty or has a blank value.
        """
        if self.category is None:
            return None
        values = (
            (self.category,) if isinstance(self.category, str) else tuple(self.category)
        )
        if not values or not all(isinstance(v, str) and v.strip() for v in values):
            raise InvalidParameterError(
                "category must be one or more names that aren't blank, or None to "
                f"leave it out; got {self.category!r}."
            )
        return tuple(v.strip() for v in values)

    def _resolve_geometries(self) -> None:
        """Turn location and search_extent into ESRI JSON with a spatial reference.

        Raises:
            InvalidParameterError: If either geometry is the wrong shape, or
                in_sr is missing, not needed or invalid.
        """
        in_sr_used = False
        for name in ("location", "search_extent"):
            value = getattr(self, name)
            if value is None:
                continue
            geom, sr = self._read_geometry(name, value)
            if sr is None:
                if self.in_sr is None:
                    raise InvalidParameterError(
                        f"{name} has no spatial reference; pass in_sr."
                    )
                sr = self.in_sr
                in_sr_used = True
            if name == "location":
                if geom.geom_type != "Point":
                    raise InvalidParameterError(
                        f"location must be a point, got a {geom.geom_type}."
                    )
                resolved = geometry_to_esri(geom, sr)
            else:
                if not geom.envelope.area:
                    raise InvalidParameterError(
                        "search_extent must cover an area; the bounding box of "
                        f"this {geom.geom_type} has none."
                    )
                resolved = envelope_to_esri(geom, sr)
            object.__setattr__(self, name, resolved)

        if self.in_sr is not None and not in_sr_used:
            raise InvalidParameterError(
                "in_sr has no effect: it needs a location or search_extent that "
                "doesn't carry its own spatial reference."
            )

    @staticmethod
    def _validate_count(name: str, value: int | None) -> None:
        """Check that a maximum is None, or an int of 1 or more.

        Args:
            name: The argument name, quoted in the error.
            value: The value to check.

        Raises:
            InvalidParameterError: If it is anything else.
        """
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 1
        ):
            raise InvalidParameterError(
                f"{name} must be an int of 1 or more, got {value!r}."
            )

    @staticmethod
    def _validate_labels(
        name: str, values: str | Sequence[str] | None, literal_type: Any
    ) -> None:
        """Check preferred labels, pointing ESRI's names to the simple ones.

        Args:
            name: The argument name, quoted in errors.
            values: One label, several, or None.
            literal_type: The ``Literal`` type whose arguments are allowed.

        Raises:
            InvalidParameterError: If a label is an ESRI name rather than its
                simple name, or is unknown.
        """
        given = (values,) if isinstance(values, str) else values or ()
        for simple in get_args(literal_type):
            if ESRI_PREFERRED_LABELS[simple] in given:
                raise InvalidParameterError(
                    f"{name} takes simple names; did you mean {simple!r} instead of "
                    f"{ESRI_PREFERRED_LABELS[simple]!r}?"
                )
        validate_literal_values(values, literal_type, name)


@dataclass(frozen=True, kw_only=True)
class CandidatesParams(LocatorSearchParams):
    """What to ask a locator's findAddressCandidates endpoint for.

    Adds the endpoint's own options to the shared ones, validated before any
    request. ``CandidatesOperation`` checks address and output field names
    against the locator's. Construction normalizes *address* with
    ``normalize_address``, *out_sr* into the form it is sent in, *out_fields*
    and *preferred_label_values* into tuples, and *screen* into a frozenset.

    Attributes:
        address: A one-line address, or a mapping of the locator's address
            fields to values.
        magic_key: A suggestion's key, sent with its text as *address*.
        max_locations: The most candidates to return, 1 or more. Locators have
            their own upper limit.
        min_score: The lowest score to keep, from 0 to 100. Applied to the
            response.
        out_fields: Names of the attributes to return. None or ``"*"`` is all.
        out_sr: WKID or WKT to return locations in.
        location_type: Where to place matches.
        preferred_label_values: Which city name and which street name to prefer
            in the matched addresses, at most one of each.
        match_out_of_range: Whether to match house numbers just past a
            street's known range.
        lang_code: Language to return addresses in.
        screen: Rules that hold the address back; None for no rules.
    """

    address: str | Mapping
    magic_key: str | None = None
    max_locations: int | None = None
    min_score: float | None = None
    out_fields: str | Sequence[str] | None = None
    out_sr: int | str | None = None
    location_type: LocationType | None = None
    preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None
    match_out_of_range: bool | None = None
    lang_code: str | None = None
    screen: Collection[ScreenRule] | None = ("empty",)

    def __post_init__(self) -> None:
        """Normalize and validate every attribute, the shared ones last.

        Raises:
            InvalidParameterError: If address is not a str or a mapping, or
                has a field value that is not a str, a number, None or NaN.
            InvalidParameterError: If magic_key is blank, or is given with a
                mapping.
            InvalidParameterError: If max_locations is not an int, or is below
                1.
            InvalidParameterError: If min_score is not a number from 0 to 100.
            InvalidParameterError: If out_sr is not a WKID or WKT string.
            InvalidParameterError: If location_type or screen has an unknown
                value.
            InvalidParameterError: If preferred_label_values has an ESRI name
                rather than its simple name, an unknown value, or two city or
                two street names.
            InvalidParameterError: If a shared option is invalid; see
                ``LocatorSearchParams``.
        """
        object.__setattr__(self, "address", normalize_address(self.address))
        self._validate_magic_key()
        self._validate_count("max_locations", self.max_locations)
        if self.min_score is not None and (
            isinstance(self.min_score, bool)
            or not isinstance(self.min_score, Real)
            or not 0 <= self.min_score <= 100
        ):
            raise InvalidParameterError(
                f"min_score must be a number from 0 to 100, got {self.min_score!r}."
            )
        object.__setattr__(self, "out_fields", self._resolve_out_fields())
        if self.out_sr is not None:
            object.__setattr__(self, "out_sr", sr_param(self.out_sr))
        validate_literal_values(self.location_type, LocationType, "location_type")
        object.__setattr__(self, "preferred_label_values", self._resolve_labels())
        rules = validate_literal_values(self.screen, ScreenRule, "screen")
        object.__setattr__(self, "screen", frozenset(rules or ()))
        super().__post_init__()

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _resolve_labels(self) -> tuple[str, ...] | None:
        """Return preferred_label_values as a tuple; None when there are none.

        Raises:
            InvalidParameterError: If a value is invalid, or two are both city
                names or both street names.
        """
        self._validate_labels(
            "preferred_label_values", self.preferred_label_values, PreferredLabel
        )
        values = self.preferred_label_values
        labels = (values,) if isinstance(values, str) else tuple(values or ())
        for kind in ("city", "street"):
            same_kind = [label for label in labels if label.endswith(kind)]
            if len(same_kind) > 1:
                raise InvalidParameterError(
                    f"preferred_label_values takes one {kind} name, got "
                    f"{', '.join(map(repr, same_kind))}."
                )
        return labels or None

    def _resolve_out_fields(self) -> tuple[str, ...] | None:
        """Return out_fields as a tuple of stripped names; None for all."""
        if self.out_fields is None or self.out_fields == "*":
            return None
        joined = (
            self.out_fields
            if isinstance(self.out_fields, str)
            else ",".join(self.out_fields)
        )
        return tuple(name.strip() for name in joined.split(","))

    def _validate_magic_key(self) -> None:
        """Check that magic_key isn't blank and comes with a one-line address.

        Raises:
            InvalidParameterError: If either isn't so.
        """
        if self.magic_key is None:
            return
        if not isinstance(self.magic_key, str) or not self.magic_key.strip():
            raise InvalidParameterError(
                f"magic_key must be a str that isn't blank, got {self.magic_key!r}."
            )
        if not isinstance(self.address, str):
            raise InvalidParameterError(
                "magic_key needs a one-line address: pass the suggestion's text."
            )


@dataclass(frozen=True, kw_only=True)
class SuggestParams(LocatorSearchParams):
    """What to ask a locator's suggest endpoint for, validated before any request.

    Adds suggest's own options to the shared ones. Construction cleans *text*
    with ``clean_text``.

    Attributes:
        text: The text typed so far.
        max_suggestions: The most suggestions to return, 1 or more. Locators
            have their own upper limit.
        preferred_label_value: Which city name to prefer in the suggestions.
    """

    text: str
    max_suggestions: int | None = None
    preferred_label_value: Literal["local_city", "postal_city"] | None = None

    def __post_init__(self) -> None:
        """Normalize and validate every attribute, the shared ones last.

        Raises:
            InvalidParameterError: If text is not a str, or is blank.
            InvalidParameterError: If max_suggestions is not an int, or is
                below 1.
            InvalidParameterError: If preferred_label_value is an ESRI name
                rather than its simple name, or is unknown.
            InvalidParameterError: If a shared option is invalid; see
                ``LocatorSearchParams``.
        """
        text = clean_text(self.text) if isinstance(self.text, str) else ""
        if not text:
            raise InvalidParameterError(
                f"text must be a str that isn't blank, got {self.text!r}."
            )
        object.__setattr__(self, "text", text)

        self._validate_count("max_suggestions", self.max_suggestions)
        self._validate_labels(
            "preferred_label_value",
            self.preferred_label_value,
            Literal["local_city", "postal_city"],
        )
        super().__post_init__()
