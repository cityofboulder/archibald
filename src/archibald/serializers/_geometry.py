"""Geometry and spatial-reference conversion between Python and ESRI JSON."""

from __future__ import annotations

import math
from typing import Literal

import pandas as pd

from archibald.exceptions import InvalidParameterError


def geometry_to_esri(geom) -> dict | None:
    """Convert a shapely geometry (or None/NaN) to an ESRI JSON geometry dict.

    Intended to be called via ``GeoSeries.apply(geometry_to_esri)`` — one call
    per geometry object, not per DataFrame row.

    Supported types: Point, MultiPoint, LineString, MultiLineString, Polygon,
    MultiPolygon. Z coordinates are preserved when the coordinate tuple has
    length 3.

    For Point, Z is included as a top-level ``"z"`` key per the ESRI spec.
    For all other geometry types, ``"hasZ": true`` is included at the geometry
    level whenever Z coordinates are present, as required by the ESRI REST API.

    Args:
        geom: A shapely geometry, None, float NaN, or ``pd.NA`` (the three
            forms in which a GeoSeries stores missing geometries).

    Returns:
        ESRI JSON geometry dict, or None for null/missing geometry (the caller
        omits the ``"geometry"`` key from the feature dict in that case).

    Raises:
        InvalidParameterError: If geom is a non-null, unsupported geometry type.
    """
    if geom is None or geom is pd.NA:
        return None
    if isinstance(geom, float) and math.isnan(geom):
        return None

    geo = geom.__geo_interface__  # type: ignore[attr-defined]
    gtype: str = geo["type"]

    _SUPPORTED = {
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
    }
    if gtype not in _SUPPORTED:
        raise InvalidParameterError(
            f"Unsupported geometry type: {gtype!r}. "
            "Supported: Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon."
        )

    coords = geo["coordinates"]

    def extract_coords(c) -> list:
        """Return [x, y, z] if the coordinate tuple has length 3, else [x, y]."""
        return [c[0], c[1], c[2]] if len(c) == 3 else [c[0], c[1]]

    if gtype == "Point":
        # Point uses "z" directly; no hasZ flag per ESRI spec.
        return {
            "x": coords[0],
            "y": coords[1],
            **({} if len(coords) < 3 else {"z": coords[2]}),
        }

    if gtype == "MultiPoint":
        result: dict = {"points": [extract_coords(c) for c in coords]}
    elif gtype == "LineString":
        result = {"paths": [[extract_coords(c) for c in coords]]}
    elif gtype == "MultiLineString":
        result = {"paths": [[extract_coords(c) for c in ring] for ring in coords]}
    elif gtype == "Polygon":
        result = {"rings": [[extract_coords(c) for c in ring] for ring in coords]}
    else:
        # gtype == "MultiPolygon"
        result = {
            "rings": [
                [extract_coords(c) for c in ring]
                for polygon in coords
                for ring in polygon
            ]
        }

    if geom.has_z:  # type: ignore[attr-defined]
        result["hasZ"] = True

    return result


def convert_sr(
    sr: int | str | dict | None, *, direction: Literal["from_esri", "to_esri"]
) -> int | str | dict | None:
    """Convert a spatial reference between a Python value and an ESRI SR object.

    ``"to_esri"`` turns a WKID or WKT into an ESRI spatial-reference object:
    an int (not bool) or a numeric string (after stripping whitespace) becomes
    ``{"wkid": n}``; any other non-empty string becomes ``{"wkt": s}``.

    ``"from_esri"`` reads an ESRI spatial-reference object, preferring
    ``latestWkid``, then ``wkid``, ``wkt`` and ``wkt2``.

    Args:
        sr: For ``"to_esri"``, a WKID or WKT string. For ``"from_esri"``, an
            ESRI spatial-reference dict, or None.
        direction: ``"to_esri"`` or ``"from_esri"``.

    Returns:
        For ``"to_esri"``, ``{"wkid": n}`` or ``{"wkt": s}``. For
        ``"from_esri"``, the WKID, the WKT string, or None when the object is
        missing or has none of those keys.

    Raises:
        InvalidParameterError: For ``"to_esri"``, when sr is not an int or a
            non-empty string.
        KeyError: When direction is not ``"from_esri"`` or ``"to_esri"``.
    """
    converters = {"from_esri": _sr_from_esri, "to_esri": _sr_to_esri}
    return converters[direction](sr)


def _sr_from_esri(sr: dict | None) -> int | str | None:
    """Read the WKID or WKT from an ESRI spatial-reference dict."""
    if not sr:
        return None
    for key in ("latestWkid", "wkid", "wkt", "wkt2"):
        if sr.get(key):
            return sr[key]
    return None


def _sr_to_esri(sr: int | str) -> dict:
    """Build an ESRI spatial-reference dict from a WKID or WKT string."""
    if isinstance(sr, int) and not isinstance(sr, bool):
        return {"wkid": sr}
    if isinstance(sr, str) and sr.strip():
        stripped = sr.strip()
        if stripped.isdecimal():
            return {"wkid": int(stripped)}
        return {"wkt": stripped}
    raise InvalidParameterError(
        f"Spatial reference must be a WKID (int) or a WKT string, got {sr!r}."
    )
