"""Parameters for a locator's geocoding endpoints, checked before any request."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError, ServiceError
from archibald.models._literals import validate_literal_values
from archibald.serializers._addresses import clean_text
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS
from archibald.serializers._geometry import (
    convert_sr,
    envelope_to_esri,
    geometry_from_esri,
    geometry_to_esri,
    parse_geometry,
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

        if self.max_suggestions is not None and (
            isinstance(self.max_suggestions, bool)
            or not isinstance(self.max_suggestions, int)
            or self.max_suggestions < 1
        ):
            raise InvalidParameterError(
                "max_suggestions must be an int of 1 or more, got "
                f"{self.max_suggestions!r}."
            )

        simple = next(
            (
                k
                for k, v in ESRI_PREFERRED_LABELS.items()
                if v == self.preferred_label_value
            ),
            None,
        )
        if simple is not None:
            raise InvalidParameterError(
                "preferred_label_value takes simple names; did you mean "
                f"{simple!r} instead of {self.preferred_label_value!r}?"
            )
        validate_literal_values(
            self.preferred_label_value,
            Literal["local_city", "postal_city"],
            "preferred_label_value",
        )
        super().__post_init__()
