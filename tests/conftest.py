from collections.abc import Callable
from functools import partial
from zoneinfo import ZoneInfo

import anyio
import geopandas as gpd
import httpx
import pandas as pd
import pytest
from shapely.geometry import Point

from archibald.auth import PortalTokenAuth, ServerTokenAuth
from archibald.client import ArchieClient, Client
from archibald.models import (
    ApplyEditsResult,
    DirectoryListing,
    AttachmentCapabilities,
    AttachmentsQueryResult,
    FieldsResult,
    GroupInfo,
    ItemInfo,
    QueryCapabilities,
    QueryResult,
    StatisticsResult,
)
from archibald.models.candidates_result import CandidatesResult
from archibald.models.geocode_result import GeocodeResult
from archibald.models.locator_info import LocatorInfo
from archibald.models.locators_result import LocatorsResult
from archibald.models.reverse_geocode_result import ReverseGeocodeResult
from archibald.operations.apply_edits import ApplyEditsOperation
from archibald.operations.attachments import (
    AddAttachmentsOperation,
    DeleteAttachmentsOperation,
    UpdateAttachmentsOperation,
)
from archibald.operations.directory import DirectoryOperation
from archibald.operations.geocode import (
    CandidatesOperation,
    CandidatesParams,
    GeocodeOperation,
    ReverseGeocodeOperation,
    SuggestOperation,
    SuggestParams,
)
from archibald.operations.geocode.base import BaseGeocodeOperation
from archibald.operations.items import ItemGroupsOperation, ItemOperation
from archibald.operations.query import (
    QueryCountOperation,
    QueryDistinctOperation,
    QueryExtentOperation,
    QueryFilter,
    QueryIdsOperation,
    QueryOperation,
    QueryStatisticsOperation,
)
from archibald.operations.query.base import BaseQueryOperation
from archibald.operations.query_attachments import QueryAttachmentsOperation
from archibald.operations.search import SearchOperation
from archibald.portal import Portal
from archibald.serializers._features import DEFAULT_MAX_BATCH_BYTES
from archibald.server import Server
from archibald.services import FeatureLayer, FeatureService
from archibald.services.base import BaseService
from archibald.services.geocode_service import GeocodeService
from archibald.services.layer import Layer
from archibald.services.service import Service
from tests.helpers import (
    make_candidate,
    make_geocode_item,
    make_geocode_metadata,
    make_geocode_post,
    make_locator_json,
    make_reverse_item,
    make_reverse_post,
    ARCGIS_ONLINE_URL,
    SERVER_ROOT_URL,
    REST_SERVICES_URL,
    make_edit_capabilities,
    BASE_URL,
    DENVER_TIME_REFERENCE,
    EDIT_FIELDS_INFO,
    ESRI_ITEM_ERROR,
    ESRI_ROLLBACK_ERROR,
    GEOCODE_SERVICE_PATH,
    LAYERS_LISTING,
    MAP_SERVICE_PATH,
    OUTCOME_UNKNOWN_ERROR,
    SERVICE_PATH,
    UTC_TIME_REFERENCE,
    LegacyPositionalTarget,
    MinimalService,
    StaticTokenAuth,
    make_apply_edits_result,
    make_edit_result_item,
    make_esri_apply_edits_response,
    make_geo_frame,
    make_group_json,
    make_item_json,
    make_layer_metadata,
    make_response,
    make_attachment_info,
    make_service_info,
    make_small_feature,
)


def pytest_addoption(parser):
    """Register --trio, which opts async tests into the trio backend."""
    parser.addoption(
        "--trio",
        action="store_true",
        help="Also run async tests on the trio backend.",
    )


def pytest_collection_modifyitems(config, items):
    """Deselect trio-backend test variants unless --trio is given."""
    if config.getoption("--trio"):
        return
    kept, deselected = [], []
    for item in items:
        callspec = getattr(item, "callspec", None)
        is_trio = (
            callspec is not None and callspec.params.get("anyio_backend") == "trio"
        )
        (deselected if is_trio else kept).append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept


@pytest.fixture
def auth() -> PortalTokenAuth:
    """A default PortalTokenAuth instance for use in tests."""
    return PortalTokenAuth(
        username="user",
        password="pass",
        portal_url=ARCGIS_ONLINE_URL,
        expiration=60,
    )


@pytest.fixture
def unreachable_auth() -> PortalTokenAuth:
    """A PortalTokenAuth with password "hunter2" whose portal can't be reached."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    auth = PortalTokenAuth("user", "hunter2")
    auth._client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    return auth


@pytest.fixture
def server_auth() -> ServerTokenAuth:
    """A default ServerTokenAuth instance for use in tests."""
    return ServerTokenAuth("user", "pass", server_url=SERVER_ROOT_URL)


@pytest.fixture
def static_auth() -> StaticTokenAuth:
    """A StaticTokenAuth instance for constructing clients directly."""
    return StaticTokenAuth("test-token")


@pytest.fixture
def group_json() -> dict:
    """One group's JSON, shaped like a captured content/items/{id}/groups entry."""
    return make_group_json()


@pytest.fixture
def group_info(group_json) -> GroupInfo:
    """The GroupInfo parsed from group_json, for a caller not in the group."""
    return GroupInfo._from_esri(group_json, caller_role="other")


