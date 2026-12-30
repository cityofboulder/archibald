from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import product
from typing import get_args
from urllib.parse import parse_qsl

import anyio
import geopandas as gpd
import httpx
import pandas as pd
import pytest
from pytest_mock import MockerFixture
from shapely.geometry import Point
from unittest.mock import AsyncMock

from archibald.auth import ArcGISAuth, PortalTokenAuth
from archibald.client import Client
from archibald.errors import handle_esri_errors
from archibald.exceptions import (
    ArcGISError,
    AuthorizationError,
    ServiceError,
    TokenRefreshError,
)
from archibald.models._literals import GeocodeStatus, ReverseGeocodeStatus
from archibald.models.geocode_result_item import GeocodeResultItem
from archibald.models.reverse_geocode_item import ReverseGeocodeItem
from archibald.models import (
    AttachmentCapabilities,
    AttachmentsResult,
    ApplyEditsResult,
    EditCapabilities,
    EditKind,
    EditResultItem,
    FieldsResult,
    ItemInfo,
    QueryCapabilities,
    QueryResult,
    ServiceInfo,
)
from archibald.models._literals import SpatialRel
from archibald.models.statistics import StatisticSpec, StatisticTuple
from archibald.serializers._coercions import CoercionIssue
from archibald.services.base import BaseService
from archibald._deprecations import deprecate_positional, deprecated_class_entry

ARCGIS_ONLINE_URL = "https://www.arcgis.com"
SERVER_ROOT_URL = "https://example.com/arcgis"
OTHER_SERVER_ROOT_URL = "https://gis.example.org/ags"
REST_SERVICES_URL = "https://example.com/arcgis/rest/services"
BASE_URL = "https://example.com/arcgis/rest/services/MyService/FeatureServer"
SERVICE_PATH = "services/MyService/FeatureServer"
MAP_SERVICE_PATH = "services/MyService/MapServer"
GEOCODE_SERVICE_PATH = "locators/City_Of_Boulder_Address_Locator/GeocodeServer"
# What Layer.from_url's error says a layer URL must end in.
LAYER_URL_TYPES = "ending in 'FeatureServer/<layer id>' or 'MapServer/<layer id>'"
# A {service}/layers response, its ids out of order as servers return them.
LAYERS_LISTING = {
    "layers": [
        {"id": 5, "name": "Transit", "type": "Group Layer", "fields": None},
        {
            "id": 2,
            "name": "Stops",
            "type": "Feature Layer",
            "geometryType": "esriGeometryPoint",
            "capabilities": "Query",
            "fields": [{"name": "OBJECTID", "type": "esriFieldTypeOID"}],
        },
    ],
    "tables": [
        {
            "id": 0,
            "name": "Riders",
            "type": "Table",
            "fields": [{"name": "RiderID", "type": "esriFieldTypeInteger"}],
        }
    ],
}
CITY_LOCATOR_PROPERTIES = {
    "MinimumCandidateScore": 70,
    "MinimumMatchScore": 75,
    "SuggestedBatchSize": 150,
    "MaxBatchSize": 500,
    "LocatorVersion": "11.0",
    "supportsBatchOutFields": "True",
}
WORLD_LOCATOR_PROPERTIES = {
    "MaxBatchSize": 1000,
    "SuggestedBatchSize": 150,
    "isAGOWorldLocator": True,
}
# WKT-only spatialReference of the Boulder County TRANSPORTATION locator (no WKID).
TRANSPORTATION_WKT = (
    'PROJCS["NAD_1983_HARN_StatePlane_Colorado_North_FIPS_0501",'
    'GEOGCS["GCS_North_American_1983_HARN",DATUM["D_North_American_1983_HARN",'
    'SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Lambert_Conformal_Conic"],'
    'PARAMETER["False_Easting",3000000.000316083],'
    'PARAMETER["False_Northing",999999.999996],PARAMETER["Central_Meridian",-105.5],'
    'PARAMETER["Standard_Parallel_1",39.71666666666667],'
    'PARAMETER["Standard_Parallel_2",40.78333333333333],'
    'PARAMETER["Latitude_Of_Origin",39.33333333333334],'
    'UNIT["Foot_US",0.3048006096012192]]'
)
STATUS_URL = f"{BASE_URL}/0/applyEdits/jobs/abc123"
# A two-folder services directory's JSON, by folder, None for the root.
DIRECTORY_BODIES = {
    None: {
        "folders": ["osmp", "parks"],
        "services": [{"name": "Locator", "type": "GeocodeServer"}],
    },
    "osmp": {
        "folders": [],
        "services": [{"name": "osmp/Trails", "type": "FeatureServer"}],
    },
    "parks": {
        "folders": [],
        "services": [{"name": "parks/Trees", "type": "MapServer"}],
    },
}
ITEM_ID = "0123456789abcdef0123456789abcdef"
GROUP_ID = "fedcba9876543210fedcba9876543210"
ITEM_MAP_SERVER_URL = "https://example.com/arcgis/rest/services/IT/Wifi/MapServer"
# pytest filter for the 1.x class-name warnings, in files that test those classes.
LEGACY_CLASS_WARNINGS = (
    "ignore:(Feature|Map)(Layer|Service) is deprecated|BaseLayer is deprecated"
    ":DeprecationWarning"
)
ITEM_PAGE_URL = f"https://gis.example.com/portal/home/item.html?id={ITEM_ID}"
AGOL_ITEM_PAGE_URL = f"https://org.maps.arcgis.com/home/item.html?id={ITEM_ID}"
ESRI_ITEM_ERROR = {"code": 1016, "description": "Setting of value for SITEGUID failed."}
ESRI_ROLLBACK_ERROR = {
    "code": 400,
    "extendedCode": -2146,
    "message": "Unable to complete operation.",
    "details": ["Operation rolled back.", "Setting of value for SITEGUID failed."],
}
OUTCOME_UNKNOWN_ERROR = {
    "code": -1,
    "description": "timed out",
    "exception": "ReadTimeout",
    "outcome_unknown": True,
}
CORE_FRAME_DTYPES = {
    "kind": "category",
    "status": "category",
    "object_id": "int64",
    "global_id": "string",
    "position": "Int64",
    "error_code": "Int64",
    "error_description": "string",
    "error_exception": "string",
    "error_outcome_unknown": "boolean",
    "error_status_url": "string",
}

DEFAULT_BATCHING_KWARGS = {
    "rollback_on_failure": True,
    "use_server_async": None,
    "max_batch_bytes": None,
    "poll_timeout": None,
}

DEFAULT_FILTER_KWARGS = {
    "geometry": None,
    "in_sr": None,
    "spatial_rel": None,
    "relation_param": None,
    "distance": None,
    "units": None,
}

