"""Tests for Layer."""

import re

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
    ExtentResult,
    FieldsResult,
    QueryCapabilities,
)
from archibald.operations.query import QueryFilter
from archibald.services.layer import Layer
from archibald.services.service import Service
from tests.helpers import (
    AGOL_ITEM_PAGE_URL,
    BASE_URL,
    DEFAULT_BATCHING_KWARGS,
    DEFAULT_FILTER_KWARGS,
    DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    DEPRECATED_ATTACHMENT_ACCESSORS,
    DEPRECATED_EDIT_ACCESSOR_IDS,
    DEPRECATED_EDIT_ACCESSORS,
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
    make_flag_metadata,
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


class TestSupportsQuery:
    @pytest.mark.parametrize(
        "capabilities,expected",
        [("Query,Create", True), ("Create,Update", False)],
        ids=["query_listed", "query_unlisted"],
    )
    @pytest.mark.anyio
    async def test_returns_query_capability_when_called(
        self, feature_layer, mock_client, capabilities, expected
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(capabilities=capabilities)
        )

        with pytest.warns(DeprecationWarning):
            result = await feature_layer.supports_query()

        assert result is expected

    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(self, queryable_layer):
        with pytest.warns(
            DeprecationWarning, match=re.escape("use query_capabilities().query")
        ) as record:
            await queryable_layer.supports_query()

        assert record[0].filename == __file__


class TestAttachmentCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_parsed_from_layer_metadata(
        self, queryable_layer
    ):
        result = await queryable_layer.attachment_capabilities()

        assert result == AttachmentCapabilities.from_metadata(make_layer_metadata())


class TestDeprecatedAttachmentAccessors:
    @pytest.mark.parametrize(
        "accessor,path,field",
        DEPRECATED_ATTACHMENT_ACCESSORS,
        ids=DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_returns_capability_field_when_called(
        self, feature_layer, mock_client, accessor, path, field
    ):
        mock_client.get.return_value = make_response(make_flag_metadata(path, False))

        with pytest.warns(DeprecationWarning):
            result = await getattr(feature_layer, accessor)()

        assert result is False

    @pytest.mark.parametrize(
        "accessor,path,field",
        DEPRECATED_ATTACHMENT_ACCESSORS,
        ids=DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(
        self, queryable_layer, accessor, path, field
    ):
        with pytest.warns(
            DeprecationWarning,
            match=re.escape(f"use attachment_capabilities().{field}."),
        ) as record:
            await getattr(queryable_layer, accessor)()

        assert record[0].filename == __file__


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
            extra={},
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
            extra={},
        )

    @pytest.mark.anyio
    async def test_forwards_extra_kwargs_to_query_op(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        await queryable_layer.query(resultType="tile")

        mock_execute.assert_called_once_with(
            QueryFilter(),
            out_fields=None,
            return_geometry=True,
            out_sr=None,
            order_by=None,
            result_offset=None,
            result_record_count=None,
            extra={"resultType": "tile"},
        )

    @pytest.mark.anyio
    async def test_warns_and_forwards_when_extra_kwarg_has_a_replacement(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        with pytest.warns(
            DeprecationWarning, match=re.escape("orderByFields (use order_by)")
        ) as record:
            await queryable_layer.query(orderByFields="Name DESC")

        assert record[0].filename == __file__
        assert mock_execute.call_args.kwargs["extra"] == {"orderByFields": "Name DESC"}

    @pytest.mark.anyio
    async def test_warns_and_maps_units_when_units_is_an_esri_name(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )
        geometry = Point(1, 2)

        with pytest.warns(DeprecationWarning, match="pass units='meters'") as record:
            await queryable_layer.query(
                geometry=geometry, in_sr=2876, distance=50, units="esriSRUnit_Meter"
            )

        assert record[0].filename == __file__
        assert mock_execute.call_args.args[0] == QueryFilter(
            geometry=geometry, in_sr=2876, distance=50, units="meters"
        )

    @pytest.mark.anyio
    async def test_warns_and_delegates_when_legacy_args_given_positionally(
        self, queryable_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_op, "execute", return_value=geojson_query_result
        )

        with pytest.warns(DeprecationWarning, match="out_fields, return_geometry"):
            await queryable_layer.query("1=1", ["OBJECTID"], False)

        mock_execute.assert_called_once_with(
            QueryFilter(),
            out_fields=["OBJECTID"],
            return_geometry=False,
            out_sr=None,
            order_by=None,
            result_offset=None,
            result_record_count=None,
            extra={},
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

    @pytest.mark.anyio
    async def test_forwards_extra_kwargs_to_op(
        self, queryable_layer, mocker, attachments_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_layer._query_attachments_op,
            "execute",
            return_value=attachments_query_result,
        )

        await queryable_layer.query_attachments(object_ids=[1], cacheHint="true")

        assert mock_execute.call_args.kwargs["cacheHint"] == "true"


class TestValidateKeyFields:
    @pytest.mark.parametrize(
        "key_fields,df,match",
        [
            ([], pd.DataFrame({"Name": ["Alice"]}), "must not be empty"),
            (["Nope"], pd.DataFrame({"Name": ["Alice"]}), "'Nope'"),
            (
                ["Name"],
                pd.DataFrame({"Name": ["Alice", "Alice"]}),
                "do not uniquely identify",
            ),
            (
                ["Name", "Status"],
                pd.DataFrame(
                    {
                        "Name": ["Alice", "Alice"],
                        "Status": ["Active", "Active"],
                    }
                ),
                "do not uniquely identify",
            ),
        ],
        ids=[
            "empty_key_fields",
            "unknown_column",
            "duplicate_key",
            "duplicate_composite_key",
        ],
    )
    def test_raises_on_invalid_key_fields(self, key_fields, df, match):
        with pytest.raises(InvalidParameterError, match=match):
            Layer._validate_key_fields(df, key_fields)

    def test_passes_for_valid_unique_keys(self):
        df = pd.DataFrame({"Name": ["Alice", "Bob"]})
        Layer._validate_key_fields(df, ["Name"])

    def test_passes_for_empty_df_with_matching_columns(self):
        df = pd.DataFrame(columns=["Name"])

        Layer._validate_key_fields(df, ["Name"])


class TestEditCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_parsed_from_layer_metadata(
        self, feature_layer, mock_client
    ):
        metadata = make_layer_metadata(capabilities="Query,Update,Editing")
        mock_client.get.return_value = make_response(metadata)

        result = await feature_layer.edit_capabilities()

        assert result == EditCapabilities.from_metadata(metadata)


class TestDeprecatedEditAccessors:
    @pytest.mark.parametrize(
        "accessor,metadata,field",
        DEPRECATED_EDIT_ACCESSORS,
        ids=DEPRECATED_EDIT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_returns_capability_field_when_called(
        self, feature_layer, mock_client, accessor, metadata, field
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.warns(DeprecationWarning):
            result = await getattr(feature_layer, accessor)()

        assert result is True

    @pytest.mark.parametrize(
        "accessor,metadata,field",
        DEPRECATED_EDIT_ACCESSORS,
        ids=DEPRECATED_EDIT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(
        self, feature_layer, mock_client, accessor, metadata, field
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.warns(
            DeprecationWarning, match=re.escape(f"use edit_capabilities().{field}.")
        ) as record:
            await getattr(feature_layer, accessor)()

        assert record[0].filename == __file__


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
            apply_coded_values=False,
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
            apply_coded_values=False,
            **DEFAULT_BATCHING_KWARGS,
        )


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
            apply_coded_values=False,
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
            apply_coded_values=False,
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
    async def test_new_rows_are_adds(self, feature_layer, mocker):
        input_df = pd.DataFrame({"Name": ["Alice", "Bob"]})
        existing_df = pd.DataFrame(columns=["OBJECTID", "Name"])
        mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
        mock_result = mocker.MagicMock()
        mock_result.to_frame.return_value = existing_df
        mocker.patch.object(feature_layer, "query", return_value=mock_result)

        adds, updates, deletes = await feature_layer._diff(input_df, ["Name"])

        assert sorted(adds["Name"].tolist()) == ["Alice", "Bob"]
        assert updates.empty
        assert deletes.empty

    @pytest.mark.anyio
    async def test_matched_rows_become_updates_with_objectid(
        self, feature_layer, mocker
    ):
        input_df = pd.DataFrame({"Name": ["Alice"]})
        existing_df = pd.DataFrame({"OBJECTID": [5], "Name": ["Alice"]})
        mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
        mock_result = mocker.MagicMock()
        mock_result.to_frame.return_value = existing_df
        mocker.patch.object(feature_layer, "query", return_value=mock_result)

        adds, updates, deletes = await feature_layer._diff(input_df, ["Name"])

        assert adds.empty
        assert updates["Name"].tolist() == ["Alice"]
        assert updates["OBJECTID"].tolist() == [5]
        assert deletes.empty

    @pytest.mark.anyio
    async def test_unmatched_existing_rows_are_deletes(self, feature_layer, mocker):
        input_df = pd.DataFrame({"Name": ["Alice"]})
        existing_df = pd.DataFrame({"OBJECTID": [1, 2], "Name": ["Alice", "Bob"]})
        mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
        mock_result = mocker.MagicMock()
        mock_result.to_frame.return_value = existing_df
        mocker.patch.object(feature_layer, "query", return_value=mock_result)

        adds, updates, deletes = await feature_layer._diff(input_df, ["Name"])

        assert adds.empty
        assert updates["Name"].tolist() == ["Alice"]
        assert updates["OBJECTID"].tolist() == [1]
        assert deletes["OBJECTID"].tolist() == [2]

    @pytest.mark.anyio
    async def test_composite_key_uses_all_fields(self, feature_layer, mocker):
        input_df = pd.DataFrame(
            {
                "Name": ["Alice", "Alice"],
                "Status": ["Active", "Inactive"],
            }
        )
        existing_df = pd.DataFrame(
            {
                "OBJECTID": [1],
                "Name": ["Alice"],
                "Status": ["Active"],
            }
        )
        mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
        mock_result = mocker.MagicMock()
        mock_result.to_frame.return_value = existing_df
        mocker.patch.object(feature_layer, "query", return_value=mock_result)

        adds, updates, deletes = await feature_layer._diff(input_df, ["Name", "Status"])

        assert adds["Status"].tolist() == ["Inactive"]
        assert updates["Status"].tolist() == ["Active"]
        assert updates["OBJECTID"].tolist() == [1]
        assert deletes.empty

    @pytest.mark.anyio
    async def test_empty_input_df_produces_all_deletes(self, feature_layer, mocker):
        input_df = pd.DataFrame(columns=["Name"])
        existing_df = pd.DataFrame({"OBJECTID": [1, 2], "Name": ["Alice", "Bob"]})
        mocker.patch.object(feature_layer, "objectid_field", return_value="OBJECTID")
        mock_result = mocker.MagicMock()
        mock_result.to_frame.return_value = existing_df
        mocker.patch.object(feature_layer, "query", return_value=mock_result)

        adds, updates, deletes = await feature_layer._diff(input_df, ["Name"])

        assert adds.empty
        assert updates.empty
        assert deletes["OBJECTID"].tolist() == [1, 2]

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
        self, feature_layer, diff_query, key_fields, expected_columns
    ):
        input_df = pd.DataFrame({"Name": ["Alice"], "Status": ["A"]})

        _, _, deletes = await feature_layer._diff(input_df, key_fields)

        assert list(deletes.columns) == expected_columns
        assert deletes["OBJECTID"].tolist() == [2, 3]

    @pytest.mark.anyio
    async def test_query_requests_objectid_then_key_fields_when_diffing(
        self, feature_layer, diff_query
    ):
        input_df = pd.DataFrame({"Name": ["Alice"], "Status": ["A"]})

        await feature_layer._diff(input_df, ["Status", "Name"])

        diff_query.assert_called_once_with(
            out_fields=["OBJECTID", "Status", "Name"], return_geometry=False
        )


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