@pytest.fixture
def item_json() -> dict:
    """Item JSON shaped like a captured content/items/{id} response."""
    return make_item_json()


@pytest.fixture
def item_info(item_json) -> ItemInfo:
    """The ItemInfo parsed from item_json."""
    return ItemInfo._from_esri(item_json)


@pytest.fixture
def response_body() -> dict:
    """JSON body scoped_client's transport returns; parametrize to override.

    May also be an async function that takes the request and returns the body.
    """
    return {}


@pytest.fixture
def sent_requests() -> list[httpx.Request]:
    """Requests scoped_client's transport received, in order."""
    return []


@pytest.fixture
def recording_transport(sent_requests, response_body) -> httpx.MockTransport:
    """Records each request in sent_requests and answers with response_body."""

    async def handler(request: httpx.Request) -> httpx.Response:
        sent_requests.append(request)
        body = (
            await response_body(request) if callable(response_body) else response_body
        )
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


@pytest.fixture
def scoped_client(recording_transport) -> Client:
    """A Client whose auth signs in to ArcGIS Online and the example.com server.

    Its httpx.AsyncClient runs the real auth flow over recording_transport.
    """
    client = Client(
        StaticTokenAuth(
            "test-token", portal_url=ARCGIS_ONLINE_URL, server_url=SERVER_ROOT_URL
        )
    )
    client._client = httpx.AsyncClient(auth=client.auth, transport=recording_transport)
    return client


@pytest.fixture
def anonymous_client(recording_transport) -> Client:
    """A Client with no credentials, over recording_transport."""
    client = Client()
    client._client = httpx.AsyncClient(auth=client.auth, transport=recording_transport)
    return client


@pytest.fixture
def server(scoped_client) -> Server:
    """A Server at scoped_client's auth server_url, https://example.com/arcgis."""
    return Server(scoped_client)


@pytest.fixture
def directory_operation(server) -> DirectoryOperation:
    """A DirectoryOperation on the server fixture."""
    return DirectoryOperation(server)


@pytest.fixture
def directory_listing() -> DirectoryListing:
    """A one-folder root listing, for tests that stub DirectoryOperation."""
    return DirectoryListing(
        folders=("osmp",),
        services=(make_service_info("Locator", "GeocodeServer"),),
    )


@pytest.fixture
def item_operation(scoped_client) -> ItemOperation:
    """An ItemOperation on scoped_client's ArcGIS Online portal."""
    return ItemOperation(Portal(scoped_client))


@pytest.fixture
def item_groups_operation(scoped_client) -> ItemGroupsOperation:
    """An ItemGroupsOperation on scoped_client's ArcGIS Online portal."""
    return ItemGroupsOperation(Portal(scoped_client))


@pytest.fixture
def search_operation(scoped_client) -> SearchOperation:
    """A SearchOperation on scoped_client's ArcGIS Online portal."""
    return SearchOperation(Portal(scoped_client))


@pytest.fixture
def client() -> Client:
    """A Client whose auth signs in to the example.com server, so it trusts that host."""
    return Client(StaticTokenAuth("test-token", server_url=SERVER_ROOT_URL))


@pytest.fixture
def archie_client(static_auth) -> ArchieClient:
    """A 1.x ArchieClient on REST_SERVICES_URL; its DeprecationWarning is consumed here."""
    with pytest.warns(DeprecationWarning):
        return ArchieClient(REST_SERVICES_URL, static_auth)


@pytest.fixture
def mock_client(mocker):
    client = mocker.create_autospec(Client, instance=True)
    client._use_server_async = None
    client._max_batch_bytes = DEFAULT_MAX_BATCH_BYTES
    return client


@pytest.fixture
def service(mock_client) -> BaseService:
    """A default BaseService instance for use in tests."""
    return MinimalService(client=mock_client, service_path=SERVICE_PATH)


@pytest.fixture
def unmocked_service(client) -> BaseService:
    """A BaseService at an absolute URL on a real client."""
    return MinimalService(client=client, service_path=BASE_URL)


@pytest.fixture
def feature_service(mock_client) -> Service:
    """A FeatureServer Service backed by a mock client."""
    return Service(client=mock_client, service_path=SERVICE_PATH)


@pytest.fixture
def feature_service_from_url(mock_client) -> Service:
    """A FeatureServer Service built from its absolute URL, backed by a mock client."""
    return Service.from_url(mock_client, BASE_URL)


@pytest.fixture
def feature_layer_from_url(mock_client) -> Layer:
    """A FeatureServer Layer built from its absolute URL at layer 3, backed by a mock client."""
    return Layer.from_url(mock_client, f"{BASE_URL}/3")


@pytest.fixture
def listed_service(feature_service, mock_client) -> Service:
    """feature_service whose {service}/layers request returns LAYERS_LISTING."""
    mock_client.get.return_value = make_response(LAYERS_LISTING)
    return feature_service


@pytest.fixture
def geocode_service(mock_client) -> GeocodeService:
    """A default GeocodeService instance backed by a mock client."""
    return GeocodeService(client=mock_client, service_path=GEOCODE_SERVICE_PATH)


@pytest.fixture
def base_geocode_operation(geocode_service, mock_client) -> BaseGeocodeOperation:
    """A BaseGeocodeOperation on City-like metadata."""
    mock_client.get.return_value = make_response(make_geocode_metadata())
    return BaseGeocodeOperation(geocode_service)


