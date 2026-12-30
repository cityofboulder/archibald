"""Parameters for a locator's geocoding endpoints, checked before any request."""

from __future__ import annotations

import math
from collections.abc import Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from numbers import Real
from typing import Any, Literal, get_args

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import (
    LocationType,
    LocatorFeatureType,
    PreferredLabel,
    ScreenRule,
    validate_literal_values,
)
from archibald.serializers._addresses import clean_text, normalize_address
from archibald.serializers._geocode import ESRI_FEATURE_TYPES, ESRI_PREFERRED_LABELS
from archibald.serializers._geometry import (
    crs_to_sr,
    envelope_to_esri,
    geometry_to_esri,
    read_geometry,
    sr_param,
)


@dataclass(frozen=True, kw_only=True)
class CandidatesParams:
    """What to ask a locator's findAddressCandidates endpoint for.

    Validated before any request, except for what needs the locator's
    metadata: ``CandidatesOperation`` checks address fields, output fields and
    categories. None leaves an option out.

    Construction normalizes *address* with ``normalize_address``, *out_sr*
    into the form it is sent in, both geometries into ESRI JSON dicts that
    carry their spatial reference, *screen* into a frozenset, and the other
    options that take several values into tuples.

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
        location: Point to prefer candidates near, as shapely or as ESRI JSON
            (a dict or str, or ``"x,y"``).
        search_extent: Area to limit candidates to, as shapely or as ESRI JSON
            (a dict or str, or ``"xmin,ymin,xmax,ymax"``). Its bounding box is
            used.
        in_sr: WKID or WKT of each geometry that doesn't carry its own spatial
            reference. Shapely geometries never do.
        category: Place or address types to limit candidates to, in any case.
        country_code: Country to limit candidates to.
        location_type: Where to place matches.
        preferred_label_values: Which city name and which street name to prefer
            in the matched addresses, at most one of each.
        match_out_of_range: Whether to match house numbers just past a
            street's known range.
        lang_code: Language to return addresses in.
        for_storage: Whether to ask for results that may be stored.
        screen: Rules that hold the address back; None for no rules.
    """

    address: str | Mapping
    magic_key: str | None = None
    max_locations: int | None = None
    min_score: float | None = None
    out_fields: str | Sequence[str] | None = None
    out_sr: int | str | None = None
    location: BaseGeometry | dict | str | None = None
    search_extent: BaseGeometry | dict | str | None = None
    in_sr: int | str | None = None
    category: str | Sequence[str] | None = None
    country_code: str | None = None
    location_type: LocationType | None = None
    preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None
    match_out_of_range: bool | None = None
    lang_code: str | None = None
    for_storage: bool = False
    screen: Collection[ScreenRule] | None = ("empty",)

    def __post_init__(self) -> None:
        """Normalize and validate every attribute.

        Raises:
            InvalidParameterError: If address is not a str or a mapping, or
                has a field value that is not a str, a number, None or NaN.
            InvalidParameterError: If magic_key is blank, or is given with a
                mapping.
            InvalidParameterError: If any other option is invalid.
        """
        address = normalize_address(self.address)
        _validate_magic_key(self.magic_key, address)
        _validate_count("max_locations", self.max_locations)
        _validate_min_score(self.min_score)
        validate_literal_values(self.location_type, LocationType, "location_type")
        _validate_for_storage(self.for_storage)
        geometries = _resolve_geometries(
            {"location": self.location, "search_extent": self.search_extent},
            in_sr=self.in_sr,
        )
        resolved = {
            "address": address,
            "out_fields": _resolve_out_fields(self.out_fields),
            "out_sr": None if self.out_sr is None else sr_param(self.out_sr),
            "category": _resolve_category(self.category),
            "preferred_label_values": _resolve_labels(self.preferred_label_values),
            "screen": _resolve_screen(self.screen),
            **geometries,
        }
        for name, value in resolved.items():
            object.__setattr__(self, name, value)


