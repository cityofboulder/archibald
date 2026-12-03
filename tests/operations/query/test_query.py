"""Tests for QueryOperation."""

import json
import re

import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.models import QueryResult
from archibald.operations.query import QueryFilter
from tests.helpers import (
    TRANSPORTATION_WKT,
    make_feature,
    make_response,
)


class TestValidateExtra:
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
    def test_raises_with_method_hint_when_extra_selects_a_response_mode(
        self, query_op, query_filter, key, value, method
    ):
        match = re.escape(
            f"{key} selects a different response mode; "
            f"use layer.{method}() instead of query()."
        )

        with pytest.raises(InvalidParameterError, match=match):
            query_op._validate_extra(query_filter, {key: value})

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
            "no_extra",
        ],
    )
    def test_passes_when_extra_is_consistent_with_filter(
        self, query_op, query_filter, extra
    ):
        result = query_op._validate_extra(query_filter, extra)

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
    def test_raises_when_extra_conflicts_with_filter(
        self, query_op, query_filter, extra, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            query_op._validate_extra(query_filter, extra)

    @pytest.mark.parametrize(
        "query_filter",
        [
            QueryFilter(geometry={"x": 1, "y": 2}),
            QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="within"),
            QueryFilter(),
        ],
        ids=["no_rel", "other_rel", "no_geometry"],
    )
    def test_raises_when_relation_param_given_without_relation(
        self, query_op, query_filter
    ):
        with pytest.raises(
            InvalidParameterError,
            match="relationParam has no effect unless spatial_rel='relation'; "
            "pass it as relation_param",
        ):
            query_op._validate_extra(query_filter, {"relationParam": "T********"})


class TestBuildParams:
    @pytest.mark.anyio
    async def test_core_keys_always_present(self, query_op):
        params = await query_op._build_params(
            QueryFilter(where="Status = 1"),
            out_fields="OBJECTID,Name",
            return_geometry=False,
            extra={},
        )

        assert params["where"] == "Status = 1"
        assert params["outFields"] == "OBJECTID,Name"
        assert params["returnGeometry"] == "false"

    @pytest.mark.anyio
    async def test_overrides_format_param_when_return_geometry_true(
        self, query_op, query_filter
    ):
        params = await query_op._build_params(
            query_filter,
            out_fields="OBJECTID",
            return_geometry=True,
            extra={"f": "json"},
        )

        assert params["f"] == "geojson"

    @pytest.mark.anyio
    async def test_default_order_by_objectid_asc(self, query_op, query_filter):
        params = await query_op._build_params(
            query_filter, out_fields="OBJECTID", return_geometry=False, extra={}
        )

        assert params["orderByFields"] == "OBJECTID ASC"

    @pytest.mark.anyio
    async def test_default_order_by_overridden_when_param_provided(
        self, query_op, query_filter
    ):
        params = await query_op._build_params(
            query_filter,
            out_fields="OBJECTID",
            return_geometry=False,
            extra={"orderByFields": "Name DESC"},
        )

        assert params["orderByFields"] == "Name DESC"

    @pytest.mark.anyio
    async def test_extra_kwargs_merged_into_params(self, query_op, query_filter):
        params = await query_op._build_params(
            query_filter,
            out_fields="OBJECTID",
            return_geometry=False,
            extra={"resultType": "tile"},
        )

        assert params["resultType"] == "tile"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "window,expected",
        [
            (
                {"resultOffset": "500", "resultRecordCount": "1"},
                {"resultOffset": 500, "resultRecordCount": 1},
            ),
            (
                {"resultOffset": 500, "resultRecordCount": 1},
                {"resultOffset": 500, "resultRecordCount": 1},
            ),
            ({}, {}),
        ],
        ids=["strings_cast_to_int", "ints_unchanged", "omitted_when_not_supplied"],
    )
    async def test_window_params_cast_to_int_when_supplied(
        self, query_op, query_filter, window, expected
    ):
        params = await query_op._build_params(
            query_filter,
            out_fields="OBJECTID",
            return_geometry=False,
            extra=window,
        )

        actual = {
            k: params[k] for k in ("resultOffset", "resultRecordCount") if k in params
        }
        assert actual == expected