@pytest.fixture
def candidates_operation(geocode_service, mock_client) -> CandidatesOperation:
    """A CandidatesOperation on City-like metadata, whose server finds nothing."""
    mock_client.get.return_value = make_response(make_geocode_metadata())
    mock_client.post.return_value = make_response(
        {"spatialReference": {"wkid": 4326}, "candidates": []}
    )
    return CandidatesOperation(geocode_service)


@pytest.fixture
def candidates_result() -> CandidatesResult:
    """Three candidates in WGS84: an address, a street and a unit."""
    return CandidatesResult._from_esri(
        {
            "spatialReference": {"wkid": 4326, "latestWkid": 4326},
            "candidates": [
                make_candidate(
                    "1777 Broadway, Boulder",
                    attributes={
                        "Addr_type": "PointAddress",
                        "StName": "Broadway",
                        "City": "Boulder",
                    },
                ),
                make_candidate(
                    "Broadway, Denver",
                    score=90.5,
                    location={"x": -104.99, "y": 39.74},
                    attributes={
                        "Addr_type": "StreetName",
                        "StName": "Broadway",
                        "City": "Denver",
                    },
                ),
                make_candidate(
                    "1777 Pearl St, Unit 2, Boulder",
                    score=80,
                    attributes={
                        "Addr_type": "Subaddress",
                        "StName": "Pearl",
                        "City": "Boulder",
                    },
                ),
            ],
        }
    )


@pytest.fixture
def geocode_result() -> GeocodeResult:
    """A match, a screened row and a failed one, from input with a repeated index."""
    return GeocodeResult(
        items=(
            make_geocode_item(
                0,
                x=-105.28,
                y=40.02,
                crs=4326,
                address="1777 Broadway, Boulder",
                score=98.5,
                attributes={"City": "Boulder", "Rank": 20},
            ),
            make_geocode_item(
                1, "screened", screen_rule="empty", screen_reason="Address is blank."
            ),
            make_geocode_item(
                2,
                "failed",
                error={
                    "code": -1,
                    "description": "Timed out",
                    "exception": "ReadTimeout",
                    "outcome_unknown": False,
                },
            ),
        ),
        crs=4326,
        _input=pd.DataFrame(
            {"site": ["1777 Broadway", "", "1739 Broadway"]}, index=[7, 7, 9]
        ),
    )


@pytest.fixture
def geocode_operation(geocode_service, mock_client) -> GeocodeOperation:
    """A GeocodeOperation on City-like metadata, whose server matches every row."""
    mock_client.get.return_value = make_response(make_geocode_metadata())
    mock_client.post.side_effect = make_geocode_post()
    return GeocodeOperation(geocode_service)


@pytest.fixture
def geocode_result_of_each_status() -> GeocodeResult:
    """One item per status, in GeocodeStatus order, from a one-column input."""
    street = {"Addr_type": "StreetName", "City": "Denver"}
    return GeocodeResult(
        items=(
            make_geocode_item(
                0, score=98, attributes={"Addr_type": "PointAddress", "City": "Boulder"}
            ),
            make_geocode_item(1, "tied", score=90, attributes=street),
            make_geocode_item(2, "low_score", score=70, attributes=street),
            make_geocode_item(3, "unmatched", attributes={"Addr_type": "", "City": ""}),
            make_geocode_item(4, "screened", screen_rule="po_box"),
            make_geocode_item(5, "failed", error={"code": 500}),
        ),
        crs=4326,
        _input=pd.DataFrame({"site": list("abcdef")}),
    )


@pytest.fixture(
    params=[
        partial(CandidatesParams, address="Broadway"),
        partial(SuggestParams, text="Broadway"),
    ],
    ids=["candidates", "suggest"],
)
def search_params(request) -> Callable[..., CandidatesParams | SuggestParams]:
    """Builds each params class that takes the search options, from its options."""
    return request.param


@pytest.fixture
def suggest_operation(geocode_service) -> SuggestOperation:
    """A SuggestOperation on the geocode_service fixture."""
    return SuggestOperation(geocode_service)


@pytest.fixture
def locator_json() -> dict:
    """One locator entry of an Enterprise portal's portals/self."""
    return make_locator_json()


@pytest.fixture
def locators_result() -> LocatorsResult:
    """Two locators, one with a portal item and one without."""
    return LocatorsResult(
        items=(
            LocatorInfo(
                name="City Locator",
                url=f"{REST_SERVICES_URL}/locators/City/GeocodeServer",
                item_id="02a85862b3fe4ef5b8c8ef9ea33566de",
            ),
            LocatorInfo(
                name="World",
                url="https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer",
                item_id=None,
            ),
        )
    )


@pytest.fixture
def map_service(mock_client) -> Service:
    """A MapServer Service backed by a mock client."""
    return Service(client=mock_client, service_path=MAP_SERVICE_PATH)


@pytest.fixture
def queryable_layer(feature_layer, mock_client) -> Layer:
    """feature_layer whose metadata allows querying, buffers, extents, distinct and every spatial_rel."""
    mock_client.get.return_value = make_response(make_layer_metadata())
    return feature_layer


