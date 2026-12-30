"""Tests for Layer."""

import re
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from shapely.geometry import Point

from archibald.exceptions import (
    InvalidParameterError,
    InvalidServiceURL,
    LayerCapabilityError,
)
from archibald.models import (
    AttachmentCapabilities,
    EditCapabilities,
    EditFieldsInfo,
    ExtentResult,
    FieldsResult,
    QueryCapabilities,
)
from archibald.operations.query import QueryFilter
from archibald.serializers._keys import key_where_clause
from archibald.services.layer import Layer
from archibald.services.service import Service
from tests.helpers import (
    AGOL_ITEM_PAGE_URL,
    BASE_URL,
    DEFAULT_BATCHING_KWARGS,
    DEFAULT_FILTER_KWARGS,
    DENVER_TIME_REFERENCE,
    EDIT_FIELDS_INFO,
    ITEM_ID,
    ITEM_MAP_SERVER_URL,
    ITEM_PAGE_URL,
    LAYER_URL_TYPES,
    LAYERS_LISTING,
    REST_SERVICES_URL,
    SERVICE_PATH,
    make_apply_edits_result,
    make_attachment_result_item,
    make_attachments_result,
    make_edit_capabilities,
    make_item_info,
    make_item_json,
    make_layer_metadata,
    make_response,
    make_specs,
)


class TestInit:
    @pytest.mark.parametrize(
        "layer_id,expected_path",
        [
            (0, f"{SERVICE_PATH}/0"),
            (1, f"{SERVICE_PATH}/1"),
        ],
        ids=["layer_0", "layer_1"],
    )
    def test_layer_path_set_on_init(self, feature_service, layer_id, expected_path):
        layer = Layer(feature_service, layer_id)

        assert layer._layer_path == expected_path

    def test_service_is_the_given_service_when_constructed(self, feature_service):
        layer = Layer(feature_service, 0)

        assert layer.service is feature_service

    def test_client_is_the_service_client_when_constructed(
        self, feature_service, mock_client
    ):
        layer = Layer(feature_service, 0)

        assert layer._client is mock_client

    def test_layer_id_is_the_given_id_when_constructed(self, feature_service):
        layer = Layer(feature_service, 3)

        assert layer.layer_id == 3

    def test_init_raises_when_service_is_not_a_feature_or_map_server(
        self, geocode_service
    ):
        with pytest.raises(
            InvalidServiceURL,
            match=re.escape(
                "Expected a service ending in 'FeatureServer' or 'MapServer', got: "
            ),
        ):
            Layer(geocode_service, 0)

    @pytest.mark.anyio
    async def test_layers_share_service_metadata_when_built_from_one_service(
        self, feature_service, mock_client
    ):
        mock_client.get.return_value = make_response({"maxRecordCount": 2000})
        layers = [Layer(feature_service, 0), Layer(feature_service, 1)]

        counts = [await layer.max_record_count() for layer in layers]

        assert (counts, mock_client.get.call_count) == ([2000, 2000], 1)