class TestExecute:
    @pytest.mark.anyio
    async def test_returns_query_result_for_single_page(
        self, query_op, mock_layer, query_filter
    ):
        features = [make_feature(1), make_feature(2)]
        mock_layer._client.post.return_value = make_response({"features": features})

        result = await query_op.execute(query_filter, out_fields=["OBJECTID", "Name"])

        assert isinstance(result, QueryResult)
        assert result.features == features

    @pytest.mark.anyio
    async def test_result_geojson_true_when_geometry_returned(
        self, query_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(query_filter, return_geometry=True)

        assert result.geojson is True

    @pytest.mark.anyio
    async def test_result_geojson_false_and_crs_none_when_no_geometry(
        self, query_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(query_filter, return_geometry=False)

        assert result.geojson is False
        assert result.crs is None

    @pytest.mark.anyio
    async def test_result_crs_equals_explicit_out_sr(
        self, query_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(query_filter, return_geometry=True, out_sr=4326)

        assert result.crs == 4326

    @pytest.mark.anyio
    async def test_result_crs_defaults_to_layer_crs_when_out_sr_omitted(
        self, query_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(query_filter, return_geometry=True)

        assert result.crs == 3857

    @pytest.mark.parametrize(
        "layer_crs,out_sr,expected",
        [
            (TRANSPORTATION_WKT, None, 4326),
            (None, None, 4326),
            (3857, "2876", 2876),
            (TRANSPORTATION_WKT, 2876, 2876),
        ],
        ids=[
            "wkt_layer_crs_falls_back_to_4326",
            "undeclared_layer_crs_falls_back_to_4326",
            "numeric_string_out_sr_normalized_to_wkid",
            "explicit_out_sr_overrides_wkt_layer_crs",
        ],
    )
    @pytest.mark.anyio
    async def test_out_sr_and_result_crs_agree_when_geometry_returned(
        self, query_op, mock_layer, query_filter, layer_crs, out_sr, expected
    ):
        mock_layer.crs.return_value = layer_crs
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(
            query_filter, return_geometry=True, out_sr=out_sr
        )

        assert mock_layer._client.post.call_args.kwargs["data"]["outSR"] == str(
            expected
        )
        assert result.crs == expected

    @pytest.mark.parametrize(
        "out_sr",
        [TRANSPORTATION_WKT, True, 2876.0],
        ids=["wkt", "bool", "float"],
    )
    @pytest.mark.anyio
    async def test_raises_when_out_sr_is_not_a_wkid(
        self, query_op, mock_layer, query_filter, out_sr
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        with pytest.raises(InvalidParameterError, match="WKID"):
            await query_op.execute(query_filter, return_geometry=True, out_sr=out_sr)

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_result_crs_none_when_no_geometry_even_if_out_sr_provided(
        self, query_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(
            query_filter, return_geometry=False, out_sr=4326
        )

        assert result.crs is None

    @pytest.mark.anyio
    async def test_returns_features_from_fetch_pages(
        self, query_op, mocker, query_filter
    ):
        features = [make_feature(1), make_feature(2)]
        mock_fetch = mocker.patch(
            "archibald.operations.query.query.fetch_pages", return_value=features
        )

        result = await query_op.execute(query_filter, out_fields=["OBJECTID", "Name"])

        assert result.features == features
        mock_fetch.assert_called_once()

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_where_clause_has_bad_date_literal(
        self, query_op, mock_layer
    ):
        with pytest.raises(InvalidParameterError, match="bare string literal"):
            await query_op.execute(QueryFilter(where="EventDate = '2020-01-01'"))

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_sends_geometry_filter_when_geometry_given(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(
            QueryFilter(geometry=Point(1, 2), in_sr=2876, spatial_rel="within")
        )

        data = mock_layer._client.post.call_args.kwargs["data"]
        assert json.loads(data["geometry"]) == {
            "x": 1.0,
            "y": 2.0,
            "spatialReference": {"wkid": 2876},
        }
        assert data["geometryType"] == "esriGeometryPoint"
        assert data["inSR"] == "2876"
        assert data["spatialRel"] == "esriSpatialRelWithin"

    @pytest.mark.anyio
    async def test_sends_buffer_when_distance_given(self, query_op, mock_layer):
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(
            QueryFilter(geometry=Point(1, 2), in_sr=2876, distance=50, units="meters")
        )

        data = mock_layer._client.post.call_args.kwargs["data"]
        assert data["distance"] == 50
        assert data["units"] == "esriSRUnit_Meter"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,expected",
        [('{"x": 1, "y": 2}', {"x": 1, "y": 2}), ("1,2", {"x": 1.0, "y": 2.0})],
        ids=["esri_json", "simple_syntax"],
    )
    async def test_sends_str_geometry_when_given_with_esri_kwargs(
        self, query_op, mock_layer, geometry, expected
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(
            QueryFilter(geometry=geometry),
            extra={
                "geometryType": "esriGeometryPoint",
                "inSR": "2876",
                "spatialRel": "esriSpatialRelWithin",
            },
        )

        data = mock_layer._client.post.call_args.kwargs["data"]
        assert json.loads(data["geometry"]) == expected
        assert data["geometryType"] == "esriGeometryPoint"
        assert data["inSR"] == "2876"
        assert data["spatialRel"] == "esriSpatialRelWithin"

    @pytest.mark.anyio
    async def test_raises_before_field_lookup_when_extra_selects_a_response_mode(
        self, query_op, query_filter, mock_layer
    ):
        with pytest.raises(InvalidParameterError, match="use layer.count"):
            await query_op.execute(
                query_filter,
                out_fields=["NoSuchField"],
                extra={"returnCountOnly": "true"},
            )

        mock_layer.fields.assert_not_called()

    @pytest.mark.anyio
    async def test_raises_before_request_when_filter_fails_metadata_validation(
        self, query_op, mock_layer
    ):
        mock_layer.geometry_type.return_value = None

        with pytest.raises(InvalidParameterError, match="has no geometry"):
            await query_op.execute(QueryFilter(geometry={"x": 1, "y": 2}))

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_sends_where_in_post_body_when_clause_exceeds_url_limits(
        self, query_op, mock_layer
    ):
        long_where = f"OBJECTID IN ({','.join(str(i) for i in range(5000))})"
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(QueryFilter(where=long_where), out_fields=["OBJECTID"])

        call = mock_layer._client.post.call_args
        assert call.kwargs["data"]["where"] == long_where
        mock_layer._client.get.assert_not_called()
