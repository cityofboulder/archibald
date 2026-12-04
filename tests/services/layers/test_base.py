"""Tests for BaseLayer shared layer behavior."""

import re

import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError, LayerCapabilityError
from archibald.models import ExtentResult, FieldsResult
from archibald.operations.query import QueryFilter
from archibald.services import FeatureLayer
from tests.helpers import (
    DEFAULT_FILTER_KWARGS,
    SERVICE_PATH,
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
    def test_layer_path_set_on_init(self, mock_client, layer_id, expected_path):
        layer = FeatureLayer(
            client=mock_client, service_path=SERVICE_PATH, layer_id=layer_id
        )

        assert layer._layer_path == expected_path


class TestGetLayerMetadata:
    @pytest.mark.anyio
    async def test_returns_response_json(self, base_layer, mock_client):
        metadata = {"objectIdField": "OBJECTID", "fields": []}
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer._get_layer_metadata()

        assert result == metadata

    @pytest.mark.anyio
    async def test_caches_result_on_first_call(self, base_layer, mock_client):
        mock_client.get.return_value = make_response({"objectIdField": "OBJECTID"})

        await base_layer._get_layer_metadata()
        await base_layer._get_layer_metadata()

        mock_client.get.assert_called_once()

    @pytest.mark.anyio
    async def test_calls_client_with_layer_path(self, base_layer, mock_client):
        mock_client.get.return_value = make_response({})

        await base_layer._get_layer_metadata()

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
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer.objectid_field()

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
        self, base_layer, mock_client, metadata
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.raises(LayerCapabilityError, match="has no OBJECTID field"):
            await base_layer.objectid_field()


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
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer.globalid_field()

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
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer.geometry_type()

        assert result == expected


class TestSupportsQuery:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"capabilities": "Query,Create"}, True),
            ({"capabilities": "QUERY"}, True),
            ({"capabilities": "Create,Update"}, False),
            ({}, False),
        ],
        ids=[
            "query_present",
            "query_uppercase",
            "query_absent",
            "capabilities_key_missing",
        ],
    )
    @pytest.mark.anyio
    async def test_supports_query(self, base_layer, mock_client, metadata, expected):
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer.supports_query()

        assert result is expected


class TestSupportsAttachments:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"hasAttachments": True}, True),
            ({"hasAttachments": False}, False),
            ({}, False),
        ],
        ids=[
            "has_attachments_true",
            "has_attachments_false",
            "has_attachments_missing",
        ],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_attachments() is expected