class TestServiceGetters:
    @pytest.mark.parametrize(
        "getter,metadata,expected",
        [
            ("crs", {"spatialReference": {"wkid": 3857}}, 3857),
            ("description", {"serviceDescription": "City parcels"}, "City parcels"),
            ("max_record_count", {"maxRecordCount": 2000}, 2000),
        ],
        ids=["crs", "description", "max_record_count"],
    )
    @pytest.mark.anyio
    async def test_getter_returns_service_value(
        self, feature_layer, mock_client, getter, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await getattr(feature_layer, getter)()

        assert (result, mock_client.get.call_args.kwargs) == (
            expected,
            {"endpoint": SERVICE_PATH},
        )


class TestFromUrl:
    @pytest.mark.parametrize(
        "tail,layer_id",
        [
            ("/0", 0),
            ("/12", 12),
            ("/3/", 3),
            ("/3?f=pjson", 3),
            ("/3/?token=abc#fields", 3),
        ],
        ids=["layer_0", "multi_digit", "trailing_slash", "query", "all"],
    )
    @pytest.mark.parametrize(
        "kind",
        ["FeatureServer", "MapServer"],
        ids=["feature_server", "map_server"],
    )
    def test_from_url_splits_service_and_layer_id_when_url_ends_in_layer_id(
        self, mock_client, kind, tail, layer_id
    ):
        service_url = f"{REST_SERVICES_URL}/MyService/{kind}"

        layer = Layer.from_url(mock_client, service_url + tail)

        assert (
            type(layer),
            type(layer.service),
            layer.service.kind,
            layer.service._service_path,
            layer._layer_id,
            layer._layer_path,
        ) == (Layer, Service, kind, service_url, layer_id, f"{service_url}/{layer_id}")

    @pytest.mark.parametrize(
        "kind",
        ["FeatureServer", "MapServer"],
        ids=["feature_server", "map_server"],
    )
    def test_from_url_keeps_casing_when_service_type_is_lowercase(
        self, mock_client, kind
    ):
        service_url = f"{REST_SERVICES_URL}/MyService/{kind.lower()}"

        layer = Layer.from_url(mock_client, f"{service_url}/0")

        assert (layer.service.kind, layer.service._service_path) == (kind, service_url)

    @pytest.mark.parametrize(
        "url,match",
        [
            (BASE_URL, LAYER_URL_TYPES),
            (f"{BASE_URL}/0/query", LAYER_URL_TYPES),
            (f"{BASE_URL}/abc", LAYER_URL_TYPES),
            (
                f"{REST_SERVICES_URL}/MyService/GeocodeServer/0",
                "ending in 'FeatureServer' or 'MapServer'",
            ),
            (f"{SERVICE_PATH}/0", "Expected an absolute URL"),
            (f"{AGOL_ITEM_PAGE_URL}&sublayer=2", "is a portal item page"),
            (ITEM_PAGE_URL, "is a portal item page"),
            (
                f"https://gis.example.com/Portal/Home/Item.html?id={ITEM_ID}",
                "is a portal item page",
            ),
        ],
        ids=[
            "no_layer_id",
            "trailing_operation",
            "non_numeric_layer_id",
            "wrong_service_type",
            "relative_path",
            "agol_page",
            "enterprise_page",
            "mixed_case_page",
        ],
    )
    def test_from_url_raises_when_url_is_not_a_layer_url(self, mock_client, url, match):
        with pytest.raises(InvalidServiceURL, match=re.escape(match)):
            Layer.from_url(mock_client, url)

    @pytest.mark.anyio
    async def test_metadata_request_uses_absolute_url_when_built_from_url(
        self, feature_layer_from_url, mock_client
    ):
        mock_client.get.return_value = make_response({})

        await feature_layer_from_url._get_layer_metadata()

        mock_client.get.assert_called_once_with(endpoint=f"{BASE_URL}/3")


class TestFromItem:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "tail,kwargs",
        [("/4", {}), ("", {"layer_id": 4})],
        ids=["url_layer_id", "layer_id"],
    )
    @pytest.mark.parametrize(
        "kind",
        ["FeatureServer", "MapServer"],
        ids=["feature_server", "map_server"],
    )
    async def test_from_item_returns_layer_when_given_item_info(
        self, scoped_client, sent_requests, kind, tail, kwargs
    ):
        service_url = f"{REST_SERVICES_URL}/Svc/{kind}"
        item = make_item_info(url=service_url + tail)

        layer = await Layer.from_item(scoped_client, item, **kwargs)

        assert (type(layer), layer.service.kind, layer._layer_path, sent_requests) == (
            Layer,
            kind,
            f"{service_url}/4",
            [],
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    async def test_from_item_uses_sublayer_when_item_page_url_has_one(
        self, scoped_client, sent_requests
    ):
        layer = await Layer.from_item(scoped_client, f"{ITEM_PAGE_URL}&sublayer=4")

        assert (layer._layer_path, len(sent_requests)) == (
            f"{ITEM_MAP_SERVER_URL}/4",
            1,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [LAYERS_LISTING], ids=["listing"])
    async def test_from_item_requests_only_the_listing_when_layer_name_given(
        self, scoped_client, sent_requests
    ):
        layer = await Layer.from_item(
            scoped_client, make_item_info(), layer_name="Stops"
        )

        assert (layer._layer_path, [request.url.path for request in sent_requests]) == (
            f"{ITEM_MAP_SERVER_URL}/2",
            ["/arcgis/rest/services/IT/Wifi/MapServer/layers"],
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [{"layers": [{"id": 9, "name": "BPD_Data"}]}], ids=["listing"]
    )
    async def test_from_item_returns_only_layer_when_layer_name_is_item_title(
        self, scoped_client
    ):
        item = make_item_info(title="Arrests")

        layer = await Layer.from_item(scoped_client, item, layer_name="Arrests")

        assert layer.layer_id == 9

    @pytest.mark.anyio
    async def test_from_item_raises_without_request_when_layer_is_given_twice(
        self, scoped_client, sent_requests
    ):
        with pytest.raises(InvalidParameterError, match="Pass only one of"):
            await Layer.from_item(
                scoped_client, f"{ITEM_PAGE_URL}&sublayer=4", layer_id=4
            )

        assert sent_requests == []

    @pytest.mark.anyio
    async def test_from_item_raises_when_item_url_is_not_a_feature_or_map_server(
        self, scoped_client
    ):
        item = make_item_info(
            type="Geocoding Service", url=f"{REST_SERVICES_URL}/Locator/GeocodeServer/4"
        )

        with pytest.raises(
            InvalidServiceURL, match="ending in 'FeatureServer' or 'MapServer'"
        ):
            await Layer.from_item(scoped_client, item)


class TestGetLayerMetadata:
    @pytest.mark.anyio
    async def test_returns_response_json(self, feature_layer, mock_client):
        metadata = {"objectIdField": "OBJECTID", "fields": []}
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer._get_layer_metadata()

        assert result == metadata

    @pytest.mark.anyio
    async def test_caches_result_on_first_call(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response({"objectIdField": "OBJECTID"})

        await feature_layer._get_layer_metadata()
        await feature_layer._get_layer_metadata()

        mock_client.get.assert_called_once()

    @pytest.mark.anyio
    async def test_calls_client_with_layer_path(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response({})

        await feature_layer._get_layer_metadata()

        mock_client.get.assert_called_once_with(endpoint=f"{SERVICE_PATH}/0")


class TestObjectidField:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"objectIdField": "FID"}, "FID"),
            (
                {
                    "objectIdField": "FID",
                    "fields": [{"name": "OID", "type": "esriFieldTypeOID"}],
                },
                "FID",
            ),
            (
                {
                    "fields": [
                        {"name": "NAME", "type": "esriFieldTypeString"},
                        {"name": "OID", "type": "esriFieldTypeOID"},
                    ]
                },
                "OID",
            ),
            (
                {
                    "objectIdField": "",
                    "fields": [{"name": "OID", "type": "esriFieldTypeOID"}],
                },
                "OID",
            ),
        ],
        ids=[
            "key",
            "key_over_field_type",
            "field_type_when_key_absent",
            "field_type_when_key_empty",
        ],
    )
    @pytest.mark.anyio
    async def test_returns_objectid_field(
        self, feature_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.objectid_field()

        assert result == expected

    @pytest.mark.parametrize(
        "metadata",
        [
            {},
            {"fields": [{"name": "OBJECTID", "type": "esriFieldTypeInteger"}]},
        ],
        ids=["no_fields", "no_oid_typed_field"],
    )
    @pytest.mark.anyio
    async def test_objectid_field_raises_when_no_oid_field(
        self, feature_layer, mock_client, metadata
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.raises(LayerCapabilityError, match="has no OBJECTID field"):
            await feature_layer.objectid_field()


class TestGlobalidField:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({}, None),
            ({"globalIdField": "GlobalID"}, "GlobalID"),
        ],
        ids=["none_when_absent", "returns_field_name"],
    )
    @pytest.mark.anyio
    async def test_returns_globalid_field(
        self, feature_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.globalid_field()

        assert result == expected


class TestGeometryType:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"geometryType": "esriGeometryPolygon"}, "esriGeometryPolygon"),
            ({}, None),
        ],
        ids=["returns_geometry_type", "none_for_table"],
    )
    @pytest.mark.anyio
    async def test_returns_geometry_type(
        self, feature_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.geometry_type()

        assert result == expected


class TestNameAndLayerType:
    @pytest.mark.parametrize(
        "getter,metadata,expected",
        [
            ("name", {"name": "Parcels"}, "Parcels"),
            ("name", {}, ""),
            ("layer_type", {"type": "Feature Layer"}, "Feature Layer"),
            ("layer_type", {}, ""),
        ],
        ids=["name", "name_missing", "layer_type", "layer_type_missing"],
    )
    @pytest.mark.anyio
    async def test_getter_returns_layer_value_or_empty_when_missing(
        self, feature_layer, mock_client, getter, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await getattr(feature_layer, getter)()

        assert (result, mock_client.get.call_args.kwargs) == (
            expected,
            {"endpoint": f"{SERVICE_PATH}/0"},
        )


class TestAttachmentCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_parsed_from_layer_metadata(
        self, queryable_layer
    ):
        result = await queryable_layer.attachment_capabilities()

        assert result == AttachmentCapabilities.from_metadata(make_layer_metadata())


class TestQueryCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_parsed_from_layer_metadata(
        self, queryable_layer
    ):
        result = await queryable_layer.query_capabilities()

        assert result == QueryCapabilities.from_metadata(make_layer_metadata())


class TestAttachmentFields:
    @pytest.mark.anyio
    async def test_returns_fields_result_from_attachment_fields_key(
        self, feature_layer, mock_client, attachment_fields
    ):
        mock_client.get.return_value = make_response(
            {"attachmentFields": attachment_fields}
        )

        result = await feature_layer.attachment_fields()

        assert isinstance(result, FieldsResult)
        assert result.names == [f["name"] for f in attachment_fields]

    @pytest.mark.anyio
    async def test_returns_empty_fields_result_when_key_absent(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response({})

        result = await feature_layer.attachment_fields()

        assert isinstance(result, FieldsResult)
        assert result.names == []


class TestAttachmentProperties:
    @pytest.mark.anyio
    async def test_returns_attachment_properties_from_metadata(
        self, feature_layer, mock_client, attachment_properties
    ):
        mock_client.get.return_value = make_response(
            {"attachmentProperties": attachment_properties}
        )

        result = await feature_layer.attachment_properties()

        assert result == attachment_properties

    @pytest.mark.anyio
    async def test_returns_empty_list_when_key_absent(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response({})

        result = await feature_layer.attachment_properties()

        assert result == []


class TestFields:
    @pytest.mark.anyio
    async def test_returns_fields_result_with_names(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response(
            {
                "fields": [
                    {"name": "OBJECTID", "type": "esriFieldTypeOID", "editable": False},
                    {"name": "Name", "type": "esriFieldTypeString", "editable": True},
                ]
            }
        )

        result = await feature_layer.fields()

        assert isinstance(result, FieldsResult)
        assert result.names == ["OBJECTID", "Name"]

    @pytest.mark.anyio
    async def test_returns_empty_fields_result_when_key_absent(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response({})

        result = await feature_layer.fields()

        assert isinstance(result, FieldsResult)
        assert result.names == []


class TestEditFieldsInfo:
    @pytest.mark.anyio
    async def test_returns_model_when_editor_tracking_is_on(
        self, feature_layer, mock_client
    ):
        metadata = make_layer_metadata(edit_fields_info=EDIT_FIELDS_INFO)
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.edit_fields_info()

        assert result == EditFieldsInfo.from_metadata(metadata)

    @pytest.mark.anyio
    async def test_returns_none_when_editor_tracking_is_off(self, queryable_layer):
        result = await queryable_layer.edit_fields_info()

        assert result is None


class TestTimeZone:
    @pytest.mark.parametrize(
        "field,expected",
        [
            (None, ZoneInfo("America/Denver")),
            ("EventDate", ZoneInfo("America/Denver")),
            ("created_date", ZoneInfo("UTC")),
            ("last_edited_date", ZoneInfo("UTC")),
        ],
        ids=[
            "layer",
            "date_field",
            "creation_date_field",
            "edit_date_field",
        ],
    )
    @pytest.mark.anyio
    async def test_returns_zone_when_field_is_known(
        self, time_zone_layer, field, expected
    ):
        result = await time_zone_layer.time_zone(field)

        assert result == expected

    @pytest.mark.anyio
    async def test_returns_utc_when_layer_declares_no_zone(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(make_layer_metadata())

        result = await feature_layer.time_zone()

        assert result == ZoneInfo("UTC")

    @pytest.mark.parametrize(
        "field",
        [None, "EventDate", "created_date"],
        ids=["layer", "date_field", "creation_date_field"],
    )
    @pytest.mark.anyio
    async def test_returns_none_when_dates_are_in_unknown_timezone(
        self, feature_layer, mock_client, field
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(
                fields=[
                    {"name": "EventDate", "type": "esriFieldTypeDate"},
                    {"name": "created_date", "type": "esriFieldTypeDate"},
                ],
                date_fields_time_reference=DENVER_TIME_REFERENCE,
                edit_fields_info=EDIT_FIELDS_INFO,
                dates_in_unknown_timezone=True,
            )
        )

        result = await feature_layer.time_zone(field)

        assert result is None

    @pytest.mark.anyio
    async def test_raises_when_field_is_unknown(self, time_zone_layer):
        with pytest.raises(InvalidParameterError, match="Unknown field names: Nope"):
            await time_zone_layer.time_zone("Nope")


class TestFilterOnlyModes:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "method,op_attr,op_result",
        [("count", "_count_op", 7), ("ids", "_ids_op", [1, 2])],
        ids=["count", "ids"],
    )
    @pytest.mark.parametrize(
        "filter_kwargs",
        [
            {},
            {
                "where": "Status = 1",
                "geometry": Point(1, 2),
                "in_sr": 2876,
                "spatial_rel": "relation",
                "relation_param": "T********",
                "distance": 50,
                "units": "meters",
            },
        ],
        ids=["defaults", "all_filter_args"],
    )
    async def test_delegates_filter_to_mode_op(
        self, queryable_layer, mocker, filter_kwargs, method, op_attr, op_result
    ):
        mock_execute = mocker.patch.object(
            getattr(queryable_layer, op_attr), "execute", return_value=op_result
        )

        result = await getattr(queryable_layer, method)(**filter_kwargs)

        mock_execute.assert_called_once_with(QueryFilter(**filter_kwargs))
        assert result == op_result


class TestDistinct:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "kwargs,expected_filter",
        [
            ({}, QueryFilter()),
            (
                {
                    "where": "Status = 1",
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "spatial_rel": "relation",
                    "relation_param": "T********",
                    "distance": 50,
                    "units": "meters",
                },
                QueryFilter(
                    where="Status = 1",
                    geometry=Point(1, 2),
                    in_sr=2876,
                    spatial_rel="relation",
                    relation_param="T********",
                    distance=50,
                    units="meters",
                ),
            ),
        ],
        ids=["defaults", "all_filter_args"],
    )
    async def test_delegates_filter_and_fields_to_distinct_op(
        self, queryable_layer, mocker, distinct_query_result, kwargs, expected_filter
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._distinct_op,
            "execute",
            return_value=distinct_query_result,
        )

        result = await queryable_layer.distinct(["Name"], **kwargs)

        mock_execute.assert_called_once_with(expected_filter, fields=["Name"])
        assert result is distinct_query_result

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "apply_coded_values", [True, False], ids=["applied", "not_applied"]
    )
    async def test_sets_apply_coded_values_on_result_when_requested(
        self, queryable_layer, mocker, distinct_query_result, apply_coded_values
    ):
        mocker.patch.object(
            queryable_layer._distinct_op,
            "execute",
            return_value=distinct_query_result,
        )

        result = await queryable_layer.distinct(
            "Name", apply_coded_values=apply_coded_values
        )

        assert result.apply_coded_values is apply_coded_values


class TestExtent:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "kwargs,expected_filter,expected_out_sr",
        [
            ({}, QueryFilter(), None),
            (
                {
                    "where": "Status = 1",
                    "out_sr": 4326,
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "spatial_rel": "relation",
                    "relation_param": "T********",
                    "distance": 50,
                    "units": "meters",
                },
                QueryFilter(
                    where="Status = 1",
                    geometry=Point(1, 2),
                    in_sr=2876,
                    spatial_rel="relation",
                    relation_param="T********",
                    distance=50,
                    units="meters",
                ),
                4326,
            ),
        ],
        ids=["defaults", "all_args"],
    )
    async def test_delegates_filter_and_out_sr_to_extent_op(
        self, queryable_layer, mocker, kwargs, expected_filter, expected_out_sr
    ):
        extent = ExtentResult(1.0, 2.0, 3.0, 4.0, crs=3857, count=3)
        mock_execute = mocker.patch.object(
            queryable_layer._extent_op, "execute", return_value=extent
        )

        result = await queryable_layer.extent(**kwargs)

        mock_execute.assert_called_once_with(expected_filter, out_sr=expected_out_sr)
        assert result is extent


class TestStatistics:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "kwargs,expected_filter,expected_group_by,expected_having",
        [
            ({}, QueryFilter(), None, None),
            (
                {
                    "group_by": ["Status"],
                    "having": "COUNT(OBJECTID) > 1",
                    "where": "Status = 1",
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "spatial_rel": "relation",
                    "relation_param": "T********",
                    "distance": 50,
                    "units": "meters",
                },
                QueryFilter(
                    where="Status = 1",
                    geometry=Point(1, 2),
                    in_sr=2876,
                    spatial_rel="relation",
                    relation_param="T********",
                    distance=50,
                    units="meters",
                ),
                ["Status"],
                "COUNT(OBJECTID) > 1",
            ),
        ],
        ids=["defaults", "all_args"],
    )
    async def test_delegates_filter_and_stats_to_statistics_op(
        self,
        queryable_layer,
        mocker,
        grouped_statistics_result,
        kwargs,
        expected_filter,
        expected_group_by,
        expected_having,
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._statistics_op,
            "execute",
            return_value=grouped_statistics_result,
        )

        result = await queryable_layer.statistics(
            {"n": ("OBJECTID", "count")}, **kwargs
        )

        mock_execute.assert_called_once_with(
            expected_filter,
            specs=make_specs({"n": ("OBJECTID", "count")}),
            group_by=expected_group_by,
            having=expected_having,
        )
        assert result is grouped_statistics_result

    @pytest.mark.anyio
    async def test_raises_before_executing_when_layer_lacks_percentile_support(
        self, feature_layer, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_percentile_statistics=False)
        )
        mock_execute = mocker.patch.object(feature_layer._statistics_op, "execute")

        with pytest.raises(
            LayerCapabilityError, match="does not support percentile statistics"
        ):
            await feature_layer.statistics(
                {"p": ("Score", "percentile_continuous", 0.5)}
            )

        mock_execute.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "apply_coded_values", [True, False], ids=["applied", "not_applied"]
    )
    async def test_sets_apply_coded_values_on_result_when_requested(
        self, queryable_layer, mocker, grouped_statistics_result, apply_coded_values
    ):
        mocker.patch.object(
            queryable_layer._statistics_op,
            "execute",
            return_value=grouped_statistics_result,
        )

        result = await queryable_layer.statistics(
            {"n": ("OBJECTID", "count")},
            group_by="Status",
            apply_coded_values=apply_coded_values,
        )

        assert result.apply_coded_values is apply_coded_values


