"""Tests for _LegacyLayer, the 1.x layer surface, and BaseLayer, its 1.x name."""

import re

import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.operations.query import QueryFilter
import archibald
import archibald.services
import archibald.services.layers.base
from archibald.services import FeatureLayer
from archibald.services.layers.base import _LegacyLayer
from tests.helpers import (
    BASE_URL,
    LEGACY_CLASS_WARNINGS,
    make_item_info,
    DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    DEPRECATED_ATTACHMENT_ACCESSORS,
    DEPRECATED_EDIT_ACCESSOR_IDS,
    DEPRECATED_EDIT_ACCESSORS,
    make_flag_metadata,
    make_layer_metadata,
    make_response,
)

pytestmark = pytest.mark.filterwarnings(LEGACY_CLASS_WARNINGS)


class TestDeprecation:
    def test_from_url_warns_with_class_message(self, mock_client):
        with pytest.warns(
            DeprecationWarning, match=re.escape(FeatureLayer._deprecation_message)
        ):
            FeatureLayer.from_url(mock_client, f"{BASE_URL}/0")

    @pytest.mark.anyio
    async def test_from_item_warns_with_class_message(self, scoped_client):
        item = make_item_info(url=f"{BASE_URL}/0")

        with pytest.warns(
            DeprecationWarning, match=re.escape(FeatureLayer._deprecation_message)
        ):
            await FeatureLayer.from_item(scoped_client, item)

    def test_warns_with_class_message_when_subclassed(self):
        with pytest.warns(
            DeprecationWarning, match=re.escape(FeatureLayer._deprecation_message)
        ):

            class Subclass(FeatureLayer):
                pass

    @pytest.mark.parametrize(
        "module",
        [archibald, archibald.services, archibald.services.layers.base],
        ids=["archibald", "services", "layers_base"],
    )
    def test_returns_legacy_layer_with_one_warning_when_base_layer_is_read(
        self, module
    ):
        with pytest.warns(DeprecationWarning) as record:
            value = module.BaseLayer

        assert (value, [str(w.message) for w in record]) == (
            _LegacyLayer,
            [_LegacyLayer._deprecation_message],
        )

    @pytest.mark.parametrize(
        "module",
        [archibald, archibald.services, archibald.services.layers.base],
        ids=["archibald", "services", "layers_base"],
    )
    def test_raises_attribute_error_when_name_is_unknown(self, module):
        with pytest.raises(AttributeError, match="has no attribute 'NoSuchName'"):
            module.NoSuchName


class TestQuery:
    @pytest.mark.anyio
    async def test_forwards_extra_kwargs_to_query_op(
        self, queryable_legacy_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_legacy_layer._query_op,
            "execute",
            return_value=geojson_query_result,
        )

        await queryable_legacy_layer.query(resultType="tile")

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
        self, queryable_legacy_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_legacy_layer._query_op,
            "execute",
            return_value=geojson_query_result,
        )

        with pytest.warns(
            DeprecationWarning, match=re.escape("orderByFields (use order_by)")
        ) as record:
            await queryable_legacy_layer.query(orderByFields="Name DESC")

        assert record[0].filename == __file__
        assert mock_execute.call_args.kwargs["extra"] == {"orderByFields": "Name DESC"}

    @pytest.mark.anyio
    async def test_warns_and_maps_units_when_units_is_an_esri_name(
        self, queryable_legacy_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_legacy_layer._query_op,
            "execute",
            return_value=geojson_query_result,
        )
        geometry = Point(1, 2)

        with pytest.warns(DeprecationWarning, match="pass units='meters'") as record:
            await queryable_legacy_layer.query(
                geometry=geometry, in_sr=2876, distance=50, units="esriSRUnit_Meter"
            )

        assert record[0].filename == __file__
        assert mock_execute.call_args.args[0] == QueryFilter(
            geometry=geometry, in_sr=2876, distance=50, units="meters"
        )

    @pytest.mark.anyio
    async def test_warns_and_delegates_when_legacy_args_given_positionally(
        self, queryable_legacy_layer, mocker, geojson_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_legacy_layer._query_op,
            "execute",
            return_value=geojson_query_result,
        )

        with pytest.warns(DeprecationWarning, match="out_fields, return_geometry"):
            await queryable_legacy_layer.query("1=1", ["OBJECTID"], False)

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
    async def test_raises_before_executing_when_kwarg_selects_a_response_mode(
        self, queryable_legacy_layer, mocker
    ):
        execute = mocker.patch.object(
            queryable_legacy_layer._query_op, "execute", autospec=True
        )

        with pytest.raises(InvalidParameterError, match=re.escape("use layer.count()")):
            await queryable_legacy_layer.query(returnCountOnly="true")

        execute.assert_not_called()