# dateFieldsTimeReference values as servers send them.
DENVER_TIME_REFERENCE = {
    "timeZone": "Mountain Standard Time",
    "timeZoneIANA": "America/Denver",
    "respectsDaylightSaving": True,
}
UTC_TIME_REFERENCE = {
    "timeZone": "UTC",
    "timeZoneIANA": "Etc/UTC",
    "respectsDaylightSaving": False,
}
# An editFieldsInfo without its own time reference.
EDIT_FIELDS_INFO = {
    "creationDateField": "created_date",
    "creatorField": "created_user",
    "editDateField": "last_edited_date",
    "editorField": "last_edited_user",
}
_ADV_QUERY = "advancedQueryCapabilities"
_ADV_EDIT = "advancedEditingCapabilities"

CAPABILITY_FLAG_CASES = [
    (AttachmentCapabilities, "enabled", ("hasAttachments",)),
    (AttachmentCapabilities, "query", (_ADV_QUERY, "supportsQueryAttachments")),
    (
        AttachmentCapabilities,
        "query_count_only",
        (_ADV_QUERY, "supportsQueryAttachmentsCountOnly"),
    ),
    (
        AttachmentCapabilities,
        "query_order_by_fields",
        (_ADV_QUERY, "supportsQueryAttachmentsOrderByFields"),
    ),
    (EditCapabilities, "async_apply_edits", (_ADV_EDIT, "supportsAsyncApplyEdits")),
    (
        EditCapabilities,
        "rollback_on_failure",
        ("supportsRollbackOnFailureParameter",),
    ),
    (QueryCapabilities, "distinct", (_ADV_QUERY, "supportsDistinct")),
    (QueryCapabilities, "having_clause", (_ADV_QUERY, "supportsHavingClause")),
    (
        QueryCapabilities,
        "pagination_on_aggregated_queries",
        (_ADV_QUERY, "supportsPaginationOnAggregatedQueries"),
    ),
    (
        QueryCapabilities,
        "percentile_statistics",
        (_ADV_QUERY, "supportsPercentileStatistics"),
    ),
    (
        QueryCapabilities,
        "query_with_distance",
        (_ADV_QUERY, "supportsQueryWithDistance"),
    ),
    (
        QueryCapabilities,
        "returning_query_extent",
        (_ADV_QUERY, "supportsReturningQueryExtent"),
    ),
    (QueryCapabilities, "statistics", (_ADV_QUERY, "supportsStatistics")),
]
CAPABILITY_FLAG_IDS = [
    f"{cls.__name__}.{field}" for cls, field, _ in CAPABILITY_FLAG_CASES
]

DEPRECATED_ATTACHMENT_ACCESSORS = [
    ("supports_attachments", ("hasAttachments",), "enabled"),
    (
        "supports_query_attachments",
        (_ADV_QUERY, "supportsQueryAttachments"),
        "query",
    ),
    (
        "supports_query_attachments_count_only",
        (_ADV_QUERY, "supportsQueryAttachmentsCountOnly"),
        "query_count_only",
    ),
    (
        "supports_query_attachments_order_by_fields",
        (_ADV_QUERY, "supportsQueryAttachmentsOrderByFields"),
        "query_order_by_fields",
    ),
]
DEPRECATED_ATTACHMENT_ACCESSOR_IDS = [a for a, _, _ in DEPRECATED_ATTACHMENT_ACCESSORS]
DEPRECATED_EDIT_ACCESSORS = [
    ("supports_apply_edits", {"capabilities": "Query,Editing"}, "apply_edits"),
    (
        "supports_async_apply_edits",
        {"advancedEditingCapabilities": {"supportsAsyncApplyEdits": True}},
        "async_apply_edits",
    ),
    (
        "supports_rollback_on_failure",
        {"supportsRollbackOnFailureParameter": True},
        "rollback_on_failure",
    ),
    ("supports_update", {"capabilities": "Query,Update"}, "update"),
]
DEPRECATED_EDIT_ACCESSOR_IDS = [a for a, _, _ in DEPRECATED_EDIT_ACCESSORS]

SHAPE_CLASS_TYPES = {
    "point": "esriGeometryPoint",
    "multipoint": "esriGeometryMultipoint",
    "line": "esriGeometryPolyline",
    "polygon": "esriGeometryPolygon",
}

NEVER_MATCHING_SPATIAL_RELS = {
    ("touches", "point", "point"),
    ("touches", "point", "multipoint"),
    ("touches", "multipoint", "point"),
    ("touches", "multipoint", "multipoint"),
    ("overlaps", "point", "point"),
    ("overlaps", "point", "multipoint"),
    ("overlaps", "point", "line"),
    ("overlaps", "point", "polygon"),
    ("overlaps", "multipoint", "point"),
    ("overlaps", "multipoint", "line"),
    ("overlaps", "multipoint", "polygon"),
    ("overlaps", "line", "point"),
    ("overlaps", "line", "multipoint"),
    ("overlaps", "line", "polygon"),
    ("overlaps", "polygon", "point"),
    ("overlaps", "polygon", "multipoint"),
    ("overlaps", "polygon", "line"),
    ("crosses", "point", "point"),
    ("crosses", "point", "multipoint"),
    ("crosses", "point", "line"),
    ("crosses", "point", "polygon"),
    ("crosses", "multipoint", "point"),
    ("crosses", "multipoint", "multipoint"),
    ("crosses", "line", "point"),
    ("crosses", "polygon", "point"),
    ("crosses", "polygon", "polygon"),
    ("within", "line", "point"),
    ("within", "line", "multipoint"),
    ("within", "polygon", "point"),
    ("within", "polygon", "multipoint"),
    ("within", "polygon", "line"),
    ("contains", "point", "line"),
    ("contains", "point", "polygon"),
    ("contains", "multipoint", "line"),
    ("contains", "multipoint", "polygon"),
    ("contains", "line", "polygon"),
}
"""(spatial_rel, query class, layer class) combinations that can never match."""


AnyClient = PortalTokenAuth | Client


class MinimalService(BaseService):
    """Minimal BaseService subclass for testing."""

    _service_types = ("FeatureServer",)


class StaticTokenAuth(ArcGISAuth):
    """Minimal ArcGISAuth implementation for testing. Returns a static token with no I/O.

    portal_url and server_url default to None, like the ArcGISAuth base; pass
    one to stand in for an auth backed by a portal or a standalone server.
    """

    def __init__(
        self,
        token: str,
        portal_url: str | None = None,
        server_url: str | None = None,
    ) -> None:
        self._token = token
        self._portal_url = portal_url
        self._server_url = server_url

    @property
    def portal_url(self) -> str | None:
        """Return the portal URL provided at construction, if any."""
        return self._portal_url

    @property
    def server_url(self) -> str | None:
        """Return the server URL provided at construction, if any."""
        return self._server_url

    async def get_token(self) -> str:
        """Return the static token provided at construction."""
        return self._token

    async def force_refresh(self) -> None:
        """No-op: static token never needs refreshing."""