class TestQuery:
    @pytest.mark.anyio
    async def test_delegates_all_args_to_query_op(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )
        geometry = Point(1, 2)

        result = await queryable_layer.query(
            where="Status = 1",
            out_fields=["OBJECTID"],
            return_geometry=True,
            out_sr=4326,
            order_by=["Name DESC"],
            result_offset=10,
            result_record_count=5,
            geometry=geometry,
            in_sr=2876,
            spatial_rel="relation",
            relation_param="T********",
            distance=50,
            units="meters",
        )

        mock_execute.assert_called_once_with(
            QueryFilter(
                where="Status = 1",
                geometry=geometry,
                in_sr=2876,
                spatial_rel="relation",
                relation_param="T********",
                distance=50,
                units="meters",
            ),
            out_fields=["OBJECTID"],
            return_geometry=True,
            out_sr=4326,
            order_by=["Name DESC"],
            result_offset=10,
            result_record_count=5,
        )
        assert result is geojson_query_result

    @pytest.mark.anyio
    async def test_default_args_forwarded_to_query_op(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        await queryable_layer.query()

        mock_execute.assert_called_once_with(
            QueryFilter(),
            out_fields=None,
            return_geometry=True,
            out_sr=None,
            order_by=None,
            result_offset=None,
            result_record_count=None,
        )

    @pytest.mark.anyio
    async def test_sets_apply_coded_values_on_result_when_true(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        result = await queryable_layer.query(apply_coded_values=True)

        assert result.apply_coded_values is True

    @pytest.mark.anyio
    async def test_apply_coded_values_false_returns_result_unchanged(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        result = await queryable_layer.query(apply_coded_values=False)

        assert result is geojson_query_result


class TestLegacySurface:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "method,kwargs",
        [("query", {}), ("query_attachments", {"object_ids": [1]})],
        ids=["query", "query_attachments"],
    )
    async def test_raises_type_error_when_given_a_raw_kwarg(
        self, queryable_layer, method, kwargs
    ):
        with pytest.raises(TypeError, match="unexpected keyword argument 'resultType'"):
            await getattr(queryable_layer, method)(resultType="tile", **kwargs)

    def test_has_no_supports_accessors_when_inspected(self):
        result = [name for name in dir(Layer) if name.startswith("supports_")]

        assert result == []


class TestCheckDistinctCapabilities:
    @pytest.mark.anyio
    async def test_raises_when_layer_does_not_support_distinct(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_distinct=False)
        )

        with pytest.raises(LayerCapabilityError, match="does not support distinct"):
            await feature_layer._check_distinct_capabilities()

    @pytest.mark.anyio
    async def test_passes_when_layer_supports_distinct(self, queryable_layer):
        await queryable_layer._check_distinct_capabilities()


class TestCheckStatisticsCapabilities:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "metadata_kwargs,stats,having,match",
        [
            (
                {"supports_statistics": False},
                {"n": ("OBJECTID", "count")},
                None,
                "does not support statistics",
            ),
            (
                {"supports_having_clause": False},
                {"n": ("OBJECTID", "count")},
                "COUNT(OBJECTID) > 1",
                "does not support HAVING clauses",
            ),
            (
                {"supports_percentile_statistics": False},
                {"p": ("Score", "percentile_continuous", 0.5)},
                None,
                "does not support percentile statistics",
            ),
        ],
        ids=["statistics_unsupported", "having_unsupported", "percentile_unsupported"],
    )
    async def test_raises_when_layer_cannot_compute_statistics(
        self, feature_layer, mock_client, metadata_kwargs, stats, having, match
    ):
        specs = make_specs(stats)
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        with pytest.raises(LayerCapabilityError, match=match):
            await feature_layer._check_statistics_capabilities(specs, having)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "metadata_kwargs",
        [{"supports_having_clause": False}, {"supports_percentile_statistics": False}],
        ids=["having_unsupported", "percentile_unsupported"],
    )
    async def test_passes_when_unsupported_feature_is_not_requested(
        self, feature_layer, mock_client, metadata_kwargs
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        await feature_layer._check_statistics_capabilities(
            make_specs({"n": ("OBJECTID", "count")}), None
        )

    @pytest.mark.anyio
    async def test_passes_when_layer_supports_statistics_having_and_percentile(
        self, queryable_layer
    ):
        specs = make_specs({"p": ("Score", "percentile_continuous", 0.5)})

        await queryable_layer._check_statistics_capabilities(
            specs, "COUNT(OBJECTID) > 1"
        )


class TestResolveStatSpecs:
    def test_returns_specs_in_stats_order_when_valid(self, feature_layer):
        stats = {
            "p": ("Score", "percentile_discrete", 0.9, "desc"),
            "n": ("OBJECTID", "count"),
        }

        result = feature_layer._resolve_stat_specs(stats)

        assert result == make_specs(stats)

    @pytest.mark.parametrize(
        "stats,match",
        [
            ({}, "non-empty dict"),
            ([("OBJECTID", "count")], "non-empty dict"),
            ({"n": "count"}, r"stats\['n'\] must be \(field, statistic\)"),
            ({"n": ("OBJECTID",)}, r"stats\['n'\] must be \(field, statistic\)"),
            (
                {"n": ("Score", "percentile_discrete", 0.5, "desc", "x")},
                r"stats\['n'\] must be \(field, statistic\)",
            ),
            ({"n": ("count", "OBJECTID")}, "Invalid statistic: OBJECTID"),
        ],
        ids=[
            "empty_stats",
            "stats_not_dict",
            "spec_not_tuple",
            "spec_too_short",
            "spec_too_long",
            "spec_reversed",
        ],
    )
    def test_raises_when_stats_are_invalid(self, feature_layer, stats, match):
        with pytest.raises(InvalidParameterError, match=match):
            feature_layer._resolve_stat_specs(stats)


class TestCheckExtentCapabilities:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "metadata_kwargs,match",
        [
            ({"geometry_type": None}, "has no geometry"),
            (
                {"supports_returning_query_extent": False},
                "does not support returning a query extent",
            ),
        ],
        ids=["table", "extent_unsupported"],
    )
    async def test_raises_when_layer_cannot_return_extent(
        self, feature_layer, mock_client, metadata_kwargs, match
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        with pytest.raises(LayerCapabilityError, match=match):
            await feature_layer._check_extent_capabilities()

    @pytest.mark.anyio
    async def test_passes_when_layer_can_return_extent(self, queryable_layer):
        await queryable_layer._check_extent_capabilities()


class TestCheckFilterCapabilities:
    @pytest.mark.anyio
    async def test_passes_when_filter_omits_spatial_rel_and_distance(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(
                supported_spatial_relationships=[], supports_query_with_distance=False
            )
        )

        await feature_layer._check_filter_capabilities(
            QueryFilter(geometry=Point(1, 2), in_sr=2876)
        )


class TestResolveQueryFilter:
    @pytest.mark.anyio
    async def test_returns_filter_built_from_args(self, queryable_layer):
        geometry = Point(1, 2)

        result = await queryable_layer._resolve_query_filter(
            "Status = 1",
            geometry=geometry,
            in_sr=2876,
            spatial_rel="relation",
            relation_param="T********",
            distance=50,
            units="meters",
        )

        assert result == QueryFilter(
            where="Status = 1",
            geometry=geometry,
            in_sr=2876,
            spatial_rel="relation",
            relation_param="T********",
            distance=50,
            units="meters",
        )

    @pytest.mark.anyio
    async def test_raises_when_query_not_supported(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(capabilities="Create,Update")
        )

        with pytest.raises(LayerCapabilityError, match="does not support query"):
            await feature_layer._resolve_query_filter("1=1", **DEFAULT_FILTER_KWARGS)

    @pytest.mark.anyio
    async def test_raises_when_spatial_rel_not_supported(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(
                supported_spatial_relationships=["esriSpatialRelIntersects"]
            )
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support spatial_rel='within'"
        ):
            await feature_layer._resolve_query_filter(
                "1=1",
                **{
                    **DEFAULT_FILTER_KWARGS,
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "spatial_rel": "within",
                },
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "supported",
        [["esriSpatialRelWithin"], None],
        ids=["advertised", "not_advertised"],
    )
    async def test_returns_filter_when_spatial_rel_not_ruled_out(
        self, feature_layer, mock_client, supported
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supported_spatial_relationships=supported)
        )

        result = await feature_layer._resolve_query_filter(
            "1=1",
            **{
                **DEFAULT_FILTER_KWARGS,
                "geometry": Point(1, 2),
                "in_sr": 2876,
                "spatial_rel": "within",
            },
        )

        assert result.spatial_rel == "within"

    @pytest.mark.anyio
    async def test_raises_when_spatial_rel_is_unknown(self, queryable_layer):
        with pytest.raises(InvalidParameterError, match="Invalid spatial_rel: near"):
            await queryable_layer._resolve_query_filter(
                "1=1",
                **{
                    **DEFAULT_FILTER_KWARGS,
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "spatial_rel": "near",
                },
            )

    @pytest.mark.anyio
    async def test_raises_when_distance_not_supported(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_query_with_distance=False)
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying with a distance"
        ):
            await feature_layer._resolve_query_filter(
                "1=1",
                **{
                    **DEFAULT_FILTER_KWARGS,
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "distance": 50,
                    "units": "meters",
                },
            )