@pytest.fixture
def time_zone_layer(feature_layer, mock_client) -> Layer:
    """feature_layer on America/Denver whose editor-tracking date fields are UTC."""
    mock_client.get.return_value = make_response(
        make_layer_metadata(
            fields=[
                {"name": "OBJECTID", "type": "esriFieldTypeOID"},
                {"name": "EventDate", "type": "esriFieldTypeDate"},
                {"name": "created_date", "type": "esriFieldTypeDate"},
                {"name": "created_user", "type": "esriFieldTypeString"},
                {"name": "last_edited_date", "type": "esriFieldTypeDate"},
                {"name": "last_edited_user", "type": "esriFieldTypeString"},
            ],
            date_fields_time_reference=DENVER_TIME_REFERENCE,
            edit_fields_info={
                **EDIT_FIELDS_INFO,
                "dateFieldsTimeReference": UTC_TIME_REFERENCE,
            },
        )
    )
    return feature_layer


@pytest.fixture
def legacy_positional_target() -> LegacyPositionalTarget:
    """An object whose method is wrapped by deprecate_positional."""
    return LegacyPositionalTarget()


@pytest.fixture
def legacy_layer(mock_client) -> FeatureLayer:
    """Layer 0 of a 1.x FeatureService: a FeatureLayer, which keeps the 1.x surface."""
    return FeatureService(client=mock_client, service_path=SERVICE_PATH).layer(0)


@pytest.fixture
def queryable_legacy_layer(legacy_layer, mock_client) -> FeatureLayer:
    """legacy_layer whose metadata allows querying, like queryable_layer."""
    mock_client.get.return_value = make_response(make_layer_metadata())
    return legacy_layer


@pytest.fixture
def map_layer(map_service) -> Layer:
    """Layer 0 of map_service."""
    return map_service.layer(0)


@pytest.fixture
def fields_result() -> FieldsResult:
    """Layer field definitions covering a range of ESRI types used across tests.

    Non-editable: OBJECTID (OID).
    Editable: Name (String, length=10), Status (Integer), Score (Double), EventDate (Date).
    """
    return FieldsResult(
        fields=[
            {
                "name": "OBJECTID",
                "type": "esriFieldTypeOID",
                "editable": False,
                "nullable": False,
            },
            {
                "name": "Name",
                "type": "esriFieldTypeString",
                "editable": True,
                "nullable": True,
                "length": 10,
            },
            {
                "name": "Status",
                "type": "esriFieldTypeInteger",
                "editable": True,
            },  # nullable absent → defaults True
            {
                "name": "Score",
                "type": "esriFieldTypeDouble",
                "editable": True,
                "nullable": True,
            },
            {
                "name": "EventDate",
                "type": "esriFieldTypeDate",
                "editable": True,
                "nullable": True,
            },
        ]
    )


@pytest.fixture
def temporal_fields_result() -> FieldsResult:
    """Editable fields of the three string-valued temporal ESRI types.

    EventDay (DateOnly), EventTime (TimeOnly), EventStamp (TimestampOffset).
    """
    return FieldsResult(
        fields=[
            {"name": "EventDay", "type": "esriFieldTypeDateOnly", "editable": True},
            {"name": "EventTime", "type": "esriFieldTypeTimeOnly", "editable": True},
            {
                "name": "EventStamp",
                "type": "esriFieldTypeTimestampOffset",
                "editable": True,
            },
        ]
    )


@pytest.fixture
def fields_result_with_domains(fields_result) -> FieldsResult:
    """fields_result with a coded-value domain added to the Status field.

    Domain: 0 → Inactive, 1 → Active, 2 → Pending.
    All other fields are inherited unchanged from fields_result.
    """
    domain = {
        "type": "codedValue",
        "name": "StatusDomain",
        "codedValues": [
            {"name": "Active", "code": 1},
            {"name": "Inactive", "code": 0},
            {"name": "Pending", "code": 2},
        ],
    }
    return FieldsResult(
        fields=[
            {**f, "domain": domain} if f["name"] == "Status" else f
            for f in fields_result.fields
        ]
    )


@pytest.fixture
def key_fields_result(fields_result, temporal_fields_result) -> FieldsResult:
    """fields_result and temporal_fields_result, plus the remaining key types.

    Adds AssetID (GUID) and LoggedAt (Date with ``"precision": 1``, keeping
    milliseconds), and two String fields for hashes: RowHash (editable,
    length 8) and SyncedBy (not editable).
    """
    return FieldsResult(
        fields=[
            *fields_result.fields,
            *temporal_fields_result.fields,
            {"name": "AssetID", "type": "esriFieldTypeGUID", "editable": True},
            {
                "name": "LoggedAt",
                "type": "esriFieldTypeDate",
                "editable": True,
                "precision": 1,
            },
            {
                "name": "RowHash",
                "type": "esriFieldTypeString",
                "editable": True,
                "length": 8,
            },
            {"name": "SyncedBy", "type": "esriFieldTypeString", "editable": False},
        ]
    )


@pytest.fixture
def key_field_defs(key_fields_result) -> dict[str, dict]:
    """key_fields_result's field definitions by name."""
    return {field["name"]: field for field in key_fields_result.fields}