class DeprecatedTarget:
    """Stand-in for a 1.x class whose construction warns via deprecated_class_entry."""

    _deprecation_message = "DeprecatedTarget is deprecated"

    @deprecated_class_entry
    def __init__(self, nested: bool = False) -> None:
        """Build the target; with *nested*, build another inside the call."""
        if nested:
            DeprecatedTarget()

    @classmethod
    @deprecated_class_entry
    async def build(cls) -> DeprecatedTarget:
        """Build a target from an async factory, which builds a nested one."""
        return cls(nested=True)

    @classmethod
    @deprecated_class_entry
    def fail(cls) -> None:
        """Raise inside a deprecated call."""
        raise ValueError("boom")


class LegacyPositionalTarget:
    """Stand-in for a layer whose method keeps query()'s legacy positional args."""

    @deprecate_positional(
        "out_fields", "return_geometry", "out_sr", "apply_coded_values"
    )
    async def method(
        self,
        where: str = "1=1",
        *,
        out_fields: list[str] | str | None = None,
        return_geometry: bool = True,
        out_sr: int | str | None = None,
        apply_coded_values: bool = False,
    ) -> dict:
        """Return the arguments as received."""
        return {
            "where": where,
            "out_fields": out_fields,
            "return_geometry": return_geometry,
            "out_sr": out_sr,
            "apply_coded_values": apply_coded_values,
        }


class NonRecoverableSignal(BaseException):
    """BaseException stand-in for cancellation, which operations must not swallow."""


def make_query_result(
    features: list[dict],
    fields: FieldsResult,
    *,
    geojson: bool = True,
    crs: int | None = None,
) -> QueryResult:
    """Create a QueryResult for use in tests."""
    return QueryResult(features=features, fields=fields, geojson=geojson, crs=crs)


def make_feature(
    objectid: int,
    name: str = "Feature",
    x: float = 0.0,
    y: float = 0.0,
) -> dict:
    """Create a minimal GeoJSON Feature dict for use in tests."""
    return {
        "type": "Feature",
        "properties": {"OBJECTID": objectid, "Name": name},
        "geometry": {"type": "Point", "coordinates": [x, y]},
    }


def make_response(body: dict, *, status_code: int = 200) -> httpx.Response:
    """Create a minimal httpx.Response with a JSON body for use in tests."""
    response = httpx.Response(status_code, json=body)
    response.request = httpx.Request("GET", "https://example.com")
    return response


def make_token_response(
    token: str = "test-token",
    expires: int | None = None,
) -> httpx.Response:
    """Create a mock ESRI generateToken response with a token and expiry in milliseconds."""
    expires = expires or int((time.time() + 3600) * 1000)
    return make_response({"token": token, "expires": expires})


def make_item_json(**overrides) -> dict:
    """Create item JSON shaped like a captured content/items/{id} response.

    Keyword arguments replace or add top-level keys (ESRI names, e.g.
    ``licenseInfo=None``).
    """
    body = {
        "id": ITEM_ID,
        "owner": "publisher",
        "created": 1703199285820,
        "modified": 1703199656295,
        "title": "Wifi Coverage",
        "type": "Map Service",
        "typeKeywords": ["ArcGIS Server", "Data", "Map Service"],
        "description": (
            '<DIV STYLE="text-align:Left"><P><SPAN>Free public Wi-Fi.</SPAN></P>'
            "<P><SPAN /></P><P><SPAN>More </SPAN>"
            '<A href="https://example.com/wifi"><SPAN>here</SPAN></A>.</P></DIV>'
        ),
        "tags": ["IT", "WiFi"],
        "snippet": "The coverage area of the public Wi-Fi network.",
        "url": ITEM_MAP_SERVER_URL,
        "access": "public",
        "accessInformation": None,
        "licenseInfo": "",
        "classification": None,
        "scoreCompleteness": 78,
        "categories": ["/Categories/Utilities"],
        "privateUrl": None,
        "groupDesignations": None,
    }
    body.update(overrides)
    return body


def make_item_info(**overrides) -> ItemInfo:
    """Create an ItemInfo from make_item_json(**overrides)."""
    return ItemInfo._from_esri(make_item_json(**overrides))


def make_group_json(**overrides) -> dict:
    """Create one group's JSON shaped like a captured content/items/{id}/groups entry.

    Keyword arguments replace or add top-level keys (ESRI names).
    """
    body = {
        "id": GROUP_ID,
        "title": "Open Data",
        "isInvitationOnly": False,
        "owner": "publisher",
        "description": "<b>Do not delete this group.</b>",
        "snippet": "Shared <i>open</i> datasets.",
        "tags": ["Hub Group", "Open Data"],
        "typeKeywords": [],
        "created": 1587488652000,
        "modified": 1707501680000,
        "access": "public",
    }
    body.update(overrides)
    return body


def make_locator_json(**overrides) -> dict:
    """Create one portals/self locator entry, as an Enterprise portal lists it.

    Keyword arguments replace or add top-level keys (ESRI names).
    """
    entry = {
        "name": "City Locator",
        "singleLineFieldName": "SingleLine",
        "url": f"{REST_SERVICES_URL}/locators/City/GeocodeServer",
        "suggest": True,
        "itemId": "02a85862b3fe4ef5b8c8ef9ea33566de",
        "placefinding": True,
        "batch": True,
        "ordinal": 0,
    }
    return entry | overrides


def make_groups_portal(
    titles: dict[str, str],
    *,
    delays: dict[str, float] | None = None,
    failing_id: str | None = None,
):
    """Create a response_body function that answers like a portal's item groups.

    Args:
        titles: The title of each item's one group, by item id.
        delays: Seconds to wait before answering, by item id.
        failing_id: Id of an item answered with an ESRI error.
    """

    async def respond(request: httpx.Request) -> dict:
        item_id = request.url.path.split("/")[-2]
        await anyio.sleep((delays or {}).get(item_id, 0))
        if item_id == failing_id:
            return {"error": {"code": 400, "message": "Item does not exist."}}
        return {"other": [make_group_json(title=titles[item_id])]}

    return respond


def make_service_info(name: str, type_: str = "FeatureServer") -> ServiceInfo:
    """Create a ServiceInfo on REST_SERVICES_URL, its folder taken from *name*."""
    return ServiceInfo(
        name=name,
        type=type_,
        folder=name.rpartition("/")[0] or None,
        url=f"{REST_SERVICES_URL}/{name}/{type_}",
    )