class TestResolveLayerName:
    @pytest.mark.parametrize(
        "layer_name,item_title,expected",
        [
            ("Stops", "City Transit", 2),
            ("Riders", "City Transit", 0),
            ("Stops", "Stops", 2),
        ],
        ids=["layer", "table", "name_is_also_item_title"],
    )
    @pytest.mark.anyio
    async def test_returns_layer_id_when_name_matches(
        self, listed_service, layer_name, item_title, expected
    ):
        result = await Layer._resolve_layer_name(listed_service, layer_name, item_title)

        assert result == expected

    @pytest.mark.parametrize(
        "listing",
        [
            {"layers": [{"id": 9, "name": "BPD_Data"}], "tables": []},
            {"layers": [], "tables": [{"id": 9, "name": "BPD_Data"}]},
        ],
        ids=["one_layer", "one_table"],
    )
    @pytest.mark.anyio
    async def test_returns_only_layer_id_when_name_is_item_title(
        self, feature_service, mock_client, listing
    ):
        mock_client.get.return_value = make_response(listing)

        result = await Layer._resolve_layer_name(feature_service, "Arrests", "Arrests")

        assert result == 9

    @pytest.mark.parametrize(
        "layer_name,hint",
        [
            ("Routes", ""),
            ("stops", ""),
            ("City Transit", " (that is the item's title, not a layer's name)"),
        ],
        ids=["unknown", "wrong_case", "title_of_several_layers"],
    )
    @pytest.mark.anyio
    async def test_raises_listing_names_when_name_matches_none(
        self, listed_service, layer_name, hint
    ):
        with pytest.raises(
            InvalidParameterError,
            match=re.escape(
                f"has no layer named {layer_name!r}{hint}; "
                "its layers are ['Transit', 'Stops', 'Riders']."
            ),
        ):
            await Layer._resolve_layer_name(listed_service, layer_name, "City Transit")

    @pytest.mark.anyio
    async def test_raises_listing_ids_when_name_matches_several(
        self, feature_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            {
                "layers": [{"id": 1, "name": "Stops"}, {"id": 4, "name": "Routes"}],
                "tables": [{"id": 7, "name": "Stops"}],
            }
        )

        with pytest.raises(
            InvalidParameterError,
            match=re.escape("several layers named 'Stops', with ids [1, 7]"),
        ):
            await Layer._resolve_layer_name(feature_service, "Stops", "City Transit")


class TestResolveRequestedLayer:
    @pytest.mark.parametrize(
        "layer_id,layer_name,sublayer,expected",
        [
            (0, None, None, ("layer_id", 0)),
            (None, "Stops", None, ("layer_name", "Stops")),
            (None, None, 4, ("sublayer", 4)),
            (None, None, None, None),
        ],
        ids=["layer_id_zero", "layer_name", "sublayer", "none_given"],
    )
    def test_returns_source_and_value_when_at_most_one_is_given(
        self, layer_id, layer_name, sublayer, expected
    ):
        result = Layer._resolve_requested_layer(layer_id, layer_name, sublayer)

        assert result == expected

    @pytest.mark.parametrize(
        "layer_id,layer_name,sublayer,given",
        [
            (4, None, 4, "layer_id and sublayer"),
            (None, "Stops", 4, "layer_name and sublayer"),
            (0, "Stops", None, "layer_id and layer_name"),
            (0, "Stops", 4, "layer_id and layer_name and sublayer"),
        ],
        ids=[
            "layer_id_sublayer",
            "layer_name_sublayer",
            "layer_id_layer_name",
            "all_three",
        ],
    )
    def test_raises_naming_sources_when_several_are_given(
        self, layer_id, layer_name, sublayer, given
    ):
        with pytest.raises(InvalidParameterError, match=f"only one of .*got {given}"):
            Layer._resolve_requested_layer(layer_id, layer_name, sublayer)


class TestResolveTargetLayer:
    @pytest.mark.parametrize(
        "item_layer_id,requested,expected",
        [
            (0, None, 0),
            (None, ("layer_id", 0), 0),
            (None, ("sublayer", 4), 4),
            (None, ("layer_name", "Stops"), "Stops"),
        ],
        ids=["item_url", "layer_id", "sublayer", "layer_name"],
    )
    def test_returns_target_when_one_side_names_a_layer(
        self, item_info, item_layer_id, requested, expected
    ):
        result = Layer._resolve_target_layer(
            item_info, ITEM_MAP_SERVER_URL, item_layer_id, requested
        )

        assert result == expected

    @pytest.mark.parametrize(
        "requested",
        [("layer_id", 2), ("layer_name", "Stops"), ("sublayer", 2)],
        ids=["layer_id", "layer_name", "sublayer"],
    )
    def test_raises_naming_source_when_item_already_points_at_layer(
        self, item_info, requested
    ):
        with pytest.raises(
            InvalidParameterError,
            match=(
                f"already points at layer 2 .*drop {requested[0]}; use Layer.from_url"
            ),
        ):
            Layer._resolve_target_layer(item_info, ITEM_MAP_SERVER_URL, 2, requested)

    def test_raises_when_neither_side_names_a_layer(self, item_info):
        with pytest.raises(InvalidParameterError, match="points at the service"):
            Layer._resolve_target_layer(item_info, ITEM_MAP_SERVER_URL, None, None)


class TestQueryAttachments:
    @pytest.mark.anyio
    async def test_raises_when_query_attachments_not_supported(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_query_attachments=False)
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying attachments"
        ):
            await feature_layer.query_attachments(object_ids=[1])

    @pytest.mark.anyio
    async def test_raises_when_count_only_unsupported(self, feature_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_query_attachments_count_only=False)
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying attachment counts"
        ):
            await feature_layer.query_attachments(
                object_ids=[1], return_count_only=True
            )

    @pytest.mark.anyio
    async def test_propagates_invalid_parameter_error_from_op(
        self, queryable_layer, mock_client
    ):
        with pytest.raises(InvalidParameterError, match="at least one"):
            await queryable_layer.query_attachments()

        mock_client.get.assert_called_once_with(endpoint=queryable_layer._layer_path)

    @pytest.mark.anyio
    async def test_delegates_all_args_to_op(
        self, queryable_layer, mocker, attachments_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_attachments_op,
            "execute",
            return_value=attachments_query_result,
        )

        result = await queryable_layer.query_attachments(
            object_ids=[1, 2], attachment_types=["jpeg"], return_url=True
        )

        mock_execute.assert_called_once_with(
            object_ids=[1, 2],
            global_ids=None,
            definition_expression=None,
            attachments_definition_expression=None,
            attachment_types=["jpeg"],
            size=None,
            keywords=None,
            return_url=True,
            return_metadata=None,
            order_by_fields=None,
            result_offset=None,
            result_record_count=None,
            return_count_only=False,
        )
        assert result is attachments_query_result