class TestSupportsQueryAttachments:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"advancedQueryCapabilities": {"supportsQueryAttachments": True}}, True),
            ({"advancedQueryCapabilities": {"supportsQueryAttachments": False}}, False),
            ({"advancedQueryCapabilities": {}}, False),
            ({}, False),
        ],
        ids=["supported", "explicitly_false", "key_absent", "no_advanced_caps"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_query_attachments() is expected


class TestSupportsQueryAttachmentsCountOnly:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            (
                {
                    "advancedQueryCapabilities": {
                        "supportsQueryAttachmentsCountOnly": True
                    }
                },
                True,
            ),
            ({"advancedQueryCapabilities": {}}, False),
            ({}, False),
        ],
        ids=["supported", "key_absent", "no_advanced_caps"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_query_attachments_count_only() is expected


class TestSupportsQueryAttachmentsOrderByFields:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            (
                {
                    "advancedQueryCapabilities": {
                        "supportsQueryAttachmentsOrderByFields": True
                    }
                },
                True,
            ),
            ({"advancedQueryCapabilities": {}}, False),
            ({}, False),
        ],
        ids=["supported", "key_absent", "no_advanced_capabilities"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_query_attachments_order_by_fields() is expected


class TestSupportsQueryWithDistance:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            ({"advancedQueryCapabilities": {"supportsQueryWithDistance": True}}, True),
            (
                {"advancedQueryCapabilities": {"supportsQueryWithDistance": False}},
                False,
            ),
            ({"advancedQueryCapabilities": {}}, False),
            ({}, False),
        ],
        ids=["supported", "explicitly_false", "key_absent", "no_advanced_caps"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_query_with_distance() is expected


class TestSupportsAggregateCapabilities:
    @pytest.mark.parametrize(
        "method,key",
        [
            ("supports_distinct", "supportsDistinct"),
            ("supports_having_clause", "supportsHavingClause"),
            (
                "supports_pagination_on_aggregated_queries",
                "supportsPaginationOnAggregatedQueries",
            ),
            ("supports_percentile_statistics", "supportsPercentileStatistics"),
            ("supports_statistics", "supportsStatistics"),
        ],
        ids=[
            "distinct",
            "having_clause",
            "pagination_on_aggregated_queries",
            "percentile_statistics",
            "statistics",
        ],
    )
    @pytest.mark.parametrize(
        "advanced,expected",
        [(True, True), (False, False), (None, False)],
        ids=["supported", "explicitly_false", "key_absent"],
    )
    @pytest.mark.anyio
    async def test_returns_advertised_flag(
        self, base_layer, mock_client, method, key, advanced, expected
    ):
        flags = {} if advanced is None else {key: advanced}
        mock_client.get.return_value = make_response(
            {"advancedQueryCapabilities": flags}
        )

        assert await getattr(base_layer, method)() is expected


class TestSupportsReturningQueryExtent:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            (
                {"advancedQueryCapabilities": {"supportsReturningQueryExtent": True}},
                True,
            ),
            (
                {"advancedQueryCapabilities": {"supportsReturningQueryExtent": False}},
                False,
            ),
            ({"advancedQueryCapabilities": {}}, False),
            ({}, False),
        ],
        ids=["supported", "explicitly_false", "key_absent", "no_advanced_caps"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        assert await base_layer.supports_returning_query_extent() is expected


class TestSupportedSpatialRelationships:
    @pytest.mark.parametrize(
        "metadata,expected",
        [
            (
                {
                    "supportedSpatialRelationships": [
                        "esriSpatialRelIntersects",
                        "esriSpatialRelWithin",
                    ]
                },
                {"esriSpatialRelIntersects", "esriSpatialRelWithin"},
            ),
            ({"supportedSpatialRelationships": []}, set()),
            ({}, None),
        ],
        ids=[
            "returns_advertised_set",
            "empty_when_advertised_empty",
            "none_when_absent",
        ],
    )
    @pytest.mark.anyio
    async def test_returns_expected_value(
        self, base_layer, mock_client, metadata, expected
    ):
        mock_client.get.return_value = make_response(metadata)

        result = await base_layer.supported_spatial_relationships()

        assert result == expected


class TestAttachmentFields:
    @pytest.mark.anyio
    async def test_returns_fields_result_from_attachment_fields_key(
        self, base_layer, mock_client, attachment_fields
    ):
        mock_client.get.return_value = make_response(
            {"attachmentFields": attachment_fields}
        )

        result = await base_layer.attachment_fields()

        assert isinstance(result, FieldsResult)
        assert result.names == [f["name"] for f in attachment_fields]

    @pytest.mark.anyio
    async def test_returns_empty_fields_result_when_key_absent(
        self, base_layer, mock_client
    ):
        mock_client.get.return_value = make_response({})

        result = await base_layer.attachment_fields()

        assert isinstance(result, FieldsResult)
        assert result.names == []


class TestAttachmentProperties:
    @pytest.mark.anyio
    async def test_returns_attachment_properties_from_metadata(
        self, base_layer, mock_client, attachment_properties
    ):
        mock_client.get.return_value = make_response(
            {"attachmentProperties": attachment_properties}
        )

        result = await base_layer.attachment_properties()

        assert result == attachment_properties

    @pytest.mark.anyio
    async def test_returns_empty_list_when_key_absent(self, base_layer, mock_client):
        mock_client.get.return_value = make_response({})

        result = await base_layer.attachment_properties()

        assert result == []


class TestFields:
    @pytest.mark.anyio
    async def test_returns_fields_result_with_names(self, base_layer, mock_client):
        mock_client.get.return_value = make_response(
            {
                "fields": [
                    {"name": "OBJECTID", "type": "esriFieldTypeOID", "editable": False},
                    {"name": "Name", "type": "esriFieldTypeString", "editable": True},
                ]
            }
        )

        result = await base_layer.fields()

        assert isinstance(result, FieldsResult)
        assert result.names == ["OBJECTID", "Name"]

    @pytest.mark.anyio
    async def test_returns_empty_fields_result_when_key_absent(
        self, base_layer, mock_client
    ):
        mock_client.get.return_value = make_response({})

        result = await base_layer.fields()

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
        self, base_layer, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_percentile_statistics=False)
        )
        mock_execute = mocker.patch.object(base_layer._statistics_op, "execute")

        with pytest.raises(
            LayerCapabilityError, match="does not support percentile statistics"
        ):
            await base_layer.statistics({"p": ("Score", "percentile_continuous", 0.5)})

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
        self, base_layer, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_distinct=False)
        )

        with pytest.raises(LayerCapabilityError, match="does not support distinct"):
            await base_layer._check_distinct_capabilities()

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
        self, base_layer, mock_client, metadata_kwargs, stats, having, match
    ):
        specs = make_specs(stats)
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        with pytest.raises(LayerCapabilityError, match=match):
            await base_layer._check_statistics_capabilities(specs, having)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "metadata_kwargs",
        [{"supports_having_clause": False}, {"supports_percentile_statistics": False}],
        ids=["having_unsupported", "percentile_unsupported"],
    )
    async def test_passes_when_unsupported_feature_is_not_requested(
        self, base_layer, mock_client, metadata_kwargs
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        await base_layer._check_statistics_capabilities(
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
    def test_returns_specs_in_stats_order_when_valid(self, base_layer):
        stats = {
            "p": ("Score", "percentile_discrete", 0.9, "desc"),
            "n": ("OBJECTID", "count"),
        }

        result = base_layer._resolve_stat_specs(stats)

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
    def test_raises_when_stats_are_invalid(self, base_layer, stats, match):
        with pytest.raises(InvalidParameterError, match=match):
            base_layer._resolve_stat_specs(stats)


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
        self, base_layer, mock_client, metadata_kwargs, match
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(**metadata_kwargs)
        )

        with pytest.raises(LayerCapabilityError, match=match):
            await base_layer._check_extent_capabilities()

    @pytest.mark.anyio
    async def test_passes_when_layer_can_return_extent(self, queryable_layer):
        await queryable_layer._check_extent_capabilities()


class TestCheckFilterCapabilities:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "capability",
        ["supported_spatial_relationships", "supports_query_with_distance"],
        ids=["spatial_rel", "distance"],
    )
    async def test_skips_capability_check_when_filter_omits_its_param(
        self, base_layer, mocker, capability
    ):
        mock_capability = mocker.patch.object(base_layer, capability)

        await base_layer._check_filter_capabilities(
            QueryFilter(geometry=Point(1, 2), in_sr=2876)
        )

        mock_capability.assert_not_called()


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
    async def test_raises_when_query_not_supported(self, base_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(capabilities="Create,Update")
        )

        with pytest.raises(LayerCapabilityError, match="does not support query"):
            await base_layer._resolve_query_filter("1=1", **DEFAULT_FILTER_KWARGS)

    @pytest.mark.anyio
    async def test_raises_when_spatial_rel_not_supported(self, base_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(
                supported_spatial_relationships=["esriSpatialRelIntersects"]
            )
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support spatial_rel='within'"
        ):
            await base_layer._resolve_query_filter(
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
        self, base_layer, mock_client, supported
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supported_spatial_relationships=supported)
        )

        result = await base_layer._resolve_query_filter(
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
    async def test_raises_when_distance_not_supported(self, base_layer, mock_client):
        mock_client.get.return_value = make_response(
            make_layer_metadata(supports_query_with_distance=False)
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying with a distance"
        ):
            await base_layer._resolve_query_filter(
                "1=1",
                **{
                    **DEFAULT_FILTER_KWARGS,
                    "geometry": Point(1, 2),
                    "in_sr": 2876,
                    "distance": 50,
                    "units": "meters",
                },
            )


class TestQueryAttachments:
    @pytest.mark.anyio
    async def test_raises_when_query_attachments_not_supported(
        self, base_layer, mocker
    ):
        mocker.patch.object(
            base_layer, "supports_query_attachments", return_value=False
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying attachments"
        ):
            await base_layer.query_attachments(object_ids=[1])

    @pytest.mark.anyio
    async def test_raises_when_count_only_unsupported(self, base_layer, mocker):
        mocker.patch.object(base_layer, "supports_query_attachments", return_value=True)
        mocker.patch.object(
            base_layer, "supports_query_attachments_count_only", return_value=False
        )

        with pytest.raises(
            LayerCapabilityError, match="does not support querying attachment counts"
        ):
            await base_layer.query_attachments(object_ids=[1], return_count_only=True)

    @pytest.mark.anyio
    async def test_propagates_invalid_parameter_error_from_op(
        self, base_layer, mock_client, mocker
    ):
        mocker.patch.object(base_layer, "supports_query_attachments", return_value=True)
        mocker.patch.object(base_layer, "attachment_properties", return_value=[])

        with pytest.raises(InvalidParameterError, match="at least one"):
            await base_layer.query_attachments()

        mock_client.get.assert_not_called()

    @pytest.mark.anyio
    async def test_delegates_all_args_to_op(
        self, base_layer, mocker, attachments_query_result
    ):
        mocker.patch.object(base_layer, "supports_query_attachments", return_value=True)
        mock_execute = mocker.patch.object(
            base_layer._query_attachments_op,
            "execute",
            return_value=attachments_query_result,
        )

        result = await base_layer.query_attachments(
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
        self, base_layer, mocker, attachments_query_result
    ):
        mocker.patch.object(base_layer, "supports_query_attachments", return_value=True)
        mock_execute = mocker.patch.object(
            base_layer._query_attachments_op,
            "execute",
            return_value=attachments_query_result,
        )

        await base_layer.query_attachments(object_ids=[1], cacheHint="true")

        assert mock_execute.call_args.kwargs["cacheHint"] == "true"