@pytest.fixture
def attachment_fields() -> list[dict]:
    """Raw ESRI attachmentFields metadata for a layer's attachment table.

    Uses the standard ESRI attachment table field names (ATTACHMENTID,
    REL_OBJECTID, CONTENT_TYPE, ATT_NAME, DATA_SIZE, ...) as returned under the
    layer metadata's attachmentFields key.
    """
    return [
        {"name": "ATTACHMENTID", "type": "esriFieldTypeOID", "alias": "ATTACHMENTID"},
        {"name": "GLOBALID", "type": "esriFieldTypeGlobalID", "alias": "GLOBALID"},
        {
            "name": "REL_OBJECTID",
            "type": "esriFieldTypeInteger",
            "alias": "REL_OBJECTID",
        },
        {
            "name": "CONTENT_TYPE",
            "type": "esriFieldTypeString",
            "alias": "CONTENT_TYPE",
            "length": 150,
        },
        {
            "name": "ATT_NAME",
            "type": "esriFieldTypeString",
            "alias": "ATT_NAME",
            "length": 250,
        },
        {"name": "DATA_SIZE", "type": "esriFieldTypeInteger", "alias": "DATA_SIZE"},
        {
            "name": "KEYWORDS",
            "type": "esriFieldTypeString",
            "alias": "KEYWORDS",
            "length": 1024,
        },
    ]


@pytest.fixture
def attachment_properties() -> list[dict]:
    """Layer metadata's attachmentProperties crosswalk.

    Maps each camelCase queryAttachments response property to its ESRI
    attachment-table field name, with isEnabled flags. Mirrors a real Enterprise
    feature service: id/globalId/name/size/contentType enabled,
    keywords/exifInfo disabled.
    """
    return [
        {"name": "id", "fieldName": "ATTACHMENTID", "isEnabled": True},
        {"name": "globalId", "fieldName": "GLOBALID", "isEnabled": True},
        {"name": "name", "fieldName": "ATT_NAME", "isEnabled": True},
        {"name": "size", "fieldName": "DATA_SIZE", "isEnabled": True},
        {"name": "contentType", "fieldName": "CONTENT_TYPE", "isEnabled": True},
        {"name": "keywords", "fieldName": "KEYWORDS", "isEnabled": False},
        {"name": "exifInfo", "fieldName": "EXIFINFO", "isEnabled": False},
    ]


@pytest.fixture
def full_attachment_groups() -> list[dict]:
    """Two attachmentGroups with dual-key attachmentInfos for to_frame tests.

    Each attachmentInfo carries both camelCase property names and ESRI field
    names, as a real Enterprise queryAttachments response does.
    """
    return [
        {
            "parentObjectId": 1,
            "parentGlobalId": "g1",
            "attachmentInfos": [make_attachment_info(10), make_attachment_info(11)],
        },
        {
            "parentObjectId": 2,
            "parentGlobalId": "g2",
            "attachmentInfos": [make_attachment_info(12)],
        },
    ]


@pytest.fixture
def enabled_property_columns(attachment_properties) -> list[str]:
    """Expected to_frame columns in property-name mode: parents + enabled names."""
    enabled = [p["name"] for p in attachment_properties if p.get("isEnabled", True)]
    return ["parentObjectId", "parentGlobalId", *enabled]


@pytest.fixture
def enabled_field_name_columns(attachment_properties) -> list[str]:
    """Expected to_frame columns in field-name mode: parents + enabled fieldNames."""
    enabled = [
        p["fieldName"] for p in attachment_properties if p.get("isEnabled", True)
    ]
    return ["parentObjectId", "parentGlobalId", *enabled]


@pytest.fixture
def mock_layer(mocker, fields_result, attachment_fields, attachment_properties):
    """A mock Layer with sensible async method defaults.

    Uses instance autospecs so callers can assert on method signatures
    without paying to spec the class's return value as well.
    Layer path is constructed the same way Layer.__init__ does it.
    """
    layer = mocker.create_autospec(Layer, instance=True)
    layer._layer_path = f"{SERVICE_PATH}/0"
    layer._client = mocker.create_autospec(Client, instance=True)
    layer._client._job_limiter = anyio.CapacityLimiter(4)
    layer._client._job_timeout = 300.0
    layer._client._use_server_async = None
    layer._client._max_batch_bytes = DEFAULT_MAX_BATCH_BYTES
    layer.fields.return_value = fields_result
    layer.objectid_field.return_value = "OBJECTID"
    layer.globalid_field.return_value = None
    layer.max_record_count.return_value = 1000
    layer.crs.return_value = 3857
    layer.geometry_type.return_value = "esriGeometryPolygon"
    layer.time_zone.return_value = ZoneInfo("UTC")
    layer.edit_capabilities.return_value = make_edit_capabilities()
    layer.attachment_fields.return_value = FieldsResult(fields=attachment_fields)
    layer.attachment_properties.return_value = attachment_properties
    layer.attachment_capabilities.return_value = AttachmentCapabilities.from_metadata(
        make_layer_metadata()
    )
    layer.query_capabilities.return_value = QueryCapabilities.from_metadata(
        make_layer_metadata()
    )
    return layer


@pytest.fixture
def add_attachments_op(mock_layer) -> AddAttachmentsOperation:
    """An AddAttachmentsOperation instance backed by mock_layer."""
    return AddAttachmentsOperation(mock_layer)