class TestQueryAttachments:
    @pytest.mark.anyio
    async def test_forwards_extra_kwargs_to_op(
        self, queryable_legacy_layer, mocker, attachments_query_result
    ):
        mock_execute = mocker.patch.object(
            queryable_legacy_layer._query_attachments_op,
            "execute",
            return_value=attachments_query_result,
        )

        await queryable_legacy_layer.query_attachments(object_ids=[1], cacheHint="true")

        assert mock_execute.call_args.kwargs["cacheHint"] == "true"


class TestSupportsQuery:
    @pytest.mark.parametrize(
        "capabilities,expected",
        [("Query,Create", True), ("Create,Update", False)],
        ids=["query_listed", "query_unlisted"],
    )
    @pytest.mark.anyio
    async def test_returns_query_capability_when_called(
        self, legacy_layer, mock_client, capabilities, expected
    ):
        mock_client.get.return_value = make_response(
            make_layer_metadata(capabilities=capabilities)
        )

        with pytest.warns(DeprecationWarning):
            result = await legacy_layer.supports_query()

        assert result is expected

    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(
        self, queryable_legacy_layer
    ):
        with pytest.warns(
            DeprecationWarning, match=re.escape("use query_capabilities().query")
        ) as record:
            await queryable_legacy_layer.supports_query()

        assert record[0].filename == __file__