@dataclass(frozen=True, kw_only=True)
class GeocodeParams:
    """What to ask a locator's geocodeAddresses endpoint for.

    Validated before any request, except for what needs the locator's
    metadata: ``GeocodeOperation`` checks address fields, output fields,
    categories and the largest batch size. None leaves an option out.

    Construction leaves *addresses* as given and sets *frame* and *normalized*
    from it. It normalizes *out_sr* into the form it is sent in, *search_extent* into an
    ESRI JSON dict that carries its spatial reference, *screen* into a
    frozenset, and the other options that take several values into tuples.

    Attributes:
        addresses: A list of one-line addresses, or of mappings of the
            locator's address fields to values; a Series of one-line
            addresses; or a DataFrame.
        address_column: The DataFrame column that holds one-line addresses.
        field_map: The DataFrame columns that hold parts of an address, mapped
            to the locator's address fields: ``{"zip": "Postal"}``.
        batch_size: How many addresses to send per request, 1 or more. None
            uses the locator's suggestion.
        dedupe: Whether to send repeated addresses only once.
        min_score: The lowest score to call a match, from 0 to 100. Applied to
            the response.
        out_fields: Names of the attributes to return. None or ``"*"`` is all.
        out_sr: WKID or WKT to return locations in.
        search_extent: Area to limit matches to, as shapely or as ESRI JSON (a
            dict or str, or ``"xmin,ymin,xmax,ymax"``). Its bounding box is
            used.
        in_sr: WKID or WKT of *search_extent*, when it doesn't carry its own
            spatial reference. Shapely geometries never do.
        category: Place or address types to limit matches to, in any case.
        country_code: Country to limit matches to.
        location_type: Where to place matches.
        preferred_label_values: Which city name and which street name to prefer
            in the matched addresses, at most one of each.
        match_out_of_range: Whether to match house numbers just past a
            street's known range.
        lang_code: Language to return addresses in.
        screen: Rules that hold an address back; None for no rules.
        frame: The input rows, with their values unchanged, for the result's
            ``to_frame()``. Set by construction.
        normalized: One address per input row, from ``normalize_address``;
            blank text for one that is missing. Set by construction.
    """

    addresses: Sequence[str | Mapping | None] | pd.Series | pd.DataFrame
    address_column: Hashable | None = None
    field_map: Mapping[Hashable, str] | None = None
    batch_size: int | None = None
    dedupe: bool = True
    min_score: float | None = None
    out_fields: str | Sequence[str] | None = None
    out_sr: int | str | None = None
    search_extent: BaseGeometry | dict | str | None = None
    in_sr: int | str | None = None
    category: str | Sequence[str] | None = None
    country_code: str | None = None
    location_type: LocationType | None = None
    preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None
    match_out_of_range: bool | None = None
    lang_code: str | None = None
    screen: Collection[ScreenRule] | None = ("empty",)
    frame: pd.DataFrame = field(init=False, repr=False)
    normalized: list[str | dict[str, str]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Normalize and validate every attribute.

        Raises:
            InvalidParameterError: If addresses, address_column or field_map
                is invalid.
            InvalidParameterError: If any other option is invalid.
        """
        frame, values = self._resolve_rows()
        _validate_count("batch_size", self.batch_size)
        _validate_min_score(self.min_score)
        validate_literal_values(self.location_type, LocationType, "location_type")
        geometries = _resolve_geometries(
            {"search_extent": self.search_extent}, in_sr=self.in_sr
        )
        resolved = {
            "frame": frame,
            "normalized": self._resolve_addresses(values),
            "out_fields": _resolve_out_fields(self.out_fields),
            "out_sr": None if self.out_sr is None else sr_param(self.out_sr),
            "category": _resolve_category(self.category),
            "preferred_label_values": _resolve_labels(self.preferred_label_values),
            "screen": _resolve_screen(self.screen),
            **geometries,
        }
        for name, value in resolved.items():
            object.__setattr__(self, name, value)

    def _read_columns(self, frame: pd.DataFrame) -> list:
        """Return each row's address from the columns that hold it.

        Args:
            frame: The DataFrame given as *addresses*.

        Returns:
            One address per row, not normalized: the value in
            *address_column*, or a mapping of *field_map*'s fields to values.

        Raises:
            InvalidParameterError: If not exactly one of address_column and
                field_map is given, or either is invalid.
        """
        if (self.address_column is None) == (self.field_map is None):
            raise InvalidParameterError(
                "A DataFrame needs either address_column for single line inputs or "
                "field_map for parsed inputs, and not both."
            )
        if self.field_map is None:
            columns = [self.address_column]
        else:
            columns = list(self.field_map)
            names = list(self.field_map.values())
            if not names or not all(isinstance(n, str) and n.strip() for n in names):
                raise InvalidParameterError(
                    "field_map must map one or more columns to address field names, "
                    f"as {{column: field}}; got {self.field_map!r}."
                )
            if len({n.strip().lower() for n in names}) < len(names):
                raise InvalidParameterError(
                    "field_map maps more than one column to the same field: "
                    f"{self.field_map!r}."
                )

        missing = [c for c in columns if c not in frame.columns]
        if missing:
            raise InvalidParameterError(f"Columns {missing} are not in the DataFrame.")
        repeated = [c for c in columns if (frame.columns == c).sum() > 1]
        if repeated:
            raise InvalidParameterError(
                f"Columns {repeated} are in the DataFrame more than once."
            )

        if self.field_map is None:
            return list(frame[self.address_column])
        fields = [name.strip() for name in self.field_map.values()]
        return [
            dict(zip(fields, values)) for values in zip(*(frame[c] for c in columns))
        ]

    def _resolve_addresses(self, values: list) -> list[str | dict[str, str]]:
        """Normalize every address with ``normalize_address``.

        Args:
            values: One address per input row, as given.

        Returns:
            The normalized addresses, in order. One that is missing (None or
            NaN) becomes blank text.

        Raises:
            InvalidParameterError: If a value isn't an address; the error
                names its position.
        """
        normalized = []
        for position, value in enumerate(values):
            if pd.api.types.is_scalar(value) and pd.isna(value):
                value = ""
            try:
                normalized.append(normalize_address(value))
            except InvalidParameterError as exc:
                raise InvalidParameterError(
                    f"Invalid address at position {position}: {exc}"
                ) from exc
        return normalized

    def _resolve_rows(self) -> tuple[pd.DataFrame, list]:
        """Read *addresses* as a frame of input rows and one address per row.

        Returns:
            Two values, neither of them normalized:

            - The input rows. A list's frame has an ``address`` column for
              one-line addresses and a column per field for mappings. A Series
              keeps its index and its name, or is named ``address`` without
              one. A DataFrame is a shallow copy.
            - Each row's address.

        Raises:
            InvalidParameterError: If addresses is a single address or an
                unsupported type, or mixes one-line addresses and mappings.
            InvalidParameterError: If address_column or field_map is invalid,
                or comes without a DataFrame.
        """
        addresses = self.addresses
        if isinstance(addresses, (str, Mapping)):
            raise InvalidParameterError(
                "addresses must hold many addresses; use find_candidates() for one, "
                "or put it in a list."
            )
        if isinstance(addresses, pd.DataFrame):
            return addresses.copy(deep=False), self._read_columns(addresses)
        if self.address_column is not None or self.field_map is not None:
            raise InvalidParameterError(
                "address_column and field_map only apply to a DataFrame, got "
                f"{type(addresses).__name__}."
            )
        if not isinstance(addresses, (pd.Series, Sequence)):
            raise InvalidParameterError(
                "addresses must be a list, a Series or a DataFrame, got "
                f"{type(addresses).__name__}."
            )

        values = list(addresses)
        kinds = {isinstance(v, str) for v in values if isinstance(v, (str, Mapping))}
        if len(kinds) > 1:
            raise InvalidParameterError(
                "addresses must be all one-line addresses or all mappings, not both."
            )
        if isinstance(addresses, pd.Series):
            name = "address" if addresses.name is None else addresses.name
            return addresses.to_frame(name), values
        rows = [
            value
            if isinstance(value, Mapping)
            else {"address": value}
            if isinstance(value, str)
            else {}
            for value in values
        ]
        frame = pd.DataFrame(rows, index=range(len(rows)))
        return frame if len(frame.columns) else frame.assign(address=None), values


@dataclass(frozen=True, kw_only=True)
class ReverseGeocodeParams:
    """What to ask a locator's reverseGeocode endpoint for.

    Validated before any request, except for output fields, which
    ``ReverseGeocodeOperation`` checks against the locator's. None leaves an
    option out.

    Construction leaves *points* as given and sets *frame* and *normalized*
    from it. It normalizes *out_sr* into the form it is sent in, and the
    options that take several values into tuples.

    Attributes:
        points: One point, or a list, Series, GeoSeries or GeoDataFrame of
            them. Each is shapely, or ESRI JSON as a dict or str (or
            ``"x,y"``). A GeoDataFrame's active geometry is used.
        in_sr: WKID or WKT of each point that doesn't carry its own spatial
            reference. Shapely points and ``"x,y"`` never do, except in a
            GeoSeries or GeoDataFrame with a CRS.
        dedupe: Whether to send identical points only once.
        feature_types: Kinds of place to look for. One is searched for much
            farther out than several are.
        out_fields: Names of the attributes to return. None or ``"*"`` is the
            locator's default set, which isn't all of them.
        out_sr: WKID or WKT to return locations in.
        location_type: Where to place matches.
        preferred_label_values: Which city name and which street name to prefer
            in the addresses, at most one of each.
        lang_code: Language to return addresses in.
        for_storage: Whether to ask for results that may be stored.
        frame: The input rows, with their values unchanged, for the result's
            ``to_frame()``. Set by construction.
        normalized: One ESRI JSON point per input row, with its spatial
            reference; None for one that is missing. Set by construction.
    """

    points: (
        BaseGeometry
        | dict
        | str
        | Sequence[BaseGeometry | dict | str | None]
        | pd.Series
        | gpd.GeoDataFrame
    )
    in_sr: int | str | None = None
    dedupe: bool = True
    feature_types: LocatorFeatureType | Sequence[LocatorFeatureType] | None = None
    out_fields: str | Sequence[str] | None = None
    out_sr: int | str | None = None
    location_type: LocationType | None = None
    preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None
    lang_code: str | None = None
    for_storage: bool = False
    frame: pd.DataFrame = field(init=False, repr=False)
    normalized: list[dict | None] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Normalize and validate every attribute.

        Raises:
            InvalidParameterError: If points or in_sr is invalid.
            InvalidParameterError: If any other option is invalid.
        """
        frame, values = self._resolve_rows()
        validate_literal_values(self.location_type, LocationType, "location_type")
        _validate_for_storage(self.for_storage)
        resolved = {
            "frame": frame,
            "normalized": self._resolve_points(values),
            "feature_types": _resolve_feature_types(self.feature_types),
            "out_fields": _resolve_out_fields(self.out_fields),
            "out_sr": None if self.out_sr is None else sr_param(self.out_sr),
            "preferred_label_values": _resolve_labels(self.preferred_label_values),
        }
        for name, value in resolved.items():
            object.__setattr__(self, name, value)

    def _resolve_points(self, values: pd.Series) -> list[dict | None]:
        """Convert every point to ESRI JSON that carries its spatial reference.

        Args:
            values: One point per input row, as given. Its CRS, if it has one,
                is that of every point.

        Returns:
            The points, in order. None for a missing one: None, NaN, a blank
            str, an empty geometry or NaN coordinates.

        Raises:
            InvalidParameterError: If a value can't be read as a geometry, or
                is one other than a point; the error names its position.
            InvalidParameterError: If in_sr is missing, not needed or invalid.
        """
        crs = getattr(values.array, "crs", None)
        default_sr = self.in_sr if crs is None else crs_to_sr(crs)
        in_sr_used = False
        normalized: list[dict | None] = []
        for position, value in enumerate(values):
            geom, sr = _read_point(f"value at position {position}", value)
            if geom is None:
                normalized.append(None)
                continue
            if sr is None:
                if default_sr is None:
                    raise InvalidParameterError(
                        f"The value at position {position} has no spatial "
                        "reference; pass in_sr."
                    )
                sr = default_sr
                in_sr_used = crs is None
            normalized.append(geometry_to_esri(geom, sr))

        # in_sr is fine when every point is missing, so an empty batch can't raise.
        if (
            self.in_sr is not None
            and not in_sr_used
            and (crs is not None or any(normalized))
        ):
            raise InvalidParameterError(
                "in_sr has no effect: every point already has a spatial reference."
            )
        return normalized

    def _resolve_rows(self) -> tuple[pd.DataFrame, pd.Series]:
        """Read *points* as a frame of input rows and one point per row.

        Returns:
            Two values, neither of them normalized:

            - The input rows. One point or a list becomes a ``point`` column.
              A Series or GeoSeries keeps its index and its name, or is named
              ``point`` without one. A GeoDataFrame is a shallow copy.
            - Each row's point.

        Raises:
            InvalidParameterError: If points is an unsupported type, or a
                GeoDataFrame without an active geometry.
        """
        points = self.points
        if isinstance(points, gpd.GeoDataFrame):
            if points.active_geometry_name is None:
                raise InvalidParameterError(
                    "points is a GeoDataFrame without an active geometry; set one "
                    "with set_geometry()."
                )
            return points.copy(deep=False), points.geometry
        if isinstance(points, pd.DataFrame):
            raise InvalidParameterError(
                "points can't be a plain DataFrame. Pass the column that holds the "
                "points, or make a GeoDataFrame, such as with "
                "geopandas.points_from_xy()."
            )
        if isinstance(points, (BaseGeometry, dict, str)):
            points = [points]
        if not isinstance(points, (pd.Series, Sequence)):
            raise InvalidParameterError(
                "points must be a point, a list, a Series, a GeoSeries or a "
                f"GeoDataFrame, got {type(points).__name__}."
            )
        if not isinstance(points, pd.Series):
            points = pd.Series(list(points), dtype=object)
        name = "point" if points.name is None else points.name
        return points.to_frame(name), points


@dataclass(frozen=True, kw_only=True)
class SuggestParams:
    """What to ask a locator's suggest endpoint for.

    Validated before any request, except for categories, which
    ``SuggestOperation`` checks against the locator's. None leaves an option
    out.

    Construction cleans *text* with ``clean_text``, and turns *category* into
    a tuple and both geometries into ESRI JSON dicts that carry their spatial
    reference.

    Attributes:
        text: The text typed so far.
        max_suggestions: The most suggestions to return, 1 or more. Locators
            have their own upper limit.
        location: Point to list the nearest suggestions to first, as shapely
            or as ESRI JSON (a dict or str, or ``"x,y"``).
        search_extent: Area to limit suggestions to, as shapely or as ESRI
            JSON (a dict or str, or ``"xmin,ymin,xmax,ymax"``). Its bounding
            box is used.
        in_sr: WKID or WKT of each geometry that doesn't carry its own spatial
            reference. Shapely geometries never do.
        category: Place or address types to limit suggestions to, in any case.
        country_code: Country to limit suggestions to.
        preferred_label_value: Which city name to prefer in the suggestions.
    """

    text: str
    max_suggestions: int | None = None
    location: BaseGeometry | dict | str | None = None
    search_extent: BaseGeometry | dict | str | None = None
    in_sr: int | str | None = None
    category: str | Sequence[str] | None = None
    country_code: str | None = None
    preferred_label_value: Literal["local_city", "postal_city"] | None = None

    def __post_init__(self) -> None:
        """Normalize and validate every attribute.

        Raises:
            InvalidParameterError: If text is not a str, or is blank.
            InvalidParameterError: If any other option is invalid.
        """
        text = clean_text(self.text) if isinstance(self.text, str) else ""
        if not text:
            raise InvalidParameterError(
                f"text must be a str that isn't blank, got {self.text!r}."
            )
        _validate_count("max_suggestions", self.max_suggestions)
        _validate_simple_names(
            "preferred_label_value",
            self.preferred_label_value,
            Literal["local_city", "postal_city"],
        )
        geometries = _resolve_geometries(
            {"location": self.location, "search_extent": self.search_extent},
            in_sr=self.in_sr,
        )
        resolved = {
            "text": text,
            "category": _resolve_category(self.category),
            **geometries,
        }
        for name, value in resolved.items():
            object.__setattr__(self, name, value)


def _read_point(
    name: str, value: BaseGeometry | dict | str | None
) -> tuple[Point | None, int | str | None]:
    """Return a point as shapely, with the spatial reference it carries.

    Args:
        name: What to call the value in errors.
        value: The point, as shapely or ESRI JSON; or a missing value.

    Returns:
        The point, or None when it is missing, empty or has a NaN coordinate;
        and its WKID or WKT, or None without one.

    Raises:
        InvalidParameterError: If value can't be read as a geometry, or is one
            other than a point.
    """
    if value is None or value is pd.NA:
        return None, None
    if isinstance(value, float) and math.isnan(value):
        return None, None
    if isinstance(value, str) and not value.strip():
        return None, None
    geom, sr = read_geometry(name, value)
    if geom is None:
        return None, sr
    if not isinstance(geom, Point):
        raise InvalidParameterError(
            f"The {name} must be a point, got a {geom.geom_type}."
        )
    if math.isnan(geom.x) or math.isnan(geom.y):
        return None, sr
    return geom, sr


def _resolve_category(category: str | Sequence[str] | None) -> tuple[str, ...] | None:
    """Normalize category names.

    Args:
        category: One name, several, or None.

    Returns:
        The names as a tuple, stripped, or None if none were given.

    Raises:
        InvalidParameterError: If category is empty or has a blank name.
    """
    if category is None:
        return None
    values = (category,) if isinstance(category, str) else tuple(category)
    if not values or not all(isinstance(v, str) and v.strip() for v in values):
        raise InvalidParameterError(
            "category must be one or more names that aren't blank, or None to "
            f"leave it out; got {category!r}."
        )
    return tuple(v.strip() for v in values)


def _resolve_feature_types(
    feature_types: LocatorFeatureType | Sequence[LocatorFeatureType] | None,
) -> tuple[str, ...] | None:
    """Normalize and validate feature_types.

    Args:
        feature_types: One type, several, or None.

    Returns:
        The types as a tuple, or None if there are none.

    Raises:
        InvalidParameterError: If a type is invalid.
    """
    _validate_simple_names("feature_types", feature_types, LocatorFeatureType)
    if isinstance(feature_types, str):
        return (feature_types,)
    return tuple(feature_types or ()) or None


def _resolve_geometries(
    geometries: Mapping[str, BaseGeometry | dict | str | None],
    *,
    in_sr: int | str | None,
) -> dict[str, dict | None]:
    """Turn a location and search extent into ESRI JSON with a spatial reference.

    Args:
        geometries: Every geometry option the endpoint takes, by argument
            name. ``location`` must be a point; any other name is an area,
            and becomes its bounding box.
        in_sr: WKID or WKT for the geometries that don't carry their own.

    Returns:
        The same names, each with an ESRI JSON dict, or None if it wasn't
        given.

    Raises:
        InvalidParameterError: If a geometry can't be read, is empty or is the
            wrong shape.
        InvalidParameterError: If in_sr is missing, not needed or invalid.
    """
    resolved: dict[str, dict | None] = {}
    in_sr_used = False
    for name, value in geometries.items():
        if value is None:
            resolved[name] = None
            continue
        geom, sr = read_geometry(name, value)
        if geom is None:
            raise InvalidParameterError(f"{name} must not be empty.")
        if sr is None:
            if in_sr is None:
                raise InvalidParameterError(
                    f"{name} has no spatial reference; pass in_sr."
                )
            sr = in_sr
            in_sr_used = True
        if name == "location":
            if geom.geom_type != "Point":
                raise InvalidParameterError(
                    f"location must be a point, got a {geom.geom_type}."
                )
            resolved[name] = geometry_to_esri(geom, sr)
        else:
            if not geom.envelope.area:
                raise InvalidParameterError(
                    f"{name} must cover an area; the bounding box of "
                    f"this {geom.geom_type} has none."
                )
            resolved[name] = envelope_to_esri(geom, sr)

    if in_sr is not None and not in_sr_used:
        raise InvalidParameterError(
            f"in_sr has no effect: it needs a {' or '.join(geometries)} that "
            "doesn't carry its own spatial reference."
        )
    return resolved


def _resolve_labels(
    labels: PreferredLabel | Sequence[PreferredLabel] | None,
) -> tuple[str, ...] | None:
    """Normalize and validate preferred_label_values.

    Args:
        labels: One label, several, or None.

    Returns:
        The labels as a tuple, or None if there are none.

    Raises:
        InvalidParameterError: If a label is invalid, or two are both city
            names or both street names.
    """
    _validate_simple_names("preferred_label_values", labels, PreferredLabel)
    values = (labels,) if isinstance(labels, str) else tuple(labels or ())
    for kind in ("city", "street"):
        same_kind = [label for label in values if label.endswith(kind)]
        if len(same_kind) > 1:
            raise InvalidParameterError(
                f"preferred_label_values takes one {kind} name, got "
                f"{', '.join(map(repr, same_kind))}."
            )
    return values or None


def _resolve_out_fields(
    out_fields: str | Sequence[str] | None,
) -> tuple[str, ...] | None:
    """Normalize output field names.

    Args:
        out_fields: Names in a list or a comma-separated str. None or ``"*"``
            is all.

    Returns:
        The names as a tuple, stripped, or None for all.
    """
    if out_fields is None or out_fields == "*":
        return None
    joined = out_fields if isinstance(out_fields, str) else ",".join(out_fields)
    return tuple(name.strip() for name in joined.split(","))


def _resolve_screen(screen: Collection[ScreenRule] | None) -> frozenset[str]:
    """Normalize and validate screening rules.

    Args:
        screen: The rules, or None for no rules.

    Returns:
        The rules as a frozenset, empty for None.

    Raises:
        InvalidParameterError: If a rule is unknown.
    """
    return frozenset(validate_literal_values(screen, ScreenRule, "screen") or ())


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


def _validate_for_storage(for_storage: bool) -> None:
    """Check that for_storage is a bool, since a truthy str would spend credits.

    Args:
        for_storage: The value to check.

    Raises:
        InvalidParameterError: If it is anything else.
    """
    if not isinstance(for_storage, bool):
        raise InvalidParameterError(
            f"for_storage must be True or False, got {for_storage!r}."
        )


def _validate_simple_names(
    name: str, values: str | Sequence[str] | None, literal_type: Any
) -> None:
    """Check labels or feature types, pointing ESRI's names to the simple ones.

    Args:
        name: The argument name, quoted in errors.
        values: One name, several, or None.
        literal_type: The ``Literal`` type whose arguments are allowed.

    Raises:
        InvalidParameterError: If a value is an ESRI name rather than its
            simple name, or is unknown.
    """
    given = (values,) if isinstance(values, str) else values or ()
    esri_names = ESRI_PREFERRED_LABELS | ESRI_FEATURE_TYPES
    for simple in get_args(literal_type):
        if esri_names[simple] in given:
            raise InvalidParameterError(
                f"{name} takes simple names; did you mean {simple!r} instead of "
                f"{esri_names[simple]!r}?"
            )
    validate_literal_values(values, literal_type, name)


def _validate_magic_key(magic_key: str | None, address: str | Mapping) -> None:
    """Check that a magic key isn't blank and comes with a one-line address.

    Args:
        magic_key: The key, or None.
        address: The address sent with it.

    Raises:
        InvalidParameterError: If either isn't so.
    """
    if magic_key is None:
        return
    if not isinstance(magic_key, str) or not magic_key.strip():
        raise InvalidParameterError(
            f"magic_key must be a str that isn't blank, got {magic_key!r}."
        )
    if not isinstance(address, str):
        raise InvalidParameterError(
            "magic_key needs a one-line address: pass the suggestion's text."
        )


def _validate_min_score(min_score: float | None) -> None:
    """Check that min_score is None, or a number from 0 to 100.

    Args:
        min_score: The value to check.

    Raises:
        InvalidParameterError: If it is anything else.
    """
    if min_score is not None and (
        isinstance(min_score, bool)
        or not isinstance(min_score, Real)
        or not 0 <= min_score <= 100
    ):
        raise InvalidParameterError(
            f"min_score must be a number from 0 to 100, got {min_score!r}."
        )