class TestResolveHashField:
    @pytest.mark.anyio
    async def test_returns_none_when_no_hash_field_is_given(self, diff_layer):
        df = pd.DataFrame({"Name": ["a"]})

        hashes = await diff_layer._resolve_hash_field(df, None, ["Name"])

        assert hashes is None

    @pytest.mark.parametrize(
        "hash_field,df,match",
        [
            ("RowHash", pd.DataFrame({"Name": ["a"]}), "'RowHash' is not in df"),
            (
                "Name",
                pd.DataFrame({"Name": ["a"]}),
                "'Name' can't also be one of key_fields",
            ),
            (
                "Extra",
                pd.DataFrame({"Name": ["a"], "Extra": ["x"]}),
                "'Extra' must be an editable String field",
            ),
            (
                "SyncedBy",
                pd.DataFrame({"Name": ["a"], "SyncedBy": ["x"]}),
                "'SyncedBy' must be an editable String field",
            ),
            (
                "Status",
                pd.DataFrame({"Name": ["a"], "Status": [1]}),
                "'Status' must be an editable String field",
            ),
        ],
        ids=[
            "missing_from_df",
            "a_key_field",
            "missing_from_layer",
            "not_editable",
            "not_string",
        ],
    )
    @pytest.mark.anyio
    async def test_raises_when_the_hash_cannot_be_stored(
        self, diff_layer, hash_field, df, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await diff_layer._resolve_hash_field(df, hash_field, ["Name"])

    @pytest.mark.anyio
    async def test_raises_naming_the_values_when_a_hash_is_longer_than_the_field(
        self, diff_layer
    ):
        df = pd.DataFrame({"Name": ["a", "b"], "RowHash": ["a" * 9, "ok"]})

        with pytest.raises(
            InvalidParameterError,
            match=(
                r"would update on every run:\n  'RowHash': 1 value\(s\) are "
                r"longer than the field's 8 UTF-8 bytes\. Examples: \['aaaaaaaaa'\]"
            ),
        ):
            await diff_layer._resolve_hash_field(df, "RowHash", ["Name"])

    @pytest.mark.anyio
    async def test_returns_hashes_as_strings_on_the_index_when_valid(self, diff_layer):
        df = pd.DataFrame(
            {"Name": ["a", "b", "c"], "RowHash": [123, "a1", None]},
            index=[10, 20, 30],
        )

        hashes = await diff_layer._resolve_hash_field(df, "RowHash", ["Name"])

        assert hashes is not None
        assert hashes.to_dict() == {10: "123", 20: "a1", 30: None}


class TestResolveKeys:
    @pytest.mark.parametrize(
        "key_fields,df,match",
        [
            ([], pd.DataFrame({"Name": ["a"]}), "must not be empty"),
            (["Score"], pd.DataFrame({"Name": ["a"]}), r"not in df: \['Score'\]"),
            (
                ["Extra"],
                pd.DataFrame({"Extra": ["a"]}),
                r"not in the layer: \['Extra'\]",
            ),
            (
                ["Shape"],
                pd.DataFrame({"Shape": ["a"]}),
                r"DateOnly or Date fields; got \{'Shape': 'Geometry'\}",
            ),
            (
                ["Notes"],
                pd.DataFrame({"Notes": ["a"]}),
                r"DateOnly or Date fields; got \{'Notes': 'XML'\}",
            ),
            (
                ["Reading"],
                pd.DataFrame({"Reading": [30.19]}),
                r"DateOnly or Date fields; got \{'Reading': 'Double'\}",
            ),
            (
                ["Name", "EventTime"],
                pd.DataFrame({"Name": ["a"], "EventTime": ["13:45:30"]}),
                r"DateOnly or Date fields; got \{'EventTime': 'TimeOnly'\}",
            ),
        ],
        ids=[
            "empty",
            "missing_from_df",
            "missing_from_layer",
            "geometry_field",
            "xml_field",
            "double_field",
            "time_only_beside_a_supported_field",
        ],
    )
    @pytest.mark.anyio
    async def test_raises_when_key_fields_cannot_be_compared(
        self, keyed_layer, key_fields, df, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await keyed_layer._resolve_keys(df, key_fields)

    @pytest.mark.anyio
    async def test_raises_one_error_naming_every_problem_when_keys_cannot_match(
        self, keyed_layer
    ):
        df = pd.DataFrame({"Name": [None, "a"], "Status": [1, "abc"]})

        with pytest.raises(
            InvalidParameterError,
            match=(
                r"'Name': 1 value\(s\) are null\.\n"
                r"  'Status': 1 value\(s\) can't be converted to Integer"
            ),
        ):
            await keyed_layer._resolve_keys(df, ["Name", "Status"])

    @pytest.mark.anyio
    async def test_returns_converted_keys_when_every_key_can_match(self, keyed_layer):
        df = pd.DataFrame({"Name": ["a", "b"], "Status": ["5", 6.0], "Score": [1, 2]})

        keys = await keyed_layer._resolve_keys(df, ["Name", "Status"])

        assert keys.to_dict("list") == {"Name": ["a", "b"], "Status": [5, 6]}

    @pytest.mark.anyio
    async def test_returns_keys_when_the_key_is_not_editable(self, keyed_layer):
        df = pd.DataFrame({"OBJECTID": [1, 2]})

        keys = await keyed_layer._resolve_keys(df, ["OBJECTID"])

        assert keys["OBJECTID"].tolist() == [1, 2]


class TestEditCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_parsed_from_layer_metadata(
        self, feature_layer, mock_client
    ):
        metadata = make_layer_metadata(capabilities="Query,Update,Editing")
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.edit_capabilities()

        assert result == EditCapabilities.from_metadata(metadata)


class TestApplyEdits:
    @pytest.mark.anyio
    async def test_raises_when_not_supported(self, feature_layer, mocker):
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(apply_edits=False),
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support edit operations"
        ):
            await feature_layer.apply_edits()

    @pytest.mark.anyio
    async def test_delegates_to_apply_edits_op(self, feature_layer, mocker):
        df = pd.DataFrame({"Name": ["Alice"]})
        expected = make_apply_edits_result()
        mocker.patch.object(
            feature_layer, "edit_capabilities", return_value=make_edit_capabilities()
        )
        mock_execute = mocker.patch.object(
            feature_layer._apply_edits_op, "execute", return_value=expected
        )

        result = await feature_layer.apply_edits(adds=df, rollback_on_failure=True)

        mock_execute.assert_called_once_with(
            adds=df,
            updates=None,
            deletes=None,
            rollback_on_failure=True,
            apply_coded_values=False,
            use_server_async=None,
            max_batch_bytes=None,
            poll_timeout=None,
        )
        assert result is expected

    @pytest.mark.anyio
    async def test_threads_apply_coded_values_true_to_execute(
        self, feature_layer, mocker
    ):
        df = pd.DataFrame({"Status": ["Active"]})
        expected = make_apply_edits_result()
        mocker.patch.object(
            feature_layer, "edit_capabilities", return_value=make_edit_capabilities()
        )
        mock_execute = mocker.patch.object(
            feature_layer._apply_edits_op, "execute", return_value=expected
        )

        await feature_layer.apply_edits(adds=df, apply_coded_values=True)

        mock_execute.assert_called_once_with(
            adds=df,
            updates=None,
            deletes=None,
            rollback_on_failure=True,
            apply_coded_values=True,
            use_server_async=None,
            max_batch_bytes=None,
            poll_timeout=None,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "kwargs,rollback_supported,expected",
        [
            ({}, True, True),
            ({"rollback_on_failure": True}, False, True),
            ({"rollback_on_failure": False}, True, False),
            pytest.param(
                {"rollback_on_failure": False},
                False,
                True,
                marks=pytest.mark.filterwarnings("ignore:.*rollbackOnFailure=False"),
            ),
        ],
        ids=[
            "default",
            "rollback_unsupported",
            "no_rollback_supported",
            "no_rollback_unsupported",
        ],
    )
    async def test_forwards_effective_rollback_to_execute_when_requested(
        self,
        feature_layer,
        mock_apply_edits_execute,
        mocker,
        kwargs,
        rollback_supported,
        expected,
    ):
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(rollback_on_failure=rollback_supported),
        )

        await feature_layer.apply_edits(deletes=[1], **kwargs)

        assert mock_apply_edits_execute.call_args.kwargs["rollback_on_failure"] is (
            expected
        )

    @pytest.mark.anyio
    async def test_warns_when_rollback_disabled_on_unsupported_layer(
        self, feature_layer, mock_apply_edits_execute, mocker
    ):
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(rollback_on_failure=False),
        )

        with pytest.warns(
            UserWarning, match=r"does not support rollbackOnFailure=False"
        ):
            await feature_layer.apply_edits(deletes=[1], rollback_on_failure=False)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "kwargs,rollback_supported",
        [
            ({}, False),
            ({"rollback_on_failure": True}, False),
            ({"rollback_on_failure": False}, True),
        ],
        ids=["default_unsupported", "rollback_unsupported", "no_rollback_supported"],
    )
    async def test_no_warning_when_rollback_request_is_honored(
        self,
        feature_layer,
        mock_apply_edits_execute,
        mocker,
        recwarn,
        kwargs,
        rollback_supported,
    ):
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(rollback_on_failure=rollback_supported),
        )

        await feature_layer.apply_edits(deletes=[1], **kwargs)

        assert len(recwarn) == 0

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "per_call,client_default,async_supported,expected",
        [
            (None, None, False, None),
            (True, None, True, True),
            (None, True, True, True),
            (False, True, True, False),
            pytest.param(
                True,
                None,
                False,
                False,
                marks=pytest.mark.filterwarnings("ignore:.*async applyEdits"),
            ),
            pytest.param(
                None,
                True,
                False,
                False,
                marks=pytest.mark.filterwarnings("ignore:.*async applyEdits"),
            ),
        ],
        ids=[
            "default-auto",
            "per-call-true-supported",
            "client-true-supported",
            "per-call-false-overrides-client-true",
            "per-call-true-unsupported",
            "client-true-unsupported",
        ],
    )
    async def test_forwards_effective_use_server_async_to_execute(
        self,
        feature_layer,
        mock_apply_edits_execute,
        mocker,
        per_call,
        client_default,
        async_supported,
        expected,
    ):
        feature_layer._client._use_server_async = client_default
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(async_apply_edits=async_supported),
        )

        await feature_layer.apply_edits(deletes=[1], use_server_async=per_call)

        assert mock_apply_edits_execute.call_args.kwargs["use_server_async"] is (
            expected
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "per_call,client_default",
        [(True, None), (None, True)],
        ids=["per-call", "client"],
    )
    async def test_warns_when_server_async_requested_on_unsupported_layer(
        self,
        feature_layer,
        mock_apply_edits_execute,
        mocker,
        per_call,
        client_default,
    ):
        feature_layer._client._use_server_async = client_default
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(async_apply_edits=False),
        )

        with pytest.warns(UserWarning, match=r"does not support async applyEdits"):
            await feature_layer.apply_edits(deletes=[1], use_server_async=per_call)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "capabilities,kwargs",
        [
            (
                make_edit_capabilities(rollback_on_failure=False),
                {"rollback_on_failure": False},
            ),
            (
                make_edit_capabilities(async_apply_edits=False),
                {"use_server_async": True},
            ),
        ],
        ids=["rollback", "server_async"],
    )
    async def test_warning_points_at_caller_when_layer_cannot_honor_setting(
        self, feature_layer, mock_apply_edits_execute, mocker, capabilities, kwargs
    ):
        mocker.patch.object(
            feature_layer, "edit_capabilities", return_value=capabilities
        )

        with pytest.warns(UserWarning) as record:
            await feature_layer.apply_edits(deletes=[1], **kwargs)

        assert record[0].filename == __file__

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "per_call,client_default,async_supported",
        [
            (None, None, False),
            (False, None, False),
            (True, None, True),
            (None, True, True),
        ],
        ids=["default-auto", "false-unsupported", "true-supported", "client-true"],
    )
    async def test_no_warning_when_server_async_request_is_honored(
        self,
        feature_layer,
        mock_apply_edits_execute,
        mocker,
        recwarn,
        per_call,
        client_default,
        async_supported,
    ):
        feature_layer._client._use_server_async = client_default
        mocker.patch.object(
            feature_layer,
            "edit_capabilities",
            return_value=make_edit_capabilities(async_apply_edits=async_supported),
        )

        await feature_layer.apply_edits(deletes=[1], use_server_async=per_call)

        assert len(recwarn) == 0

    @pytest.mark.anyio
    async def test_forwards_max_batch_bytes_and_poll_timeout_to_execute(
        self, feature_layer, mock_apply_edits_execute
    ):
        await feature_layer.apply_edits(
            deletes=[1], max_batch_bytes=500_000, poll_timeout=60.0
        )

        assert mock_apply_edits_execute.call_args.kwargs["max_batch_bytes"] == 500_000
        assert mock_apply_edits_execute.call_args.kwargs["poll_timeout"] == 60.0


