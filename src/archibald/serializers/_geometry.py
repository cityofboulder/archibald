"""Geometry and spatial-reference conversion between Python and ESRI JSON."""

from __future__ import annotations

import json
import math
from typing import Literal, overload

import pandas as pd
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError, ServiceError


def esri_geometry_type(geom: BaseGeometry) -> str:
    """Return the ESRI ``geometryType`` name for a shapely geometry.

    Multi-part lines and polygons share the single-part ESRI type
    (``esriGeometryPolyline`` / ``esriGeometryPolygon``).

    Args:
        geom: A shapely geometry.

    Returns:
        The ``esriGeometry*`` name.

    Raises:
        InvalidParameterError: If geom is not a Point, MultiPoint, LineString,
            MultiLineString, Polygon or MultiPolygon.
    """
    esri_types = {
        "Point": "esriGeometryPoint",
        "MultiPoint": "esriGeometryMultipoint",
        "LineString": "esriGeometryPolyline",
        "MultiLineString": "esriGeometryPolyline",
        "Polygon": "esriGeometryPolygon",
        "MultiPolygon": "esriGeometryPolygon",
    }
    geom_type = getattr(geom, "geom_type", type(geom).__name__)
    if geom_type not in esri_types:
        raise InvalidParameterError(
            f"Unsupported geometry type: {geom_type!r}. "
            "Supported: Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon."
        )
    return esri_types[geom_type]


def geometry_from_esri(geom: dict | None) -> Point | None:
    """Convert an ESRI JSON point to a shapely Point.

    Only points are supported: they are what the geocode endpoints return as
    a location. A missing location (None or ``{}``) and the classic locators'
    unmatched ``{"x": "NaN", "y": "NaN"}`` both give None.

    Args:
        geom: An ESRI JSON point ``{"x", "y"[, "z"]}``, or None.

    Returns:
        A 2D or 3D Point, or None when there is no location.

    Raises:
        ServiceError: If geom is not an ESRI JSON point, or its coordinates
            are not numbers (code ``-1``; the geometry is in ``raw_response``).
    """
    if not geom:
        return None
    if "x" not in geom or "y" not in geom:
        raise ServiceError(
            code=-1,
            message=f"Expected an ESRI JSON point, got keys {sorted(geom)}.",
            raw_response=geom,
        )
    try:
        x, y = float(geom["x"]), float(geom["y"])
    except (TypeError, ValueError) as exc:
        raise ServiceError(
            code=-1,
            message=f"ESRI JSON point has non-numeric coordinates: {geom!r}.",
            raw_response=geom,
        ) from exc
    if math.isnan(x) or math.isnan(y):
        return None
    z = geom.get("z")
    if z is None or math.isnan(float(z)):
        return Point(x, y)
    return Point(x, y, float(z))


def geometry_to_esri(
    geom: BaseGeometry | None, sr: int | str | None = None
) -> dict | None:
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
        sr: Optional WKID or WKT. When given, it is embedded as the
            geometry's ``spatialReference``.

    Returns:
        ESRI JSON geometry dict, or None for null/missing geometry (the caller
        omits the ``"geometry"`` key from the feature dict in that case).

    Raises:
        InvalidParameterError: If geom is a non-null, unsupported geometry
            type, or sr is given but is not a WKID or WKT string.
    """
    if geom is None or geom is pd.NA:
        return None
    if isinstance(geom, float) and math.isnan(geom):
        return None

    esri_geometry_type(geom)
    geo = geom.__geo_interface__  # type: ignore[attr-defined]
    gtype: str = geo["type"]
    coords = geo["coordinates"]

    def extract_coords(c) -> list:
        """Return [x, y, z] if the coordinate tuple has length 3, else [x, y]."""
        return [c[0], c[1], c[2]] if len(c) == 3 else [c[0], c[1]]

    if gtype == "Point":
        # Point uses "z" directly; no hasZ flag per ESRI spec.
        result: dict = {
            "x": coords[0],
            "y": coords[1],
            **({} if len(coords) < 3 else {"z": coords[2]}),
        }
    elif gtype == "MultiPoint":
        result = {"points": [extract_coords(c) for c in coords]}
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

    if gtype != "Point" and geom.has_z:  # type: ignore[attr-defined]
        result["hasZ"] = True
    if sr is not None:
        result["spatialReference"] = _sr_to_esri(sr)

    return result


def query_geometry_params(geom: BaseGeometry, sr: int | str) -> dict:
    """Build the ``geometry`` / ``geometryType`` / ``inSR`` query params.

    The geometry carries the same SR as ``inSR`` in its embedded
    ``spatialReference``, so the two always agree (an embedded SR overrides
    ``inSR`` on the servers tested).

    Args:
        geom: A non-empty shapely geometry.
        sr: The geometry's WKID or WKT.

    Returns:
        Form-ready params: ``geometry`` (ESRI JSON string), ``geometryType``
        and ``inSR``.

    Raises:
        InvalidParameterError: If geom is None or empty, is an unsupported
            type, or sr is not a WKID or WKT string.
    """
    if geom is None or geom.is_empty:
        raise InvalidParameterError("Query geometry must be a non-empty geometry.")
    return {
        "geometry": json.dumps(geometry_to_esri(geom, sr=sr)),
        "geometryType": esri_geometry_type(geom),
        "inSR": sr_param(sr),
    }


@overload
def convert_sr(
    sr: dict | None, *, direction: Literal["from_esri"]
) -> int | str | None: ...
@overload
def convert_sr(sr: int | str, *, direction: Literal["to_esri"]) -> dict: ...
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


def sr_param(sr: int | str) -> str:
    """Return the wire form of a spatial reference for ``inSR``/``outSR``.

    A WKID is sent as its decimal string (e.g. ``"2876"``). A WKT is sent as
    the JSON object ``{"wkt": ...}``, since servers handle a bare WKT string
    inconsistently (silently wrong, rejected, or accepted).

    Args:
        sr: A WKID or WKT string.

    Returns:
        The form-encoded parameter value.

    Raises:
        InvalidParameterError: When sr is not an int or a non-empty string.
    """
    esri = _sr_to_esri(sr)
    return str(esri["wkid"]) if "wkid" in esri else json.dumps(esri)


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
