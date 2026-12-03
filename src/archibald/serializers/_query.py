"""Simple-name tables and pure param builders for a layer's /query endpoint."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from shapely.geometry.base import BaseGeometry

from archibald.serializers._geometry import geometry_to_esri, sr_param

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter

ESRI_DISTANCE_UNITS: dict[str, str] = {
    "feet": "esriSRUnit_Foot",
    "kilometers": "esriSRUnit_Kilometer",
    "meters": "esriSRUnit_Meter",
    "miles": "esriSRUnit_StatuteMile",
    "nautical_miles": "esriSRUnit_NauticalMile",
    "us_nautical_miles": "esriSRUnit_USNauticalMile",
}

ESRI_SPATIAL_RELS: dict[str, str] = {
    "contains": "esriSpatialRelContains",
    "crosses": "esriSpatialRelCrosses",
    "disjoint": "esriSpatialRelDisjoint",
    "envelope_intersects": "esriSpatialRelEnvelopeIntersects",
    "index_intersects": "esriSpatialRelIndexIntersects",
    "intersects": "esriSpatialRelIntersects",
    "overlaps": "esriSpatialRelOverlaps",
    "relation": "esriSpatialRelRelation",
    "touches": "esriSpatialRelTouches",
    "within": "esriSpatialRelWithin",
}


def feature_params(out_fields: str, return_geometry: bool, out_sr: int | None) -> dict:
    """Build the output params of a feature query.

    Args:
        out_fields: Normalized comma-separated field string.
        return_geometry: Include feature geometries.
        out_sr: Resolved output WKID, or None to omit outSR.

    Returns:
        outFields and returnGeometry; outSR when out_sr is given; and
        ``f=geojson`` when return_geometry is True. Merge it over any caller
        params so a caller-supplied ``f`` can't suppress geometry encoding.
    """
    params: dict = {
        "outFields": out_fields,
        "returnGeometry": "true" if return_geometry else "false",
    }
    if out_sr is not None:
        params["outSR"] = str(out_sr)
    if return_geometry:
        params["f"] = "geojson"
    return params


def filter_params(query_filter: QueryFilter) -> dict:
    """Build the filter params of a /query request.

    Args:
        query_filter: Validated filter. A shapely geometry is converted to
            ESRI JSON with in_sr embedded as its spatialReference, so the two
            agree (an embedded SR overrides inSR on the servers tested).

    Returns:
        where, plus geometry, geometryType and inSR, spatialRel,
        relationParam, and distance and units, each only when set. Simple
        names become ESRI names.
    """
    params: dict = {"where": query_filter.where}

    geometry = query_filter.geometry
    if geometry is not None:
        esri_geometry = (
            geometry_to_esri(geometry, sr=query_filter.in_sr)
            if isinstance(geometry, BaseGeometry)
            else geometry
        )
        params["geometry"] = json.dumps(esri_geometry)
        params["geometryType"] = query_filter.geometry_type
        if query_filter.in_sr is not None:
            params["inSR"] = sr_param(query_filter.in_sr)

    if query_filter.spatial_rel is not None:
        params["spatialRel"] = ESRI_SPATIAL_RELS[query_filter.spatial_rel]

    if query_filter.relation_param is not None:
        params["relationParam"] = query_filter.relation_param

    if query_filter.distance is not None and query_filter.units is not None:
        params["distance"] = query_filter.distance
        params["units"] = ESRI_DISTANCE_UNITS[query_filter.units]

    return params