class TestAppend:
    @pytest.mark.anyio
    async def test_delegates_to_apply_edits_with_adds(self, feature_layer, mocker):
        df = pd.DataFrame({"Name": ["Alice"]})
        expected = make_apply_edits_result()
        mock_apply = mocker.patch.object(
            feature_layer, "apply_edits", return_value=expected
        )

        result = await feature_layer.append(df)

        mock_apply.assert_called_once_with(
            adds=df, apply_coded_values=False, **DEFAULT_BATCHING_KWARGS
        )
        assert result is expected


class TestUpsert:
    @pytest.mark.anyio
    async def test_routes_adds_and_updates(self, editable_layer, mocker):
        adds_df = pd.DataFrame({"Name": ["Alice"]})
        updates_df = pd.DataFrame({"Name": ["Bob"], "OBJECTID": [1]})
        mocker.patch.object(
            editable_layer,
            "_diff",
            return_value=(
                adds_df,
                updates_df,
                pd.DataFrame(columns=["OBJECTID", "Name"]),
            ),
        )
        mock_apply = mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await editable_layer.upsert(adds_df, ["Name"])

        mock_apply.assert_called_once_with(
            adds=adds_df,
            updates=updates_df,
            **DEFAULT_BATCHING_KWARGS,
        )

    @pytest.mark.parametrize(
        "adds_rows,updates_rows",
        [
            ([], [{"Name": "Bob", "OBJECTID": 1}]),
            ([{"Name": "Alice"}], []),
        ],
        ids=["empty_adds", "empty_updates"],
    )
    @pytest.mark.anyio
    async def test_passes_none_for_empty_partition(
        self, editable_layer, mocker, adds_rows, updates_rows
    ):
        adds_df = (
            pd.DataFrame(adds_rows) if adds_rows else pd.DataFrame(columns=["Name"])
        )
        updates_df = (
            pd.DataFrame(updates_rows)
            if updates_rows
            else pd.DataFrame(columns=["Name"])
        )
        mocker.patch.object(
            editable_layer,
            "_diff",
            return_value=(
                adds_df,
                updates_df,
                pd.DataFrame(columns=["OBJECTID", "Name"]),
            ),
        )
        mock_apply = mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await editable_layer.upsert(adds_df, ["Name"])

        mock_apply.assert_called_once_with(
            adds=None if adds_df.empty else adds_df,
            updates=None if updates_df.empty else updates_df,
            **DEFAULT_BATCHING_KWARGS,
        )

    @pytest.mark.anyio
    async def test_sends_no_apply_edits_request_when_every_row_is_unchanged(
        self, editable_layer, diff_layer, stub_diff_query, mock_client
    ):
        stub_diff_query(
            pd.DataFrame(
                {"OBJECTID": [1, 2], "Name": ["Alice", "Bob"], "RowHash": ["aa", "bb"]}
            )
        )
        df = pd.DataFrame({"Name": ["Alice", "Bob"], "RowHash": ["aa", "bb"]})

        result = await diff_layer.upsert(df, ["Name"], hash_field="RowHash")

        assert (result.add_results, result.update_results) == ([], [])
        mock_client.post.assert_not_called()


class TestSync:
    @pytest.mark.anyio
    async def test_routes_all_three(self, editable_layer, mocker):
        adds_df = pd.DataFrame({"Name": ["Alice"]})
        updates_df = pd.DataFrame({"Name": ["Bob"], "OBJECTID": [1]})
        deletes_df = pd.DataFrame({"OBJECTID": [2, 3], "Name": ["Cy", "Dee"]})
        expected = make_apply_edits_result()
        mocker.patch.object(
            editable_layer, "_diff", return_value=(adds_df, updates_df, deletes_df)
        )
        mock_apply = mocker.patch.object(
            editable_layer, "apply_edits", return_value=expected
        )

        await editable_layer.sync(adds_df, ["Name"])

        mock_apply.assert_called_once_with(
            adds=adds_df,
            updates=updates_df,
            deletes=deletes_df,
            **DEFAULT_BATCHING_KWARGS,
        )

    @pytest.mark.anyio
    async def test_passes_none_for_empty_deletes(self, editable_layer, mocker):
        adds_df = pd.DataFrame({"Name": ["Alice"]})
        updates_df = pd.DataFrame({"Name": ["Bob"], "OBJECTID": [1]})
        mocker.patch.object(
            editable_layer,
            "_diff",
            return_value=(
                adds_df,
                updates_df,
                pd.DataFrame(columns=["OBJECTID", "Name"]),
            ),
        )
        mock_apply = mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await editable_layer.sync(adds_df, ["Name"])

        mock_apply.assert_called_once_with(
            adds=adds_df,
            updates=updates_df,
            deletes=None,
            **DEFAULT_BATCHING_KWARGS,
        )


class TestEditWrappers:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "method,extra_args",
        [("append", ()), ("upsert", (["Name"],)), ("sync", (["Name"],))],
        ids=["append", "upsert", "sync"],
    )
    async def test_forwards_batching_kwargs_to_apply_edits(
        self, editable_layer, mocker, method, extra_args
    ):
        df = pd.DataFrame({"Name": ["Alice"]})
        batching_kwargs = {
            "rollback_on_failure": False,
            "use_server_async": False,
            "max_batch_bytes": 500_000,
            "poll_timeout": 60.0,
        }
        mocker.patch.object(
            editable_layer,
            "_diff",
            return_value=(
                df,
                pd.DataFrame(columns=["Name"]),
                pd.DataFrame(columns=["OBJECTID", "Name"]),
            ),
        )
        mock_apply = mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await getattr(editable_layer, method)(df, *extra_args, **batching_kwargs)

        assert {
            key: mock_apply.call_args.kwargs[key] for key in batching_kwargs
        } == batching_kwargs

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "method,find_deletes",
        [("upsert", False), ("sync", True)],
        ids=["upsert", "sync"],
    )
    async def test_finds_deletes_only_when_syncing(
        self, editable_layer, mocker, method, find_deletes
    ):
        df = pd.DataFrame({"Name": ["Alice"]})
        mock_diff = mocker.patch.object(
            editable_layer,
            "_diff",
            return_value=(
                df,
                pd.DataFrame(columns=["Name"]),
                pd.DataFrame(columns=["OBJECTID", "Name"]),
            ),
        )
        mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await getattr(editable_layer, method)(df, ["Name"])

        assert mock_diff.call_args.kwargs["find_deletes"] == find_deletes

    @pytest.mark.anyio
    @pytest.mark.parametrize("method", ["upsert", "sync"], ids=["upsert", "sync"])
    async def test_forwards_hash_field_to_diff_when_given(
        self, editable_layer, mocker, method
    ):
        df = pd.DataFrame({"Name": ["Alice"], "RowHash": ["a1"]})
        empty = pd.DataFrame(columns=["OBJECTID", "Name"])
        mock_diff = mocker.patch.object(
            editable_layer, "_diff", return_value=(df, empty, empty)
        )
        mocker.patch.object(
            editable_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await getattr(editable_layer, method)(df, ["Name"], hash_field="RowHash")

        assert mock_diff.call_args.kwargs["hash_field"] == "RowHash"

    @pytest.mark.anyio
    @pytest.mark.parametrize("method", ["upsert", "sync"], ids=["upsert", "sync"])
    async def test_sends_codes_when_apply_coded_values_translates_names(
        self, editable_layer, keyed_layer, mocker, method
    ):
        df = pd.DataFrame({"Name": ["Alice"], "Status": ["Active"]})
        empty = pd.DataFrame(columns=["OBJECTID", "Name"])
        mock_diff = mocker.patch.object(
            keyed_layer, "_diff", return_value=(df, empty, empty)
        )
        mock_apply = mocker.patch.object(
            keyed_layer, "apply_edits", return_value=make_apply_edits_result()
        )

        await getattr(keyed_layer, method)(
            df, ["Name", "Status"], apply_coded_values=True
        )

        diffed, _ = mock_diff.call_args.args
        assert diffed["Status"].tolist() == [1]
        assert "apply_coded_values" not in mock_apply.call_args.kwargs


class TestEditsOnMapServerLayer:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "edit,match",
        [
            (lambda layer, df: layer.apply_edits(adds=df), "edit operations"),
            (lambda layer, df: layer.append(df), "edit operations"),
            (lambda layer, df: layer.upsert(df, ["Name"]), "edit operations"),
            (lambda layer, df: layer.sync(df, ["Name"]), "edit operations"),
            (
                lambda layer, df: layer.add_attachments(1, b"x", filenames="a.txt"),
                "edit operations",
            ),
            (lambda layer, df: layer.delete_attachments(1, 2), "edit operations"),
            (
                lambda layer, df: layer.update_attachments(
                    1, 2, b"x", filenames="a.txt"
                ),
                "updating attachments",
            ),
        ],
        ids=[
            "apply_edits",
            "append",
            "upsert",
            "sync",
            "add_attachments",
            "delete_attachments",
            "update_attachments",
        ],
    )
    async def test_edit_raises_without_posting_when_layer_lacks_editing(
        self, map_server_layer, mock_client, edit, match
    ):
        df = pd.DataFrame({"Name": ["Alice"]})

        with pytest.raises(LayerCapabilityError, match=f"does not support {match}"):
            await edit(map_server_layer, df)

        mock_client.post.assert_not_called()