class TestDeprecatedAttachmentAccessors:
    @pytest.mark.parametrize(
        "accessor,path,_field",
        DEPRECATED_ATTACHMENT_ACCESSORS,
        ids=DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_returns_capability_field_when_called(
        self, legacy_layer, mock_client, accessor, path, _field
    ):
        mock_client.get.return_value = make_response(make_flag_metadata(path, False))

        with pytest.warns(DeprecationWarning):
            result = await getattr(legacy_layer, accessor)()

        assert result is False

    @pytest.mark.parametrize(
        "accessor,_path,field",
        DEPRECATED_ATTACHMENT_ACCESSORS,
        ids=DEPRECATED_ATTACHMENT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(
        self, queryable_legacy_layer, accessor, _path, field
    ):
        with pytest.warns(
            DeprecationWarning,
            match=re.escape(f"use attachment_capabilities().{field}."),
        ) as record:
            await getattr(queryable_legacy_layer, accessor)()

        assert record[0].filename == __file__


class TestDeprecatedEditAccessors:
    @pytest.mark.parametrize(
        "accessor,metadata,_field",
        DEPRECATED_EDIT_ACCESSORS,
        ids=DEPRECATED_EDIT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_returns_capability_field_when_called(
        self, legacy_layer, mock_client, accessor, metadata, _field
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.warns(DeprecationWarning):
            result = await getattr(legacy_layer, accessor)()

        assert result is True

    @pytest.mark.parametrize(
        "accessor,metadata,field",
        DEPRECATED_EDIT_ACCESSORS,
        ids=DEPRECATED_EDIT_ACCESSOR_IDS,
    )
    @pytest.mark.anyio
    async def test_warns_with_replacement_at_caller_when_called(
        self, legacy_layer, mock_client, accessor, metadata, field
    ):
        mock_client.get.return_value = make_response(metadata)

        with pytest.warns(
            DeprecationWarning, match=re.escape(f"use edit_capabilities().{field}.")
        ) as record:
            await getattr(legacy_layer, accessor)()

        assert record[0].filename == __file__


class TestValidateRawKwargs:
    @pytest.mark.parametrize(
        "key,value,method",
        [
            ("returnCountOnly", "true", "count"),
            ("returnIdsOnly", "true", "ids"),
            ("returnUniqueIdsOnly", "true", "ids"),
            ("returnExtentOnly", "true", "extent"),
            ("outStatistics", "[]", "statistics"),
            ("groupByFieldsForStatistics", "Status", "statistics"),
            ("having", "COUNT(OBJECTID) > 1", "statistics"),
            ("havingClause", "COUNT(OBJECTID) > 1", "statistics"),
            ("returnDistinctValues", "true", "distinct"),
            ("returnCountOnly", False, "count"),
        ],
        ids=[
            "returnCountOnly",
            "returnIdsOnly",
            "returnUniqueIdsOnly",
            "returnExtentOnly",
            "outStatistics",
            "groupByFieldsForStatistics",
            "having",
            "havingClause",
            "returnDistinctValues",
            "falsy_value",
        ],
    )
    def test_raises_with_method_hint_when_kwargs_selects_a_response_mode(
        self, query_filter, key, value, method
    ):
        match = re.escape(
            f"{key} selects a different response mode; "
            f"use layer.{method}() instead of query()."
        )

        with pytest.raises(InvalidParameterError, match=match):
            _LegacyLayer._validate_raw_kwargs(query_filter, {key: value})

    def test_raises_when_kwargs_has_result_pagination_token(self, query_filter):
        with pytest.raises(
            InvalidParameterError, match="resultPaginationToken isn't supported"
        ):
            _LegacyLayer._validate_raw_kwargs(
                query_filter, {"resultPaginationToken": "abc"}
            )

    @pytest.mark.parametrize(
        "query_filter,extra",
        [
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {"inSR": "2876", "geometryType": "esriGeometryPoint"},
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {"spatialRel": "esriSpatialRelWithin"},
            ),
            (
                QueryFilter(
                    geometry={"x": 1, "y": 2},
                    spatial_rel="relation",
                    relation_param="T********",
                ),
                {},
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {
                    "spatialRel": "esriSpatialRelRelation",
                    "relationParam": "T********",
                },
            ),
            (QueryFilter(), {}),
        ],
        ids=[
            "esri_kwargs_matching_geometry",
            "spatial_rel_kwarg_alone",
            "relation_with_relation_param",
            "relation_param_with_raw_spatial_rel_kwarg",
            "no_kwargs",
        ],
    )
    def test_passes_when_kwargs_is_consistent_with_filter(self, query_filter, extra):
        result = _LegacyLayer._validate_raw_kwargs(query_filter, extra)

        assert result is None

    @pytest.mark.parametrize(
        "query_filter,extra,match",
        [
            (
                QueryFilter(geometry={"x": 1, "y": 2}, in_sr=2876),
                {"inSR": "2876"},
                "either in_sr or the inSR kwarg",
            ),
            (
                QueryFilter(geometry=Point(1, 2), in_sr=2876, spatial_rel="within"),
                {"spatialRel": "esriSpatialRelWithin"},
                "either spatial_rel or the spatialRel kwarg",
            ),
            (
                QueryFilter(
                    geometry=Point(1, 2), in_sr=2876, distance=50, units="meters"
                ),
                {"distance": 50},
                "either distance or the distance kwarg",
            ),
            (
                QueryFilter(
                    geometry=Point(1, 2), in_sr=2876, distance=50, units="meters"
                ),
                {"units": "esriSRUnit_Meter"},
                "either units or the units kwarg",
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {"geometryType": "esriGeometryPolygon"},
                "disagrees",
            ),
            (
                QueryFilter(
                    geometry={"x": 1, "y": 2},
                    spatial_rel="relation",
                    relation_param="T********",
                ),
                {"relationParam": "T********"},
                "either relation_param or the relationParam kwarg",
            ),
        ],
        ids=[
            "in_sr_and_in_sr_kwarg",
            "spatial_rel_and_spatial_rel_kwarg",
            "distance_and_distance_kwarg",
            "units_and_units_kwarg",
            "geometry_type_kwarg_mismatch",
            "relation_param_and_relation_param_kwarg",
        ],
    )
    def test_raises_when_kwargs_conflicts_with_filter(self, query_filter, extra, match):
        with pytest.raises(InvalidParameterError, match=match):
            _LegacyLayer._validate_raw_kwargs(query_filter, extra)

    @pytest.mark.parametrize(
        "named,extra,match",
        [
            (
                {"order_by": "Name DESC"},
                {"orderByFields": "Name DESC"},
                "either order_by or the orderByFields kwarg",
            ),
            (
                {"result_offset": 10},
                {"resultOffset": 10},
                "either result_offset or the resultOffset kwarg",
            ),
            (
                {"result_record_count": 5},
                {"resultRecordCount": 5},
                "either result_record_count or the resultRecordCount kwarg",
            ),
        ],
        ids=[
            "order_by_and_order_by_fields_kwarg",
            "result_offset_and_result_offset_kwarg",
            "result_record_count_and_result_record_count_kwarg",
        ],
    )
    def test_raises_when_named_param_duplicates_its_kwarg(
        self, query_filter, named, extra, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            _LegacyLayer._validate_raw_kwargs(query_filter, extra, **named)

    @pytest.mark.parametrize(
        "query_filter",
        [
            QueryFilter(geometry={"x": 1, "y": 2}),
            QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="within"),
            QueryFilter(),
        ],
        ids=["no_rel", "other_rel", "no_geometry"],
    )
    def test_raises_when_relation_param_given_without_relation(self, query_filter):
        with pytest.raises(
            InvalidParameterError,
            match="relationParam has no effect unless spatial_rel='relation'; "
            "pass it as relation_param",
        ):
            _LegacyLayer._validate_raw_kwargs(
                query_filter, {"relationParam": "T********"}
            )