@pytest.fixture
def update_attachments_op(mock_layer) -> UpdateAttachmentsOperation:
    """An UpdateAttachmentsOperation instance backed by mock_layer."""
    return UpdateAttachmentsOperation(mock_layer)


@pytest.fixture
def delete_attachments_op(mock_layer) -> DeleteAttachmentsOperation:
    """A DeleteAttachmentsOperation instance backed by mock_layer."""
    return DeleteAttachmentsOperation(mock_layer)


@pytest.fixture
def apply_edits_op(mock_layer) -> ApplyEditsOperation:
    """An ApplyEditsOperation instance backed by mock_layer."""
    return ApplyEditsOperation(mock_layer)


@pytest.fixture
def point_gdf() -> gpd.GeoDataFrame:
    """A one-row point GeoDataFrame with the OBJECTID and Name columns of fields_result."""
    return gpd.GeoDataFrame(
        {"OBJECTID": [1], "Name": ["Alice"]}, geometry=[Point(1.0, 2.0)], crs=4326
    )


@pytest.fixture
def all_kinds_edit_inputs() -> dict:
    """execute() kwargs with two adds (index 7, 7), one update (OID 7), one delete (OID 9)."""
    return {
        "adds": pd.DataFrame({"Name": ["a", "b"]}, index=[7, 7]),
        "updates": pd.DataFrame({"Name": ["u"], "OBJECTID": [7]}),
        "deletes": [9],
    }


@pytest.fixture
def all_kinds_post(mock_layer):
    """Make mock_layer's client answer applyEdits with one success per all_kinds_edit_inputs edit."""
    mock_layer._client.post.return_value = make_response(
        make_esri_apply_edits_response(add_ids=[5, 6], update_ids=[7], delete_ids=[9])
    )
    return mock_layer._client.post


@pytest.fixture
def mixed_edit_batch() -> dict:
    """A pack_batches-style batch with one add, one update (OID 7), one delete (OID 4)."""
    return {
        "adds": [make_small_feature(1)],
        "updates": [{"attributes": {"OBJECTID": 7}}],
        "deletes": "4",
    }


@pytest.fixture
def mixed_status_result() -> ApplyEditsResult:
    """An ApplyEditsResult with every status, positioned as applyEdits would.

    Adds (rows a, b, c; index 7, 7, 9): succeeded OID 10, failed (ESRI item
    error), unknown (outcome_unknown). Updates (rows d, e with OBJECTIDs):
    succeeded OID 20, failed OID 21. Deletes (an OBJECTID frame): succeeded
    OID 30.
    """
    return make_apply_edits_result(
        adds=[
            make_edit_result_item(10, position=0),
            make_edit_result_item(-1, success=False, error=ESRI_ITEM_ERROR, position=1),
            make_edit_result_item(
                -1, success=False, error=OUTCOME_UNKNOWN_ERROR, position=2
            ),
        ],
        updates=[
            make_edit_result_item(20, position=0),
            make_edit_result_item(21, success=False, error=ESRI_ITEM_ERROR, position=1),
        ],
        deletes=[make_edit_result_item(30, position=0)],
        inputs={
            "adds": pd.DataFrame({"name": ["a", "b", "c"]}, index=[7, 7, 9]),
            "updates": pd.DataFrame({"name": ["d", "e"], "OBJECTID": [20, 21]}),
            "deletes": pd.DataFrame({"OBJECTID": [30]}),
        },
    )


@pytest.fixture
def geo_edit_result() -> ApplyEditsResult:
    """An ApplyEditsResult with GeoDataFrame adds and a plain OBJECTID delete frame.

    Adds (rows f0, f1): succeeded OID 10, failed (ESRI item error).
    Deletes: succeeded OID 30.
    """
    return make_apply_edits_result(
        adds=[
            make_edit_result_item(10, position=0),
            make_edit_result_item(-1, success=False, error=ESRI_ITEM_ERROR, position=1),
        ],
        deletes=[make_edit_result_item(30, position=0)],
        inputs={"adds": make_geo_frame(2), "deletes": pd.DataFrame({"OBJECTID": [30]})},
    )


@pytest.fixture
def empty_apply_edits_result() -> ApplyEditsResult:
    """An ApplyEditsResult with no items."""
    return make_apply_edits_result()


@pytest.fixture
def rolled_back_result() -> ApplyEditsResult:
    """An ApplyEditsResult whose add batch was rolled back, plus one successful update."""
    return make_apply_edits_result(
        adds=[make_edit_result_item(-1, success=False, error=ESRI_ROLLBACK_ERROR)],
        updates=[make_edit_result_item(20)],
    )


@pytest.fixture
def base_query_op(mock_layer) -> BaseQueryOperation:
    """A BaseQueryOperation instance backed by mock_layer."""
    return BaseQueryOperation(mock_layer)


@pytest.fixture
def count_op(mock_layer) -> QueryCountOperation:
    """A QueryCountOperation instance backed by mock_layer."""
    return QueryCountOperation(mock_layer)


@pytest.fixture
def distinct_op(mock_layer) -> QueryDistinctOperation:
    """A QueryDistinctOperation instance backed by mock_layer."""
    return QueryDistinctOperation(mock_layer)


@pytest.fixture
def extent_op(mock_layer) -> QueryExtentOperation:
    """A QueryExtentOperation instance backed by mock_layer."""
    return QueryExtentOperation(mock_layer)