class TestDiff:
    @pytest.mark.anyio
    async def test_splits_rows_into_adds_updates_and_deletes_when_some_keys_match(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [5, 6], "Name": ["Alice", "Cy"]}))
        df = pd.DataFrame({"Name": ["Alice", "Bob"], "Score": [1.0, 2.0]})

        adds, updates, deletes = await diff_layer._diff(
            df, ["Name"], hash_field=None, find_deletes=True
        )

        assert adds.to_dict("list") == {"Name": ["Bob"], "Score": [2.0]}
        assert updates.to_dict("list") == {
            "Name": ["Alice"],
            "Score": [1.0],
            "OBJECTID": [5],
        }
        assert deletes.to_dict("list") == {"OBJECTID": [6], "Name": ["Cy"]}

    @pytest.mark.anyio
    async def test_updates_the_feature_when_its_key_is_written_differently(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1], "EventDate": [1709646330000]}))
        df = pd.DataFrame(
            {"EventDate": [pd.Timestamp("2024-03-05 13:45:30", tz="UTC")]}
        )

        adds, updates, _ = await diff_layer._diff(
            df, ["EventDate"], hash_field=None, find_deletes=True
        )

        assert adds.empty
        assert updates["OBJECTID"].tolist() == [1]

    @pytest.mark.anyio
    async def test_adds_the_row_when_only_part_of_a_composite_key_matches(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(
            pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"], "Status": [1]})
        )
        df = pd.DataFrame({"Name": ["Alice", "Alice"], "Status": [1, 2]})

        adds, updates, _ = await diff_layer._diff(
            df, ["Name", "Status"], hash_field=None, find_deletes=True
        )

        assert adds["Status"].tolist() == [2]
        assert updates["Status"].tolist() == [1]
        assert updates["OBJECTID"].tolist() == [1]

    @pytest.mark.anyio
    async def test_raises_with_keys_and_objectids_when_a_row_matches_two_features(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(
            pd.DataFrame({"OBJECTID": [1, 2, 3], "Name": ["Alice", "Alice", "Bob"]})
        )
        df = pd.DataFrame({"Name": ["Alice", "Bob"]})

        with pytest.raises(
            InvalidParameterError,
            match=r"(?s)1 row\(s\) match more than one feature.*Name=Alice -> \[1, 2\]",
        ):
            await diff_layer._diff(df, ["Name"], hash_field=None, find_deletes=True)

    @pytest.mark.anyio
    async def test_deletes_layer_duplicates_when_no_row_matches_them(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1, 2], "Name": ["Alice", "Alice"]}))
        df = pd.DataFrame({"Name": ["Bob"]})

        adds, _, deletes = await diff_layer._diff(
            df, ["Name"], hash_field=None, find_deletes=True
        )

        assert adds["Name"].tolist() == ["Bob"]
        assert deletes["OBJECTID"].tolist() == [1, 2]

    @pytest.mark.anyio
    async def test_deletes_a_feature_with_a_null_key_when_diffing(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1], "Name": [None]}))
        df = pd.DataFrame({"Name": ["None"]})

        adds, updates, deletes = await diff_layer._diff(
            df, ["Name"], hash_field=None, find_deletes=True
        )

        assert adds["Name"].tolist() == ["None"]
        assert updates.empty
        assert deletes["OBJECTID"].tolist() == [1]

    @pytest.mark.anyio
    async def test_updates_by_objectid_when_objectid_is_the_key(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1, 2]}))
        df = pd.DataFrame({"OBJECTID": [2], "Name": ["Bob"]})

        adds, updates, deletes = await diff_layer._diff(
            df, ["OBJECTID"], hash_field=None, find_deletes=True
        )

        assert adds.empty
        assert updates.to_dict("list") == {"OBJECTID": [2], "Name": ["Bob"]}
        assert deletes["OBJECTID"].tolist() == [1]

    @pytest.mark.anyio
    async def test_raises_when_a_row_matches_nothing_on_an_objectid_key(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1]}))
        df = pd.DataFrame({"OBJECTID": [99]})

        with pytest.raises(InvalidParameterError, match=r"1 row\(s\) match no feature"):
            await diff_layer._diff(df, ["OBJECTID"], hash_field=None, find_deletes=True)

    @pytest.mark.anyio
    async def test_queries_only_the_rows_keys_when_not_finding_deletes(
        self, diff_layer, stub_diff_query
    ):
        query = stub_diff_query(pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"]}))
        df = pd.DataFrame({"Name": ["Alice", "Bob"]})

        await diff_layer._diff(df, ["Name"], hash_field=None, find_deletes=False)

        query.assert_called_once_with(
            "Name IN ('Alice', 'Bob')",
            out_fields=["OBJECTID", "Name"],
            return_geometry=False,
        )

    @pytest.mark.anyio
    async def test_returns_no_deletes_when_not_finding_deletes(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1, 2], "Name": ["Alice", "Cy"]}))
        df = pd.DataFrame({"Name": ["Alice"]})

        _, _, deletes = await diff_layer._diff(
            df, ["Name"], hash_field=None, find_deletes=False
        )

        assert deletes.empty
        assert list(deletes.columns) == ["OBJECTID", "Name"]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "key_fields, expected_columns",
        [
            (["Name", "Status"], ["OBJECTID", "Name", "Status"]),
            (["Status", "Name"], ["OBJECTID", "Status", "Name"]),
        ],
        ids=["name-then-status", "status-then-name"],
    )
    async def test_deletes_hold_objectid_then_key_fields_when_layer_orders_differently(
        self, diff_layer, stub_diff_query, key_fields, expected_columns
    ):
        stub_diff_query(
            pd.DataFrame(
                {"Status": [1, 2], "Name": ["Alice", "Bob"], "OBJECTID": [1, 2]}
            )
        )
        df = pd.DataFrame({"Name": ["Alice"], "Status": [1]})

        _, _, deletes = await diff_layer._diff(
            df, key_fields, hash_field=None, find_deletes=True
        )

        assert list(deletes.columns) == expected_columns
        assert deletes["OBJECTID"].tolist() == [2]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "key_fields, out_fields",
        [
            (["Status", "Name"], ["OBJECTID", "Status", "Name"]),
            (["OBJECTID"], ["OBJECTID"]),
        ],
        ids=["key_fields_in_given_order", "objectid_key_requested_once"],
    )
    async def test_query_requests_objectid_then_key_fields_when_diffing(
        self, diff_layer, stub_diff_query, key_fields, out_fields
    ):
        query = stub_diff_query(
            pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"], "Status": [1]})
        )
        df = pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"], "Status": [1]})

        await diff_layer._diff(df, key_fields, hash_field=None, find_deletes=True)

        query.assert_called_once_with(out_fields=out_fields, return_geometry=False)

    @pytest.mark.anyio
    async def test_raises_before_querying_when_a_key_is_null(
        self, diff_layer, stub_diff_query
    ):
        query = stub_diff_query(pd.DataFrame(columns=["OBJECTID", "Name"]))
        df = pd.DataFrame({"Name": ["Alice", None]})

        with pytest.raises(InvalidParameterError, match="'Name': 1 value"):
            await diff_layer._diff(df, ["Name"], hash_field=None, find_deletes=True)

        query.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "incoming, stored, expected_oids",
        [
            ("aa", "aa", []),
            ("bb", "aa", [1]),
            ("aa", None, [1]),
            (None, "aa", [1]),
            (None, None, [1]),
        ],
        ids=["equal", "different", "null_on_layer", "null_in_df", "null_on_both"],
    )
    async def test_updates_only_changed_rows_when_hash_field_is_given(
        self, diff_layer, stub_diff_query, incoming, stored, expected_oids
    ):
        stub_diff_query(
            pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"], "RowHash": [stored]})
        )
        df = pd.DataFrame({"Name": ["Alice"], "RowHash": [incoming]})

        _, updates, _ = await diff_layer._diff(
            df, ["Name"], hash_field="RowHash", find_deletes=True
        )

        assert updates["OBJECTID"].tolist() == expected_oids

    @pytest.mark.anyio
    async def test_compares_each_row_with_its_feature_when_the_layer_orders_differently(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(
            pd.DataFrame(
                {"OBJECTID": [9, 7], "Name": ["Bob", "Alice"], "RowHash": ["xx", "aa"]}
            )
        )
        df = pd.DataFrame({"Name": ["Alice", "Bob"], "RowHash": ["aa", "bb"]})

        _, updates, _ = await diff_layer._diff(
            df, ["Name"], hash_field="RowHash", find_deletes=True
        )

        assert updates.to_dict("list") == {
            "Name": ["Bob"],
            "RowHash": ["bb"],
            "OBJECTID": [9],
        }

    @pytest.mark.anyio
    @pytest.mark.parametrize("find_deletes", [True, False], ids=["sync", "upsert"])
    async def test_reads_the_hash_field_after_the_keys_when_hash_field_is_given(
        self, diff_layer, stub_diff_query, find_deletes
    ):
        query = stub_diff_query(
            pd.DataFrame({"OBJECTID": [1], "Name": ["Alice"], "RowHash": ["aa"]})
        )
        df = pd.DataFrame({"Name": ["Alice"], "RowHash": ["aa"]})

        await diff_layer._diff(
            df, ["Name"], hash_field="RowHash", find_deletes=find_deletes
        )

        assert query.call_args.kwargs["out_fields"] == ["OBJECTID", "Name", "RowHash"]

    @pytest.mark.anyio
    async def test_still_adds_and_deletes_when_hash_field_is_given(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(
            pd.DataFrame(
                {"OBJECTID": [1, 2], "Name": ["Alice", "Cy"], "RowHash": ["aa", "cc"]}
            )
        )
        df = pd.DataFrame({"Name": ["Alice", "Bob"], "RowHash": ["aa", "bb"]})

        adds, updates, deletes = await diff_layer._diff(
            df, ["Name"], hash_field="RowHash", find_deletes=True
        )

        assert adds.to_dict("list") == {"Name": ["Bob"], "RowHash": ["bb"]}
        assert updates.empty
        assert deletes.to_dict("list") == {"OBJECTID": [2], "Name": ["Cy"]}

    @pytest.mark.anyio
    async def test_raises_before_querying_when_hash_field_cannot_be_stored(
        self, diff_layer, stub_diff_query
    ):
        query = stub_diff_query(pd.DataFrame(columns=["OBJECTID", "Name"]))
        df = pd.DataFrame({"Name": ["Alice"], "Status": [1]})

        with pytest.raises(InvalidParameterError, match="editable String field"):
            await diff_layer._diff(
                df, ["Name"], hash_field="Status", find_deletes=False
            )

        query.assert_not_called()


class TestQueryKeys:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "columns, rows, expected_queries",
        [
            (["Status"], 1000, 1),
            (["Status"], 1001, 2),
            (["Status", "EventDate"], 333, 1),
            (["Status", "EventDate"], 334, 2),
        ],
        ids=[
            "integer_1000_rows_one_batch",
            "integer_1001_rows_two_batches",
            "integer_and_date_333_rows_one_batch",
            "integer_and_date_334_rows_two_batches",
        ],
    )
    async def test_sends_one_query_per_batch_when_keys_fill_batches(
        self, diff_layer, stub_diff_query, columns, rows, expected_queries
    ):
        query = stub_diff_query(pd.DataFrame(columns=["OBJECTID", *columns]))
        keys = pd.DataFrame({name: list(range(rows)) for name in columns}).astype(
            object
        )

        await diff_layer._query_keys(keys, ["OBJECTID", *columns])

        assert query.call_count == expected_queries

    @pytest.mark.anyio
    async def test_sends_each_batchs_key_clause_when_keys_span_batches(
        self, diff_layer, stub_diff_query, key_fields_result
    ):
        query = stub_diff_query(pd.DataFrame(columns=["OBJECTID", "Status"]))
        keys = pd.DataFrame({"Status": list(range(1001))}).astype(object)
        expected = [
            key_where_clause(keys.iloc[:1000], key_fields_result),
            key_where_clause(keys.iloc[1000:], key_fields_result),
        ]

        await diff_layer._query_keys(keys, ["OBJECTID", "Status"])

        assert sorted(c.args[0] for c in query.call_args_list) == sorted(expected)
        assert all(
            c.kwargs == {"out_fields": ["OBJECTID", "Status"], "return_geometry": False}
            for c in query.call_args_list
        )

    @pytest.mark.anyio
    async def test_returns_each_feature_once_when_two_batches_return_it(
        self, diff_layer, stub_diff_query
    ):
        stub_diff_query(pd.DataFrame({"OBJECTID": [1], "Status": [5]}))
        keys = pd.DataFrame({"Status": list(range(1001))}).astype(object)

        existing = await diff_layer._query_keys(keys, ["OBJECTID", "Status"])

        assert existing.to_dict("list") == {"OBJECTID": [1], "Status": [5]}

    @pytest.mark.anyio
    async def test_sends_no_query_when_keys_are_empty(
        self, diff_layer, stub_diff_query
    ):
        query = stub_diff_query(pd.DataFrame(columns=["OBJECTID", "Status"]))
        keys = pd.DataFrame({"Status": []}, dtype=object)

        existing = await diff_layer._query_keys(keys, ["OBJECTID", "Status"])

        query.assert_not_called()
        assert existing.empty
        assert list(existing.columns) == ["OBJECTID", "Status"]


class TestCheckUnmatchedKeys:
    @pytest.mark.parametrize(
        "field",
        [
            {"name": "Key", "type": "esriFieldTypeOID", "editable": False},
            {"name": "Key", "type": "esriFieldTypeGlobalID", "editable": True},
            {"name": "Key", "type": "esriFieldTypeString", "editable": False},
            {"name": "Key", "type": "esriFieldTypeString"},
        ],
        ids=["oid", "global_id_reported_editable", "read_only", "no_editable_entry"],
    )
    def test_raises_when_a_row_matches_nothing_and_the_key_cant_be_written(self, field):
        fields = FieldsResult(fields=[field])
        df_keys = pd.DataFrame({"Key": [99]})

        with pytest.raises(
            InvalidParameterError,
            match=r"(?s)1 row\(s\) match no feature, and key_fields \['Key'\].*Key=99",
        ):
            Layer._check_unmatched_keys(df_keys, fields)

    def test_names_only_the_unwritable_fields_when_the_key_is_composite(self):
        fields = FieldsResult(
            fields=[
                {"name": "OBJECTID", "type": "esriFieldTypeOID", "editable": False},
                {"name": "Name", "type": "esriFieldTypeString", "editable": True},
            ]
        )
        df_keys = pd.DataFrame({"OBJECTID": [99], "Name": ["Alice"]})

        with pytest.raises(InvalidParameterError, match=r"key_fields \['OBJECTID'\]"):
            Layer._check_unmatched_keys(df_keys, fields)

    @pytest.mark.parametrize(
        "field,keys",
        [
            ({"name": "Key", "type": "esriFieldTypeString", "editable": True}, [99]),
            ({"name": "Key", "type": "esriFieldTypeOID", "editable": False}, []),
        ],
        ids=["editable_key", "every_row_matched"],
    )
    def test_does_not_raise_when_unmatched_rows_can_be_added(self, field, keys):
        fields = FieldsResult(fields=[field])
        df_keys = pd.DataFrame({"Key": keys})

        Layer._check_unmatched_keys(df_keys, fields)


class TestAddAttachmentMethods:
    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_attachments(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(has_attachments=False)
        )

        with pytest.raises(LayerCapabilityError, match="does not support attachments"):
            await feature_layer.add_attachments(1, b"data", "f.jpg")

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "object_ids,files,filenames,content_types,expected_oids,expected_files,expected_fns,expected_cts",
        [
            (
                1,
                b"data",
                "img.jpg",
                "image/jpeg",
                [1],
                [b"data"],
                ["img.jpg"],
                ["image/jpeg"],
            ),
            (
                1,
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [1, 1],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
            ),
            (
                [1, 2],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [1, 2],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
            ),
        ],
        ids=["single", "fan_out", "multi"],
    )
    async def test_dispatches_to_operation(
        self,
        attachable_layer,
        mocker,
        object_ids,
        files,
        filenames,
        content_types,
        expected_oids,
        expected_files,
        expected_fns,
        expected_cts,
    ):
        expected = make_attachments_result([make_attachment_result_item(99)])
        mock_execute = mocker.patch.object(
            attachable_layer._add_attachments_op, "execute", return_value=expected
        )

        result = await attachable_layer.add_attachments(
            object_ids, files, filenames, content_types
        )

        mock_execute.assert_called_once_with(
            expected_oids, expected_files, expected_fns, expected_cts
        )
        assert result is expected