def make_directory_server(bodies: dict[str | None, dict]):
    """Create a response_body function that answers like a services directory.

    Args:
        bodies: The JSON each folder answers with, None for the root. An
            ``{"error": ...}`` body makes the folder fail.
    """
    services_path = httpx.URL(REST_SERVICES_URL).path

    async def respond(request: httpx.Request) -> dict:
        folder = request.url.path.removeprefix(services_path).strip("/")
        return bodies[folder or None]

    return respond


def make_fetch(
    *,
    delays: dict[str, float] | None = None,
    errors: dict[str, Exception] | None = None,
):
    """Create an async function that returns its argument upper-cased.

    Args:
        delays: Seconds to wait before finishing, by argument.
        errors: Exceptions to raise instead of returning, by argument.
    """

    async def fetch(item: str) -> str:
        await anyio.sleep((delays or {}).get(item, 0))
        if errors and item in errors:
            raise errors[item]
        return item.upper()

    return fetch


def make_search_portal(
    total: int,
    *,
    org_id: str | None = "abc123",
    delays: dict[int, float] | None = None,
    failing_start: int | None = None,
):
    """Create a response_body function that answers like a portal with *total* hits.

    The hits are titled "Item 1" to "Item <total>", in order.

    Args:
        total: How many items match any search.
        org_id: The id in portals/self; None leaves it out.
        delays: Seconds to wait before answering, by the page's ``start``.
        failing_start: ``start`` of a page answered with an ESRI error.
    """

    async def respond(request: httpx.Request) -> dict:
        if request.url.path.endswith("/portals/self"):
            return {} if org_id is None else {"id": org_id}
        start = int(request.url.params["start"])
        num = int(request.url.params["num"])
        await anyio.sleep((delays or {}).get(start, 0))
        if start == failing_start:
            return {"error": {"code": 500, "message": "Search failed."}}
        end = min(start + num - 1, total)
        return {
            "total": total,
            "start": start,
            "num": num,
            "nextStart": end + 1 if end < total else -1,
            "results": [
                make_item_json(id=f"{n:032x}", title=f"Item {n}")
                for n in range(start, end + 1)
            ],
        }

    return respond


def get_search_windows(requests: list[httpx.Request]) -> list[tuple[int, int]]:
    """Return each search request's (start, num), sorted by start."""
    return sorted(
        (int(request.url.params["start"]), int(request.url.params["num"]))
        for request in requests
        if request.url.path.endswith("/search")
    )


def make_layer_metadata(
    *,
    capabilities: str = "Query",
    supported_spatial_relationships: list[str] | None = None,
    supports_query_with_distance: bool = True,
    supports_returning_query_extent: bool = True,
    supports_distinct: bool = True,
    supports_statistics: bool = True,
    supports_having_clause: bool = True,
    supports_percentile_statistics: bool = True,
    supports_pagination_on_aggregated_queries: bool = True,
    has_attachments: bool = True,
    supports_query_attachments: bool = True,
    supports_query_attachments_count_only: bool = True,
    supports_query_attachments_order_by_fields: bool = True,
    geometry_type: str | None = "esriGeometryPolygon",
    fields: list[dict] | None = None,
    date_fields_time_reference: dict | None = None,
    edit_fields_info: dict | None = None,
    dates_in_unknown_timezone: bool | None = None,
) -> dict:
    """Layer metadata JSON for the query capability and metadata accessors.

    Args:
        capabilities: The layer's comma-separated capabilities string.
        supported_spatial_relationships: Advertised esriSpatialRel* names, or
            None to omit the key (not advertised).
        supports_query_with_distance: advancedQueryCapabilities flag.
        supports_returning_query_extent: advancedQueryCapabilities flag.
        supports_distinct: advancedQueryCapabilities flag.
        supports_statistics: advancedQueryCapabilities flag.
        supports_having_clause: advancedQueryCapabilities flag.
        supports_percentile_statistics: advancedQueryCapabilities flag.
        supports_pagination_on_aggregated_queries: advancedQueryCapabilities
            flag.
        has_attachments: Root hasAttachments flag.
        supports_query_attachments: advancedQueryCapabilities flag.
        supports_query_attachments_count_only: advancedQueryCapabilities flag.
        supports_query_attachments_order_by_fields: advancedQueryCapabilities
            flag.
        geometry_type: The layer's esriGeometry* type, or None to omit the
            key (a table).
        fields: Field definitions, or None to omit the key.
        date_fields_time_reference: The layer's dateFieldsTimeReference, or
            None to omit the key.
        edit_fields_info: The editFieldsInfo, or None to omit the key (editor
            tracking off).
        dates_in_unknown_timezone: The datesInUnknownTimezone flag, or None to
            omit the key.

    Returns:
        Metadata dict as returned by GET on the layer endpoint.
    """
    metadata = {
        "capabilities": capabilities,
        "hasAttachments": has_attachments,
        "advancedQueryCapabilities": {
            "supportsQueryWithDistance": supports_query_with_distance,
            "supportsReturningQueryExtent": supports_returning_query_extent,
            "supportsDistinct": supports_distinct,
            "supportsStatistics": supports_statistics,
            "supportsHavingClause": supports_having_clause,
            "supportsPercentileStatistics": supports_percentile_statistics,
            "supportsPaginationOnAggregatedQueries": (
                supports_pagination_on_aggregated_queries
            ),
            "supportsQueryAttachments": supports_query_attachments,
            "supportsQueryAttachmentsCountOnly": supports_query_attachments_count_only,
            "supportsQueryAttachmentsOrderByFields": (
                supports_query_attachments_order_by_fields
            ),
        },
    }
    if geometry_type is not None:
        metadata["geometryType"] = geometry_type
    if supported_spatial_relationships is not None:
        metadata["supportedSpatialRelationships"] = supported_spatial_relationships
    optional = {
        "fields": fields,
        "dateFieldsTimeReference": date_fields_time_reference,
        "editFieldsInfo": edit_fields_info,
        "datesInUnknownTimezone": dates_in_unknown_timezone,
    }
    metadata.update({k: v for k, v in optional.items() if v is not None})
    return metadata


def make_edit_capabilities(
    *,
    apply_edits: bool = True,
    async_apply_edits: bool = False,
    rollback_on_failure: bool = True,
    update: bool = True,
) -> EditCapabilities:
    """EditCapabilities for an editable layer without async applyEdits.

    Args:
        apply_edits: Whether applyEdits is supported.
        async_apply_edits: Whether async applyEdits is supported.
        rollback_on_failure: Whether rollbackOnFailure=False is supported.
        update: Whether updates are supported.

    Returns:
        The capabilities, with any flag overridden.
    """
    return EditCapabilities(
        apply_edits=apply_edits,
        async_apply_edits=async_apply_edits,
        rollback_on_failure=rollback_on_failure,
        update=update,
    )