@pytest.fixture
def ids_op(mock_layer) -> QueryIdsOperation:
    """A QueryIdsOperation instance backed by mock_layer."""
    return QueryIdsOperation(mock_layer)


@pytest.fixture
def query_op(mock_layer) -> QueryOperation:
    """A QueryOperation instance backed by mock_layer."""
    return QueryOperation(mock_layer)


@pytest.fixture
def statistics_op(mock_layer, fields_result) -> QueryStatisticsOperation:
    """A QueryStatisticsOperation backed by mock_layer, whose fields add a GUID.

    Fields: fields_result plus SiteGuid (GUID), so every non-numeric type the
    numeric-only statistics reject is present.
    """
    mock_layer.fields.return_value = FieldsResult(
        fields=[
            *fields_result.fields,
            {"name": "SiteGuid", "type": "esriFieldTypeGUID", "editable": True},
        ]
    )
    return QueryStatisticsOperation(mock_layer)


@pytest.fixture
def denver_statistics_op(statistics_op, mock_layer) -> QueryStatisticsOperation:
    """statistics_op on an America/Denver layer whose created_date field is UTC.

    Fields: statistics_op's plus created_date (Date), an editor-tracking field
    with its own UTC reference.
    """
    mock_layer.fields.return_value = FieldsResult(
        fields=[
            *mock_layer.fields.return_value.fields,
            {"name": "created_date", "type": "esriFieldTypeDate", "editable": False},
        ]
    )
    mock_layer.time_zone.side_effect = lambda field=None: (
        ZoneInfo("UTC") if field == "created_date" else ZoneInfo("America/Denver")
    )
    return statistics_op


@pytest.fixture
def joined_fields_result() -> FieldsResult:
    """Fields of a joined layer, qualified by table, as ArcGIS Enterprise lists them.

    HANDSHAKE (String) carries a coded-value domain; both tables have an
    OBJECTID, so their last segments match.
    """
    return FieldsResult(
        fields=[
            {"name": "UTIL.Area.OBJECTID", "type": "esriFieldTypeOID"},
            {
                "name": "UTIL.Area.HANDSHAKE",
                "type": "esriFieldTypeString",
                "domain": {
                    "type": "codedValue",
                    "name": "HandshakeDomain",
                    "codedValues": [{"name": "Yes", "code": "Y"}],
                },
            },
            {"name": "UTIL.Iface.OBJECTID", "type": "esriFieldTypeInteger"},
        ]
    )


@pytest.fixture
def joined_statistics_op(mock_layer, joined_fields_result) -> QueryStatisticsOperation:
    """A QueryStatisticsOperation backed by mock_layer with joined_fields_result."""
    mock_layer.fields.return_value = joined_fields_result
    return QueryStatisticsOperation(mock_layer)


@pytest.fixture
def grouped_statistics_result(fields_result_with_domains) -> StatisticsResult:
    """A count per Status, with row keys in the reverse of field order (as ArcGIS Online sends them).

    Status carries fields_result_with_domains' coded-value domain.
    """
    return StatisticsResult(
        rows=[{"n": 2, "Status": 1}, {"n": 3, "Status": 0}],
        fields=FieldsResult(
            fields=[
                *fields_result_with_domains.filter(names=["Status"]).fields,
                {"name": "n", "type": "esriFieldTypeInteger"},
            ]
        ),
    )


@pytest.fixture
def query_filter() -> QueryFilter:
    """A default QueryFilter (where 1=1, no geometry)."""
    return QueryFilter()


@pytest.fixture
def query_attachments_op(mock_layer) -> QueryAttachmentsOperation:
    """A QueryAttachmentsOperation instance backed by mock_layer."""
    return QueryAttachmentsOperation(mock_layer)


@pytest.fixture
def feature_layer(feature_service) -> Layer:
    """Layer 0 of feature_service."""
    return feature_service.layer(0)


@pytest.fixture
def editable_layer(feature_layer, mock_client) -> Layer:
    """feature_layer whose metadata allows querying and editing."""
    mock_client.get.return_value = make_response(
        make_layer_metadata(capabilities="Query,Editing")
    )
    return feature_layer


@pytest.fixture
def map_server_layer(map_layer, mock_client) -> Layer:
    """map_layer with MapServer metadata: queryable, with attachments, never editable."""
    mock_client.get.return_value = make_response(
        make_layer_metadata(capabilities="Map,Query,Data")
    )
    return map_layer


@pytest.fixture
def attachable_layer(feature_layer, mock_client) -> Layer:
    """feature_layer whose metadata allows attachments, attachment queries and updates."""
    mock_client.get.return_value = make_response(
        make_layer_metadata(capabilities="Query,Update,Editing")
    )
    return feature_layer


@pytest.fixture
def keyed_layer(feature_layer, fields_result_with_domains, mocker) -> Layer:
    """feature_layer whose fields are fields_result_with_domains plus four a key can't use.

    Adds Shape (Geometry), Notes (XML), Reading (Double) and EventTime
    (TimeOnly).
    """
    fields = FieldsResult(
        fields=[
            *fields_result_with_domains.fields,
            {"name": "Shape", "type": "esriFieldTypeGeometry"},
            {"name": "Notes", "type": "esriFieldTypeXML"},
            {"name": "Reading", "type": "esriFieldTypeDouble"},
            {"name": "EventTime", "type": "esriFieldTypeTimeOnly"},
        ]
    )
    mocker.patch.object(feature_layer, "fields", return_value=fields)
    return feature_layer


