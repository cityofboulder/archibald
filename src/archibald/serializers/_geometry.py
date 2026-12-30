"""Geometry and spatial-reference conversion between Python and ESRI JSON."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, Literal, overload

import pandas as pd
import shapely
from shapely.errors import ShapelyError
from shapely.geometry import (
    LineString,
    MultiLineString,
    MultiPoint,
    Point,
    Polygon,
)
from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError, ServiceError

if TYPE_CHECKING:
    from pyproj import CRS


def crs_to_sr(crs: CRS) -> int | str:
    """Return a geopandas CRS as a WKID or WKT that ESRI servers can read.

    Args:
        crs: The CRS, such as a GeoDataFrame's ``crs``.

    Returns:
        Its EPSG code, or its WKT in ESRI's dialect when it has none.
    """
    return crs.to_epsg() or crs.to_wkt("WKT1_ESRI")


def esri_geometry_type(geom: BaseGeometry | dict) -> str:
    """Return the ESRI ``geometryType`` name for a shapely or ESRI JSON geometry.

    For shapely, multi-part lines and polygons share the single-part ESRI type
    (``esriGeometryPolyline`` / ``esriGeometryPolygon``). For ESRI JSON, the
    type is inferred from the keys, as ESRI JSON geometries don't name their
    own type, and the coordinates are checked.

    Args:
        geom: A shapely geometry or an ESRI JSON geometry dict.

    Returns:
        The ``esriGeometry*`` name.

    Raises:
        InvalidParameterError: If a shapely geom is not a Point, MultiPoint,
            LineString, MultiLineString, Polygon or MultiPolygon. If a dict
            matches no ESRI JSON geometry shape or more than one, its point or
            envelope coordinates are not numbers, or its points, paths or
            rings are empty.
    """
    if isinstance(geom, dict):
        shapes = {
            "esriGeometryPoint": ("x", "y"),
            "esriGeometryMultipoint": ("points",),
            "esriGeometryPolyline": ("paths",),
            "esriGeometryPolygon": ("rings",),
            "esriGeometryEnvelope": ("xmin", "ymin", "xmax", "ymax"),
        }
        matches = [t for t, keys in shapes.items() if all(k in geom for k in keys)]
        if len(matches) != 1:
            raise InvalidParameterError(
                "Expected an ESRI JSON geometry with exactly one of x/y, points, "
                f"paths, rings or xmin/ymin/xmax/ymax; got keys {sorted(geom)}."
            )
        values = [geom[k] for k in shapes[matches[0]]]
        if len(values) > 1:
            if not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in values
            ):
                raise InvalidParameterError(
                    f"ESRI JSON geometry has non-numeric coordinates: {geom!r}."
                )
        elif not values[0]:
            raise InvalidParameterError(f"ESRI JSON geometry is empty: {geom!r}.")
        return matches[0]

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


def envelope_to_esri(geom: BaseGeometry, sr: int | str) -> dict:
    """Convert a shapely geometry's bounding box to an ESRI JSON envelope.

    Args:
        geom: A non-empty shapely geometry.
        sr: WKID or WKT of the geometry, embedded as ``spatialReference``.

    Returns:
        ``{"xmin", "ymin", "xmax", "ymax", "spatialReference"}``.

    Raises:
        InvalidParameterError: If sr is not a WKID or WKT string.
    """
    return {
        **dict(zip(("xmin", "ymin", "xmax", "ymax"), geom.bounds)),
        "spatialReference": _sr_to_esri(sr),
    }


def geometry_from_esri(geom: dict | None) -> BaseGeometry | None:
    """Convert an ESRI JSON geometry to a shapely geometry.

    A polygon's rings aren't labeled as shells, holes or parts, so that is
    worked out from how they nest; their direction doesn't matter. Measures
    (M) are dropped, as is any ``spatialReference``.

    Args:
        geom: An ESRI JSON point, multipoint, polyline, polygon or envelope,
            or None.

    Returns:
        A Point, MultiPoint, LineString, MultiLineString, Polygon or
        MultiPolygon, with Z when given; an envelope becomes a Polygon. None
        when there is no geometry: None, ``{}``, no coordinates, or the
        classic locators' unmatched ``{"x": "NaN", "y": "NaN"}``.

    Raises:
        ServiceError: If geom is not one of those shapes, or has missing or
            non-numeric coordinates (code ``-1``; the geometry is in
            ``raw_response``).
    """
    if not geom:
        return None
    # Without hasZ, the third value of an M-aware coordinate is M, not Z.
    dims = 2 if geom.get("hasM") and not geom.get("hasZ") else 3

    def read_coords(coords: list) -> list[tuple[float, ...]]:
        """Return the coordinates as x, y and any z."""
        return [tuple(float(v) for v in c[:dims]) for c in coords]

    try:
        if "x" in geom:
            result = _point_from_esri(geom)
        elif "xmin" in geom:
            xmin, ymin, xmax, ymax = (
                float(geom[k]) for k in ("xmin", "ymin", "xmax", "ymax")
            )
            result = None if math.isnan(xmin) else shapely.box(xmin, ymin, xmax, ymax)
        elif "points" in geom:
            result = MultiPoint(read_coords(geom["points"]))
        elif "paths" in geom:
            lines = [LineString(read_coords(path)) for path in geom["paths"]]
            result = lines[0] if len(lines) == 1 else MultiLineString(lines)
        elif "rings" in geom:
            result = _polygon_from_rings([read_coords(r) for r in geom["rings"]])
        else:
            raise ServiceError(
                code=-1,
                message=f"Expected an ESRI JSON geometry, got keys {sorted(geom)}.",
                raw_response=geom,
            )
    except (KeyError, TypeError, ValueError, ShapelyError) as exc:
        raise ServiceError(
            code=-1,
            message="ESRI JSON geometry has missing or non-numeric coordinates.",
            raw_response=geom,
        ) from exc
    return None if result is None or result.is_empty else result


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


def parse_geometry(
    geometry: BaseGeometry | str | dict | None,
) -> BaseGeometry | str | dict | None:
    """Parse a str geometry into a dict, so it is validated and sent like one.

    A str is read as ESRI JSON, or else as ESRI's simple syntax: ``x,y``
    becomes a point and ``xmin,ymin,xmax,ymax`` an envelope. Parsing is
    best-effort and never raises; the caller rejects what doesn't parse.

    Args:
        geometry: Shapely geometry, ESRI JSON dict or str, or None.

    Returns:
        geometry, with a str parsed into its JSON value or simple-syntax
        dict when it can be, and unchanged otherwise.
    """
    if not isinstance(geometry, str):
        return geometry
    try:
        return json.loads(geometry)
    except json.JSONDecodeError:
        pass
    try:
        coords = [float(c) for c in geometry.split(",")]
    except ValueError:
        coords = []
    if len(coords) == 2:
        return dict(zip(("x", "y"), coords))
    if len(coords) == 4:
        return dict(zip(("xmin", "ymin", "xmax", "ymax"), coords))
    return geometry


def read_geometry(
    name: str, value: BaseGeometry | dict | str
) -> tuple[BaseGeometry | None, int | str | None]:
    """Return a geometry as shapely, with the spatial reference it carries.

    Args:
        name: What to call the geometry in errors, such as its argument name.
        value: The geometry, as shapely or ESRI JSON.

    Returns:
        The shapely geometry, or None when it is empty; and its WKID or WKT,
        or None without one.

    Raises:
        InvalidParameterError: If value can't be read as a geometry.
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
    return None if geom is None or geom.is_empty else geom, sr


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


def _point_from_esri(geom: dict) -> Point | None:
    """Read an ESRI JSON point, or None when its x or y is NaN."""
    x, y = float(geom["x"]), float(geom["y"])
    if math.isnan(x) or math.isnan(y):
        return None
    z = geom.get("z")
    if z is None or math.isnan(float(z)):
        return Point(x, y)
    return Point(x, y, float(z))


def _polygon_from_rings(rings: list[list[tuple[float, ...]]]) -> BaseGeometry | None:
    """Combine unlabeled rings into a Polygon or MultiPolygon.

    An area is filled when an odd number of rings surround it. ``make_valid``
    applies that rule to a polygon's rings whichever is passed as the shell,
    and also splits a ring that touches itself, which ESRI allows and shapely
    doesn't.
    """
    if not rings:
        return None
    valid = shapely.make_valid(Polygon(rings[0], rings[1:]))
    # A ring with a spike leaves a line beside the polygons.
    return shapely.union_all([p for p in shapely.get_parts(valid) if p.area])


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