def make_flag_metadata(path: tuple[str, ...], value: object) -> dict:
    """Layer metadata holding a single value at a nested key path.

    Args:
        path: Keys from the metadata root to the value, e.g.
            ``("advancedQueryCapabilities", "supportsDistinct")``.
        value: The value stored at the end of the path.

    Returns:
        Metadata dict with only that path set.
    """
    metadata: dict = {path[-1]: value}
    for key in reversed(path[:-1]):
        metadata = {key: metadata}
    return metadata


def make_candidate(
    address: str = "1777 Broadway, Boulder, Colorado, 80302",
    *,
    score: float = 100,
    location: dict | None = {"x": -105.28, "y": 40.02},
    attributes: dict | None = None,
) -> dict:
    """One findAddressCandidates candidate, as the City locator returns it.

    Pass ``location=None`` to leave the location out.
    """
    candidate = {"address": address, "score": score, "attributes": attributes or {}}
    if location is not None:
        candidate["location"] = location
    return candidate


def make_batch_location(result_id: int, status: str = "M", **fields) -> dict:
    """One geocodeAddresses location, as the City locator returns it.

    Args:
        result_id: The ``OBJECTID`` of the record it answers.
        status: ``"M"``, ``"T"`` or ``"U"``. ``"U"`` has a blank address, a
            score of 0 and no location unless *fields* says otherwise.
        **fields: Passed to ``make_candidate``; *attributes* are added to
            ``ResultID`` and ``Status``.
    """
    if status == "U":
        fields = {"address": "", "score": 0, "location": None} | fields
    attributes = {"ResultID": result_id, "Status": status}
    attributes |= fields.pop("attributes", {})
    return make_candidate(**fields, attributes=attributes)


def make_geocode_post(
    *, failing: dict[int, Exception] | None = None, missing: Sequence[int] = ()
):
    """Create a client.post side effect that answers geocodeAddresses.

    Each record matches its own one-line address in capitals. The locations
    come back in reverse order, since servers don't keep the order sent.

    Args:
        failing: The error to raise for a request holding the record with
            this ``OBJECTID``.
        missing: ``OBJECTID`` of each record to leave out of the response.
    """

    errors = failing or {}

    async def post(*, endpoint: str, data: dict) -> httpx.Response:
        """Answer one request."""
        records = [r["attributes"] for r in json.loads(data["addresses"])["records"]]
        for record in records:
            if record["OBJECTID"] in errors:
                raise errors[record["OBJECTID"]]
        return make_response(
            {
                "spatialReference": {"wkid": 4326, "latestWkid": 4326},
                "locations": [
                    make_batch_location(
                        r["OBJECTID"],
                        address=r["SingleLine"].upper(),
                        attributes={"City": "Boulder"},
                    )
                    for r in reversed(records)
                    if r["OBJECTID"] not in missing
                ],
            }
        )

    return post


def make_geocode_item(
    position: int = 0, status: GeocodeStatus = "matched", **fields
) -> GeocodeResultItem:
    """One batch geocode item, without a location unless *fields* gives one."""
    defaults: dict = {"x": None, "y": None, "crs": None}
    return GeocodeResultItem(position=position, status=status, **(defaults | fields))


def make_reverse_item(
    position: int = 0, status: ReverseGeocodeStatus = "matched", **fields
) -> ReverseGeocodeItem:
    """One reverse geocode item, without a location unless *fields* gives one."""
    defaults: dict = {"x": None, "y": None, "crs": None}
    return ReverseGeocodeItem(position=position, status=status, **(defaults | fields))


def make_reverse_post(*, failing: dict[float, Exception] | None = None):
    """Create a client.post side effect that answers reverseGeocode.

    Each point finds an address numbered with its own x: x=1777 finds
    ``"1777 Broadway"``.

    Args:
        failing: The error to raise for the point with this x.
    """
    errors = failing or {}

    async def post(*, endpoint: str, data: dict) -> httpx.Response:
        """Answer one request."""
        point = json.loads(data["location"])
        if point["x"] in errors:
            raise errors[point["x"]]
        return make_response(
            {
                "address": {
                    "Match_addr": f"{point['x']:.0f} Broadway",
                    "City": "Boulder",
                },
                "location": {
                    "x": point["x"],
                    "y": point["y"],
                    "spatialReference": {"wkid": 102653, "latestWkid": 2231},
                },
            }
        )

    return post


def make_geocode_metadata(
    capabilities: str | None = "Geocode,ReverseGeocode,Suggest",
    locator_properties: dict | None = CITY_LOCATOR_PROPERTIES,
    categories: list[dict] | None = None,
    single_line_field: str | None = "SingleLine",
    address_fields: tuple[str, ...] | None = ("Address", "City", "Region", "Postal"),
    candidate_fields: tuple[str, ...] | None = ("Match_addr", "Addr_type", "City"),
) -> dict:
    """GeocodeServer metadata modeled on the City locator capture.

    The field arguments are names; every field is a string field. Pass None for
    any argument to leave that key out entirely.
    """

    def string_field(name: str) -> dict:
        """Return a string field's definition."""
        return {"name": name, "type": "esriFieldTypeString"}

    metadata: dict = {"spatialReference": {"wkid": 2876, "latestWkid": 2876}}
    if single_line_field is not None:
        metadata["singleLineAddressField"] = string_field(single_line_field)
    if address_fields is not None:
        metadata["addressFields"] = [string_field(name) for name in address_fields]
    if candidate_fields is not None:
        metadata["candidateFields"] = [string_field(name) for name in candidate_fields]
    if capabilities is not None:
        metadata["capabilities"] = capabilities
    if locator_properties is not None:
        metadata["locatorProperties"] = dict(locator_properties)
    if categories is not None:
        metadata["categories"] = categories
    return metadata


def make_first_page(
    start: int, size: int, *, exceeded: bool = True, in_properties: bool = False
) -> dict:
    """Create a first query response holding OBJECTIDs start..start+size-1.

    ``in_properties`` puts exceededTransferLimit under ``properties``, as
    f=geojson responses do, instead of at the top level.
    """
    data: dict = {"features": [make_feature(oid) for oid in range(start, start + size)]}
    if in_properties:
        data["properties"] = {"exceededTransferLimit": exceeded}
    else:
        data["exceededTransferLimit"] = exceeded
    return data