class TestDeleteAttachmentMethods:
    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_attachments(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(has_attachments=False)
        )

        with pytest.raises(LayerCapabilityError, match="does not support attachments"):
            await feature_layer.delete_attachments(1, 10)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "object_ids,attachment_ids,expected_oids,expected_att_ids",
        [
            (1, 10, [1], [10]),
            (1, [10, 11], [1, 1], [10, 11]),
            ([1, 2], [10, 11], [1, 2], [10, 11]),
        ],
        ids=["single", "fan_out", "multi"],
    )
    async def test_dispatches_to_operation(
        self,
        attachable_layer,
        mocker,
        object_ids,
        attachment_ids,
        expected_oids,
        expected_att_ids,
    ):
        expected = make_attachments_result([make_attachment_result_item(10)])
        mock_execute = mocker.patch.object(
            attachable_layer._delete_attachments_op, "execute", return_value=expected
        )

        result = await attachable_layer.delete_attachments(object_ids, attachment_ids)

        mock_execute.assert_called_once_with(expected_oids, expected_att_ids)
        assert result is expected


class TestUpdateAttachmentMethods:
    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_attachments(
        self, feature_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(has_attachments=False)
        )

        with pytest.raises(LayerCapabilityError, match="does not support attachments"):
            await feature_layer.update_attachments(1, 10, b"data", "f.jpg")

    @pytest.mark.anyio
    async def test_raises_when_layer_does_not_support_update(
        self, attachable_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(capabilities="Query,Editing")
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support updating attachments"
        ):
            await attachable_layer.update_attachments(1, 10, b"data", "f.jpg")

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "object_ids,attachment_ids,files,filenames,content_types,expected_oids,expected_files,expected_fns,expected_cts,expected_att_ids",
        [
            (
                1,
                42,
                b"data",
                "img.jpg",
                "image/jpeg",
                [1],
                [b"data"],
                ["img.jpg"],
                ["image/jpeg"],
                [42],
            ),
            (
                1,
                [42, 43],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [1, 1],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [42, 43],
            ),
            (
                [1, 2],
                [42, 43],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [1, 2],
                [b"a", b"b"],
                ["a.jpg", "b.jpg"],
                None,
                [42, 43],
            ),
        ],
        ids=["single", "fan_out", "multi"],
    )
    async def test_dispatches_to_operation(
        self,
        attachable_layer,
        mocker,
        object_ids,
        attachment_ids,
        files,
        filenames,
        content_types,
        expected_oids,
        expected_files,
        expected_fns,
        expected_cts,
        expected_att_ids,
    ):
        expected = make_attachments_result([make_attachment_result_item(99)])
        mock_execute = mocker.patch.object(
            attachable_layer._update_attachments_op, "execute", return_value=expected
        )

        result = await attachable_layer.update_attachments(
            object_ids, attachment_ids, files, filenames, content_types
        )

        mock_execute.assert_called_once_with(
            expected_oids, expected_files, expected_fns, expected_cts, expected_att_ids
        )
        assert result is expected