@pytest.fixture
def diff_layer(feature_layer, key_fields_result, mocker) -> Layer:
    """feature_layer with key_fields_result as its fields and OBJECTID as its OBJECTID field."""
    mocker.patch.object(feature_layer, "fields", return_value=key_fields_result)
    mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
    return feature_layer


@pytest.fixture
def stub_diff_query(diff_layer, mocker):
    """Factory: patch diff_layer's query to return the given features, whatever the where.

    Call it with the features as the server returns them (raw values, any
    column order). Returns the patched ``query`` mock.
    """

    def stub(existing: pd.DataFrame):
        """Patch query to return a QueryResult whose to_frame gives existing."""
        result = mocker.create_autospec(QueryResult, instance=True)
        result.to_frame.return_value = existing
        return mocker.patch.object(diff_layer, "query", return_value=result)

    return stub


@pytest.fixture
def mock_apply_edits_execute(feature_layer, mocker):
    """Patched ApplyEditsOperation.execute on an edit-capable feature_layer.

    edit_capabilities returns make_edit_capabilities(); execute returns an
    empty ApplyEditsResult. Returns the execute mock for call assertions.
    """
    mocker.patch.object(
        feature_layer, "edit_capabilities", return_value=make_edit_capabilities()
    )
    return mocker.patch.object(
        feature_layer._apply_edits_op, "execute", return_value=make_apply_edits_result()
    )


@pytest.fixture
def distinct_query_result(fields_result) -> QueryResult:
    """An attribute-only QueryResult shaped like a distinct() result on Name."""
    return QueryResult(
        features=[{"attributes": {"Name": "A"}}, {"attributes": {"Name": "B"}}],
        fields=fields_result.filter(names=["Name"]),
        geojson=False,
    )


@pytest.fixture
def geojson_query_result(fields_result):
    return QueryResult(
        features=[
            {
                "type": "Feature",
                "properties": {"OBJECTID": 1, "Name": "Feature1"},
                "geometry": {"type": "Point", "coordinates": [0, 0]},
            },
            {
                "type": "Feature",
                "properties": {"OBJECTID": 2, "Name": "Feature2"},
                "geometry": {"type": "Point", "coordinates": [1, 1]},
            },
        ],
        fields=fields_result.filter(names=["OBJECTID", "Name"]),
        geojson=True,
        crs=4326,
    )


@pytest.fixture
def attachments_query_result(attachment_properties):
    """A minimal AttachmentsQueryResult for delegation tests."""
    return AttachmentsQueryResult(
        attachment_groups=[],
        attachment_properties=attachment_properties,
        return_count_only=False,
    )


@pytest.fixture
def address_frame():
    """Three input rows for batch geocoding: a repeated index and missing values."""
    return pd.DataFrame(
        {
            "parcel": ["A-1", "A-2", "A-3"],
            "site": [" 1777  Broadway ", None, "1739 Broadway"],
            "street": ["1777 Broadway", None, "1739 Broadway"],
            "zip": [80302, None, 80302],
        },
        index=[7, 7, 9],
    )


@pytest.fixture
def point_frame():
    """Three input rows for reverse geocoding: a repeated index and a missing point."""
    return gpd.GeoDataFrame(
        {"parcel": ["A-1", "A-2", "A-3"]},
        geometry=[Point(1, 2), None, Point(3, 4)],
        crs=2876,
        index=[7, 7, 9],
    )


@pytest.fixture
def input_rows():
    """Three rows passed to a batch request, with a repeated index."""
    return pd.DataFrame({"site": ["a", "b", "c"]}, index=[7, 7, 9])


@pytest.fixture
def item_metadata():
    """Metadata for the last and middle rows of ``input_rows``, in that order."""
    return pd.DataFrame({"position": [2, 1], "status": ["failed", "matched"]})


@pytest.fixture
def reverse_geocode_operation(geocode_service, mock_client) -> ReverseGeocodeOperation:
    """A ReverseGeocodeOperation on City-like metadata, whose server matches every point."""
    mock_client.get.return_value = make_response(make_geocode_metadata())
    mock_client.post.side_effect = make_reverse_post()
    return ReverseGeocodeOperation(geocode_service)


@pytest.fixture
def reverse_geocode_result() -> ReverseGeocodeResult:
    """One item per status, in ReverseGeocodeStatus order, from GeoDataFrame input."""
    return ReverseGeocodeResult(
        items=(
            make_reverse_item(
                0,
                x=10,
                y=20,
                crs=2876,
                address="1777 Broadway, Boulder",
                attributes={"Addr_type": "PointAddress", "City": "Boulder"},
            ),
            make_reverse_item(1, "unmatched"),
            make_reverse_item(2, "screened"),
            make_reverse_item(3, "failed", error={"code": 500}),
        ),
        crs=2876,
        _input=gpd.GeoDataFrame(
            {"parcel": ["A-1", "A-2", "A-3", "A-4"]},
            geometry=[Point(1, 2), Point(3, 4), None, Point(5, 6)],
            crs=4326,
            index=[7, 7, 8, 9],
        ),
    )