def make_paging_side_effect(
    total: int,
    *,
    first_page: dict | None = None,
    ids: list[int] | None = None,
    deleted: frozenset[int] = frozenset(),
    failing: dict[int, Exception] | None = None,
    transfer_limit: int | None = None,
    in_properties: bool = False,
):
    """Create a client.post side effect simulating a layer of ``total`` rows.

    Ids requests return ``ids`` (default ``0..total-1``, in that order);
    objectIds requests return one feature per requested id, in request
    order, skipping ``deleted`` ids. An objectIds request that includes a
    ``failing`` id raises that id's exception. An objectIds request for more
    than ``transfer_limit`` ids returns only the first ``transfer_limit``
    features with exceededTransferLimit set, under ``properties`` when
    ``in_properties`` is set. When ``first_page`` is given, the first request
    returns it instead.
    """
    pending = [] if first_page is None else [first_page]
    snapshot = list(range(total)) if ids is None else ids
    failing = failing or {}

    def side_effect(endpoint: str, *, data: dict, **kwargs):
        if pending:
            return make_response(pending.pop())
        if data.get("returnIdsOnly") == "true":
            return make_response(
                {"objectIdFieldName": "OBJECTID", "objectIds": snapshot}
            )
        chunk = [int(oid) for oid in data["objectIds"].split(",")]
        for oid in chunk:
            if oid in failing:
                raise failing[oid]
        if transfer_limit is not None and len(chunk) > transfer_limit:
            features = [make_feature(oid) for oid in chunk[:transfer_limit]]
            if in_properties:
                return make_response(
                    {
                        "features": features,
                        "properties": {"exceededTransferLimit": True},
                    }
                )
            return make_response({"features": features, "exceededTransferLimit": True})
        return make_response(
            {"features": [make_feature(oid) for oid in chunk if oid not in deleted]}
        )

    return side_effect


def make_edited_query_route(names: list[str], *, deleted_after_first: int):
    """Create a respx f=json /query side effect for a layer edited after page 1.

    The layer holds one row per name, with OBJECTIDs 1..len(names). The first
    request returns the first row alone with exceededTransferLimit set, then
    deletes the row whose OBJECTID is ``deleted_after_first``. Later requests
    see the edited layer: ids requests return its OBJECTIDs, count requests
    its size, objectIds requests its matching rows, and any other request
    the resultOffset / resultRecordCount slice of it, as offset paging would
    see it.
    """
    rows = [
        {"attributes": {"OBJECTID": oid, "Name": name}}
        for oid, name in enumerate(names, start=1)
    ]
    first = True

    def side_effect(request: httpx.Request) -> httpx.Response:
        nonlocal first, rows
        params = dict(parse_qsl(request.content.decode()))
        if first:
            first = False
            page = {"features": rows[:1], "exceededTransferLimit": True}
            rows = [
                r for r in rows if r["attributes"]["OBJECTID"] != deleted_after_first
            ]
            return httpx.Response(200, json=page)
        if params.get("returnIdsOnly") == "true":
            oids = [r["attributes"]["OBJECTID"] for r in rows]
            return httpx.Response(200, json={"objectIds": oids})
        if params.get("returnCountOnly") == "true":
            return httpx.Response(200, json={"count": len(rows)})
        if "objectIds" in params:
            ids = {int(oid) for oid in params["objectIds"].split(",")}
            chunk = [r for r in rows if r["attributes"]["OBJECTID"] in ids]
            return httpx.Response(200, json={"features": chunk})
        start = int(params.get("resultOffset", 0))
        stop = start + int(params.get("resultRecordCount", len(rows)))
        return httpx.Response(200, json={"features": rows[start:stop]})

    return side_effect


def make_aggregate_page(
    names: list[str], *, exceeded: bool = False, fields: list[dict] | None = None
) -> dict:
    """Create an f=json aggregated-query page with one Name row per name.

    Args:
        names: Name value of each row, in order.
        exceeded: Whether the page sets exceededTransferLimit.
        fields: Field definitions for the page's ``fields`` array, or None to
            omit the key.

    Returns:
        Response JSON with attribute-only features.
    """
    page: dict = {"features": [{"attributes": {"Name": name}} for name in names]}
    if exceeded:
        page["exceededTransferLimit"] = True
    if fields is not None:
        page["fields"] = fields
    return page


