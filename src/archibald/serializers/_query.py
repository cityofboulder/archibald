"""Simple-name tables and pure param builders for a layer's /query endpoint."""

from __future__ import annotations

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
