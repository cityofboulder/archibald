"""Simple-name tables, pure param builders and response helpers for a layer's /query endpoint."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from shapely.geometry.base import BaseGeometry

from archibald.models.fields_result import FieldsResult
from archibald.serializers._geometry import geometry_to_esri, sr_param

if TYPE_CHECKING:
    from archibald.models.statistics import StatisticSpec
    from archibald.operations.query._filter import QueryFilter

ESRI_DISTANCE_UNITS: dict[str, str] = {
    "feet": "esriSRUnit_Foot",
    "kilometers": "esriSRUnit_Kilometer",
    "meters": "esriSRUnit_Meter",
    "miles": "esriSRUnit_StatuteMile",
    "nautical_miles": "esriSRUnit_NauticalMile",
    "us_nautical_miles": "esriSRUnit_USNauticalMile",
}

ESRI_PERCENTILE_TYPES: dict[str, str] = {
    "percentile_continuous": "percentile_cont",
    "percentile_discrete": "percentile_disc",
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


def group_by_rename_pattern(field: str) -> re.Pattern | None:
    """Match the name ArcGIS Enterprise gives a qualified group-by field.

    On joined layers, Enterprise returns a qualified group-by field
    (``UTIL.CISWaterArea.HANDSHAKE``) as ``<table alias letter>_<last
    segment>`` (``b_HANDSHAKE``) in both ``fields`` and row attributes.

    Args:
        field: Group-by field name as requested.

    Returns:
        A pattern for the renamed form, or None when field isn't qualified.
    """
    if "." not in field:
        return None
    return re.compile(rf"[a-z]_{re.escape(field.rsplit('.', 1)[-1])}")


def group_by_renames(
    response_fields: FieldsResult, group_by: list[str]
) -> dict[str, str]:
    """Map renamed group-by fields in a statistics response to their requested names.

    Response fields keep the group_by order, so for each requested name the
    first unclaimed response field that equals it, or matches its renamed
    form, is taken. That tells apart two fields whose last segments match
    (``b_OBJECTID``, ``c_OBJECTID``).

    Args:
        response_fields: Field definitions from the response.
        group_by: Resolved group-by field names, in request order.

    Returns:
        Served name → requested name, for renamed fields only. Empty on
        ArcGIS Online and unjoined layers.
    """
    renames: dict[str, str] = {}
    unclaimed = list(response_fields.names)
    for requested in group_by:
        if requested in unclaimed:
            unclaimed.remove(requested)
            continue
        pattern = group_by_rename_pattern(requested)
        if pattern is None:
            continue
        served = next((n for n in unclaimed if pattern.fullmatch(n)), None)
        if served is not None:
            renames[served] = requested
            unclaimed.remove(served)
    return renames


def statistics_fields(
    response_fields: FieldsResult,
    layer_fields: FieldsResult,
    specs: list[StatisticSpec],
    group_by: list[str],
) -> FieldsResult:
    """Build the field definitions of a statistics result.

    Group-by fields come from the layer, which carries their domains (the
    response doesn't). Output fields come from the response, except that
    ``min``, ``max`` and ``percentile_discrete`` take the source field's
    type, since they return one of its values; ArcGIS Online types
    PERCENTILE_DISC Double whatever the data. When the response has no entry
    for an output (ArcGIS Online omits ``fields`` on empty grouped or
    percentile results), it's synthesized as Integer for ``count`` and
    Double otherwise.

    Args:
        response_fields: Response field definitions, with group-by fields
            already under their requested names.
        layer_fields: The layer's field definitions.
        specs: Resolved statistic specs, in output order.
        group_by: Resolved group-by field names.

    Returns:
        Group-by fields, then output fields in specs order.
    """
    served = {f["name"]: f for f in response_fields.fields}
    layer = {f["name"]: f for f in layer_fields.fields}
    fields = [layer[name] for name in group_by]
    for spec in specs:
        entry = served.get(spec.name) or {
            "name": spec.name,
            "type": "esriFieldTypeInteger"
            if spec.statistic == "count"
            else "esriFieldTypeDouble",
        }
        if spec.statistic in ("max", "min", "percentile_discrete"):
            entry = {**entry, "type": layer[spec.field]["type"]}
        fields.append(entry)
    return FieldsResult(fields=fields)


def statistics_params(
    specs: list[StatisticSpec],
    group_by: list[str],
    having: str | None,
) -> dict:
    """Build the output params of a statistics query.

    Args:
        specs: Resolved statistic specs, in output order.
        group_by: Resolved group-by field names; empty for none.
        having: HAVING clause, or None.

    Returns:
        outStatistics as JSON, in specs order, with percentiles under their
        ESRI names plus statisticParameters. With group_by,
        groupByFieldsForStatistics and orderByFields on the same fields, so
        paging is deterministic. With having, both ``having`` (the only name
        ArcGIS Online honors) and ``havingClause`` (the documented name).
    """
    out_statistics = []
    for spec in specs:
        statistic: dict = {
            "statisticType": ESRI_PERCENTILE_TYPES.get(spec.statistic, spec.statistic),
            "onStatisticField": spec.field,
            "outStatisticFieldName": spec.name,
        }
        if spec.is_percentile:
            statistic["statisticParameters"] = {
                "value": spec.value,
                "orderBy": spec.order.upper(),
            }
        out_statistics.append(statistic)
    params: dict = {"outStatistics": json.dumps(out_statistics)}
    if group_by:
        params["groupByFieldsForStatistics"] = ",".join(group_by)
        params["orderByFields"] = ",".join(group_by)
    if having is not None:
        params["having"] = having
        params["havingClause"] = having
    return params