def epoch_ms(text: str) -> int:
    """Epoch ms of an ISO 8601 date-time read as UTC.

    Args:
        text: A date-time without offset, e.g. ``"2024-03-05T13:45:30.499"``.

    Returns:
        Milliseconds since 1970-01-01 UTC.
    """
    instant = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
    return (instant - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(
        milliseconds=1
    )


def make_statistics_page(rows: list[dict], fields: list[dict] | None = None) -> dict:
    """Create an f=json statistics response page.

    Args:
        rows: Attributes of each row, in order.
        fields: Field definitions for the page's ``fields`` array, or None to
            omit the key.

    Returns:
        Response JSON with one attribute-only feature per row.
    """
    page: dict = {"features": [{"attributes": row} for row in rows]}
    if fields is not None:
        page["fields"] = fields
    return page


def make_specs(stats: dict[str, StatisticTuple]) -> list[StatisticSpec]:
    """Build statistic specs from a stats dict, as ``BaseLayer`` does.

    Args:
        stats: Output name → statistic tuple.

    Returns:
        One spec per output, in stats order.
    """
    return [StatisticSpec(name, *spec) for name, spec in stats.items()]  # type: ignore


def make_fields_result(names: list[str]) -> FieldsResult:
    """Create a FieldsResult of String fields with the given names.

    Args:
        names: Field names, in order.

    Returns:
        FieldsResult with one ``esriFieldTypeString`` field per name.
    """
    return FieldsResult(
        fields=[{"name": name, "type": "esriFieldTypeString"} for name in names]
    )


def get_request_bodies(post_mock, key: str) -> list[dict]:
    """Return the body of every request on ``post_mock`` that sends ``key``."""
    return [
        call.kwargs["data"]
        for call in post_mock.call_args_list
        if key in call.kwargs["data"]
    ]


def make_edit_result_item(
    object_id: int,
    *,
    success: bool = True,
    global_id: str | None = None,
    error: dict | None = None,
    kind: EditKind | None = None,
    position: int | None = None,
) -> EditResultItem:
    """Create an EditResultItem for use in tests."""
    return EditResultItem(
        object_id=object_id,
        global_id=global_id,
        success=success,
        error=error,
        kind=kind,
        position=position,
    )


def make_apply_edits_result(
    adds: list[EditResultItem] | None = None,
    updates: list[EditResultItem] | None = None,
    deletes: list[EditResultItem] | None = None,
    *,
    inputs: dict[EditKind, pd.DataFrame] | None = None,
) -> ApplyEditsResult:
    """Create an ApplyEditsResult the way applyEdits builds one.

    Each item is copied with ``kind`` set from the list it is passed in, as
    ``ApplyEditsOperation.execute`` does; the passed items are not modified.
    """

    def tagged(items: list[EditResultItem] | None, kind: EditKind) -> list:
        """Copies of ``items`` with ``kind`` set."""
        return [replace(item, kind=kind) for item in items or []]

    return ApplyEditsResult(
        add_results=tagged(adds, "adds"),
        update_results=tagged(updates, "updates"),
        delete_results=tagged(deletes, "deletes"),
        _inputs=inputs or {},
    )


def make_single_kind_result(
    kind: EditKind, items: list[EditResultItem]
) -> ApplyEditsResult:
    """Create an ApplyEditsResult whose only items are ``items``, all of ``kind``."""
    return make_apply_edits_result(
        adds=items if kind == "adds" else None,
        updates=items if kind == "updates" else None,
        deletes=items if kind == "deletes" else None,
    )


def make_geo_frame(
    n: int, *, crs: str = "EPSG:4326", geometry_name: str = "geometry"
) -> gpd.GeoDataFrame:
    """Create an ``n``-row point GeoDataFrame with a ``name`` column (f0, f1, ...)."""
    gdf = gpd.GeoDataFrame(
        {"name": [f"f{i}" for i in range(n)]},
        geometry=[Point(i, i) for i in range(n)],
        crs=crs,
    )
    return gdf.rename_geometry(geometry_name) if geometry_name != "geometry" else gdf


def positions_by_kind(result: ApplyEditsResult) -> tuple[list, list, list]:
    """Item positions in each of the result's add, update, and delete lists."""
    return (
        [i.position for i in result.add_results],
        [i.position for i in result.update_results],
        [i.position for i in result.delete_results],
    )


def make_esri_apply_edits_response(
    add_ids: list[int] | None = None,
    update_ids: list[int] | None = None,
    delete_ids: list[int] | None = None,
) -> dict:
    """Build a raw ESRI applyEdits response dict for use in tests.

    Each ID list is expanded into success=True result dicts in the format
    expected by ApplyEditsResult._from_esri_response.

    Args:
        add_ids: OBJECTIDs for simulated add results.
        update_ids: OBJECTIDs for simulated update results.
        delete_ids: OBJECTIDs for simulated delete results.

    Returns:
        Dict with addResults, updateResults, and deleteResults keys.
    """

    def _items(ids: list[int]) -> list[dict]:
        return [
            {"objectId": oid, "success": True, "globalId": None, "error": None}
            for oid in ids
        ]

    body: dict = {}
    if add_ids:
        body["addResults"] = _items(add_ids)
    if update_ids:
        body["updateResults"] = _items(update_ids)
    if delete_ids:
        body["deleteResults"] = _items(delete_ids)
    return body


def make_attachment_result_item(
    object_id: int,
    *,
    success: bool = True,
    global_id: str | None = None,
    error: dict | None = None,
) -> EditResultItem:
    """Create an EditResultItem representing an attachment result for use in tests."""
    return EditResultItem(
        object_id=object_id,
        global_id=global_id,
        success=success,
        error=error,
    )


def make_attachments_result(
    results: list[EditResultItem] | None = None,
) -> AttachmentsResult:
    """Create an AttachmentsResult for use in tests."""
    return AttachmentsResult(results=results or [])


def make_esri_add_attachment_response(
    object_id: int,
    *,
    success: bool = True,
) -> dict:
    """Build a raw ESRI addAttachment response dict for use in tests.

    Args:
        object_id: Attachment OID returned by the server.
        success: Whether the attachment operation succeeded.

    Returns:
        Dict with addAttachmentResult key in the format expected by
        EditResultItem._from_esri.
    """
    return {
        "addAttachmentResult": {
            "objectId": object_id,
            "globalId": None,
            "success": success,
            "error": None,
        }
    }


def make_esri_update_attachment_response(
    object_id: int,
    *,
    success: bool = True,
) -> dict:
    """Build a raw ESRI updateAttachment response dict for use in tests.

    Args:
        object_id: Attachment OID returned by the server.
        success: Whether the attachment operation succeeded.

    Returns:
        Dict with updateAttachmentResult key in the format expected by
        EditResultItem._from_esri.
    """
    return {
        "updateAttachmentResult": {
            "objectId": object_id,
            "globalId": None,
            "success": success,
            "error": None,
        }
    }


def make_arcgis_error(
    exc_class: type[ArcGISError] = AuthorizationError,
    code: int = 403,
    message: str = "Unsupported attachment type.",
) -> ArcGISError:
    """Build an ArcGISError the way parse_esri_error does, for use in tests.

    Args:
        exc_class: ArcGISError subclass to instantiate.
        code: ESRI error code.
        message: ESRI error message.

    Returns:
        Exception whose ``raw_response`` is the full ``{"error": {...}}`` envelope.
    """
    return exc_class(
        code=code,
        message=message,
        raw_response={"error": {"code": code, "message": message}},
    )


def make_http_status_error(status_code: int) -> httpx.HTTPStatusError:
    """Build an httpx.HTTPStatusError the way ``raise_for_status`` does.

    Args:
        status_code: HTTP status code carried by the error's response.

    Returns:
        HTTPStatusError with a matching request and response attached.
    """
    request = httpx.Request("POST", "https://example.com")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"HTTP {status_code}", request=request, response=response
    )


def make_rejecting_post(
    rejected_filenames: set[str],
    exc: Exception,
    success_body: dict,
):
    """Build an async ``client.post`` side effect that rejects chosen filenames.

    Args:
        rejected_filenames: Multipart attachment filenames that should raise.
        exc: Exception raised for a rejected filename.
        success_body: JSON body returned for every other filename.

    Returns:
        Async callable usable as ``client.post.side_effect``.
    """

    async def post(*, endpoint: str, files: dict, **kwargs) -> httpx.Response:
        """Raise exc for rejected filenames, otherwise return success_body."""
        if files["attachment"][0] in rejected_filenames:
            raise exc
        return make_response(success_body)

    return post


def make_delete_post_failing_for(failing_oids: set[int], exc: Exception):
    """Build an async ``client.post`` side effect for deleteAttachments calls.

    Args:
        failing_oids: Feature OBJECTIDs whose request should raise.
        exc: Exception raised for a failing OBJECTID.

    Returns:
        Async callable usable as ``client.post.side_effect``. Requests for other
        OBJECTIDs succeed for every attachment ID in the request.
    """

    async def post(*, endpoint: str, data: dict, **kwargs) -> httpx.Response:
        """Raise exc for failing OBJECTIDs, otherwise report every ID deleted."""
        if int(endpoint.split("/")[-2]) in failing_oids:
            raise exc
        att_ids = [int(i) for i in data["attachmentIds"].split(",")]
        return make_response(make_esri_delete_attachments_response(att_ids))

    return post


def make_esri_delete_attachments_response(
    attachment_ids: list[int],
    *,
    success: bool = True,
) -> dict:
    """Build a raw ESRI deleteAttachments response dict for use in tests.

    Args:
        attachment_ids: Attachment OIDs returned by the server.
        success: Whether all deletions succeeded.

    Returns:
        Dict with deleteAttachmentResults key in the format expected by
        EditResultItem._from_esri.
    """
    return {
        "deleteAttachmentResults": [
            {"objectId": att_id, "globalId": None, "success": success, "error": None}
            for att_id in attachment_ids
        ]
    }


def make_attachment_info(
    attachment_id: int,
    *,
    name: str = "photo.jpg",
    content_type: str = "image/jpeg",
    size: int = 1024,
    global_id: str = "{00000000-0000-0000-0000-000000000000}",
    url: str | None = None,
) -> dict:
    """Build a single attachmentInfo dict as returned by queryAttachments.

    Mirrors a real Enterprise response, where each value appears under both its
    camelCase property name and its ESRI attachment-table field name. When ``url``
    is given it is included as the response-only ``url`` key (as with returnUrl).
    """
    info = {
        "id": attachment_id,
        "ATTACHMENTID": attachment_id,
        "globalId": global_id,
        "GLOBALID": global_id,
        "name": name,
        "ATT_NAME": name,
        "contentType": content_type,
        "CONTENT_TYPE": content_type,
        "size": size,
        "DATA_SIZE": size,
    }
    if url is not None:
        info["url"] = url
    return info


def make_esri_query_attachments_response(attachment_groups: list[dict]) -> dict:
    """Build a raw ESRI queryAttachments response dict for use in tests.

    Args:
        attachment_groups: The attachmentGroups list. Each group is either a full
            group ({parentObjectId, parentGlobalId, attachmentInfos}) or a
            count-only group ({parentObjectId, parentGlobalId, count}).

    Returns:
        Dict with an attachmentGroups key.
    """
    return {"attachmentGroups": attachment_groups}


def make_small_feature(i: int = 1) -> dict:
    """Create a minimal ESRI feature dict for batch packing tests."""
    return {"attributes": {"id": i}}


def make_decorated_call(body: dict):
    """Return a handle_esri_errors-decorated coroutine that responds with body."""

    @handle_esri_errors
    async def _call():
        return make_response(body)

    return _call


def inject_mock_client(
    target: AnyClient,
    response: httpx.Response,
    mocker: MockerFixture,
) -> AsyncMock:
    """Inject a mock httpx.AsyncClient onto target._client.

    The mock returns *response* for any call to request() or post().
    Returns the mock so callers can make assertions against it.
    """
    mock_client = mocker.AsyncMock(spec=httpx.AsyncClient)
    mock_client.request.return_value = response
    mock_client.post.return_value = response
    target._client = mock_client
    return mock_client


def summarize_issues(issues: list[CoercionIssue]) -> list[tuple[str, str, list[bool]]]:
    """Reduce coercion issues to comparable (field, kind, mask list) tuples.

    CoercionIssue has no __eq__ (its mask is a Series), so tests compare these.
    """
    return [(issue.field, issue.kind, issue.mask.tolist()) for issue in issues]


# Parametrize cases built by the helpers above, so they must come after them.

OUTCOME_UNKNOWN_CASES = [
    pytest.param(make_http_status_error(500), True, id="http-500"),
    pytest.param(make_http_status_error(502), True, id="http-502"),
    pytest.param(make_http_status_error(400), False, id="http-400"),
    pytest.param(make_http_status_error(413), False, id="http-413"),
    pytest.param(httpx.ConnectError("refused"), False, id="connect-error"),
    pytest.param(httpx.ConnectTimeout("slow"), False, id="connect-timeout"),
    pytest.param(httpx.PoolTimeout("busy"), False, id="pool-timeout"),
    pytest.param(httpx.ReadTimeout("slow"), True, id="read-timeout"),
    pytest.param(httpx.WriteTimeout("slow"), True, id="write-timeout"),
    pytest.param(httpx.ReadError("reset"), True, id="read-error"),
    pytest.param(httpx.RemoteProtocolError("bad"), True, id="remote-protocol-error"),
    pytest.param(ValueError("not json"), True, id="value-error"),
    pytest.param(KeyError("addAttachmentResult"), True, id="key-error"),
    pytest.param(make_arcgis_error(), False, id="arcgis-error"),
    pytest.param(TokenRefreshError("refresh failed"), False, id="token-refresh"),
    pytest.param(OSError("boom"), False, id="os-error"),
    pytest.param(TimeoutError(), True, id="timeout-error"),
]

NON_ENVELOPE_FAILURE_CASES = [
    pytest.param(
        ServiceError(code=-1, message="No response."), id="arcgis-error-no-response"
    ),
    pytest.param(
        ServiceError(
            code=-1,
            message="Async applyEdits job failed.",
            raw_response={"status": "Failed"},
        ),
        id="service-error-status-body",
    ),
    pytest.param(httpx.ReadTimeout("slow"), id="read-timeout"),
]

TRANSIENT_POLL_ERROR_CASES = [
    pytest.param(httpx.ReadTimeout("slow"), id="read-timeout"),
    pytest.param(httpx.ConnectError("refused"), id="connect-error"),
    pytest.param(make_http_status_error(503), id="http-503"),
]

REJECTED_POLL_ERROR_CASES = [
    pytest.param(make_http_status_error(404), "HTTP 404", id="http-404"),
    pytest.param(
        make_arcgis_error(ServiceError, 400, "Invalid job id."),
        "Invalid job id.",
        id="esri-envelope",
    ),
]

DEPRECATED_METHOD_CASES = [
    pytest.param(
        "from_esri_response",
        make_esri_apply_edits_response(add_ids=[1], update_ids=[2], delete_ids=[3]),
        id="from_esri_response",
    ),
    pytest.param(
        "merge",
        [
            make_apply_edits_result(adds=[make_edit_result_item(1)]),
            make_apply_edits_result(updates=[make_edit_result_item(2)]),
        ],
        id="merge",
    ),
]

MATCHABLE_SPATIAL_REL_CASES = [
    pytest.param(
        rel,
        SHAPE_CLASS_TYPES[query],
        SHAPE_CLASS_TYPES[layer],
        id=f"{rel}-{query}-{layer}",
    )
    for rel, query, layer in product(
        get_args(SpatialRel), SHAPE_CLASS_TYPES, SHAPE_CLASS_TYPES
    )
    if (rel, query, layer) not in NEVER_MATCHING_SPATIAL_RELS
]

NEVER_MATCHING_SPATIAL_REL_CASES = [
    pytest.param(
        rel,
        SHAPE_CLASS_TYPES[query],
        SHAPE_CLASS_TYPES[layer],
        f"spatial_rel='{rel}' can never match a {query} query geometry "
        f"against a {layer} layer",
        id=f"{rel}-{query}-{layer}",
    )
    for rel, query, layer in sorted(NEVER_MATCHING_SPATIAL_RELS)
]
