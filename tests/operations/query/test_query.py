"""Tests for QueryOperation."""

import json
import re

import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.models import QueryResult
from archibald.operations.query import QueryFilter
from tests.helpers import (
    MATCHABLE_SPATIAL_REL_CASES,
    NEVER_MATCHING_SPATIAL_REL_CASES,
    TRANSPORTATION_WKT,
    get_count_request_params,
    make_feature,
    make_first_page,
    make_paging_side_effect,
    make_response,
)


class TestResolveOutFields:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "out_fields,expected",
        [
            (None, "OBJECTID,Name,Status,Score,EventDate"),
            ("*", "OBJECTID,Name,Status,Score,EventDate"),
            (["OBJECTID", "Name"], "OBJECTID,Name"),
            ([" OBJECTID ", " Name "], "OBJECTID,Name"),
            ("  OBJECTID,Name  ", "OBJECTID,Name"),
            ("OBJECTID", "OBJECTID"),
            ("OBJECTID,Name,Status", "OBJECTID,Name,Status"),
        ],
        ids=[
            "none_returns_all_fields",
            "wildcard_returns_all_fields",
            "list_returns_comma_joined",
            "list_strips_whitespace_per_item",
            "string_is_stripped",
            "single_field",
            "partial_fields",
        ],
    )
    async def test_resolves_out_fields_when_fields_are_valid(
        self, query_op, out_fields, expected
    ):
        result = await query_op._resolve_out_fields(out_fields)

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "out_fields,match",
        [
            ("OBJECTID,Ghost", "Ghost"),
            ("Foo,Bar", "Foo"),
            ("name", "name"),
        ],
        ids=[
            "single_unknown_field",
            "multiple_unknown_fields",
            "case_sensitive_mismatch",
        ],
    )
    async def test_raises_for_unknown_fields(self, query_op, out_fields, match):
        with pytest.raises(InvalidParameterError, match=match):
            await query_op._resolve_out_fields(out_fields)


class TestValidateExtra:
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
                QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="relation"),
                {"relationParam": "T********"},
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
                QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="relation"),
                {},
                "requires a relationParam",
            ),
        ],
        ids=[
            "in_sr_and_in_sr_kwarg",
            "spatial_rel_and_spatial_rel_kwarg",
            "distance_and_distance_kwarg",
            "units_and_units_kwarg",
            "geometry_type_kwarg_mismatch",
            "relation_without_relation_param",
        ],
    )
    def test_raises_when_extra_conflicts_with_filter(
        self, query_op, query_filter, extra, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            query_op._validate_extra(query_filter, extra)

    @pytest.mark.parametrize(
        "relation_param",
        ["T********", "FF*FF****", "0FFFFF212", "212101212"],
        ids=["t_wildcards", "disjoint", "exact_matrix", "all_digits"],
    )
    def test_passes_when_relation_param_is_de9im_pattern(
        self, query_op, relation_param
    ):
        result = query_op._validate_extra(
            QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="relation"),
            {"relationParam": relation_param},
        )

        assert result is None

    @pytest.mark.parametrize(
        "relation_param",
        [
            "T*******",
            "T*********",
            "RELATE(G1, G2, 'T********')",
            "t********",
            "X********",
            "",
            123,
        ],
        ids=[
            "eight_chars",
            "ten_chars",
            "relate_wrapper",
            "lowercase",
            "invalid_char",
            "empty",
            "non_str",
        ],
    )
    def test_raises_when_relation_param_is_not_de9im_pattern(
        self, query_op, relation_param
    ):
        with pytest.raises(
            InvalidParameterError,
            match=r"relationParam must be a 9-character DE-9IM pattern .* got "
            + re.escape(repr(relation_param)),
        ):
            query_op._validate_extra(
                QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel="relation"),
                {"relationParam": relation_param},
            )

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
            match="relationParam has no effect unless spatial_rel='relation'",
        ):
            query_op._validate_extra(query_filter, {"relationParam": "T********"})


class TestValidateFilter:
    @pytest.mark.anyio
    async def test_raises_when_where_has_bad_date_literal(self, query_op):
        with pytest.raises(InvalidParameterError, match="bare string literal"):
            await query_op._validate_filter(
                QueryFilter(where="EventDate = '2020-01-01'")
            )

    @pytest.mark.anyio
    async def test_skips_layer_geometry_check_when_filter_has_no_geometry(
        self, query_op, mock_layer
    ):
        mock_layer.geometry_type.return_value = None

        result = await query_op._validate_filter(QueryFilter())

        assert result is None

    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_geometry(self, query_op, mock_layer):
        mock_layer.geometry_type.return_value = None

        with pytest.raises(InvalidParameterError, match="has no geometry"):
            await query_op._validate_filter(QueryFilter(geometry={"x": 1, "y": 2}))

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "query_filter,layer_type,match",
        [
            (
                QueryFilter(geometry=Point(1, 2), in_sr=2876, spatial_rel="overlaps"),
                "esriGeometryPolygon",
                "'overlaps' can never match a point query geometry against a "
                "polygon layer",
            ),
            (
                QueryFilter(
                    geometry={"x": 1, "y": 2}, in_sr=2876, spatial_rel="overlaps"
                ),
                "esriGeometryPolygon",
                "'overlaps' can never match a point query geometry against a "
                "polygon layer",
            ),
            (
                QueryFilter(
                    geometry=Point(1, 2),
                    in_sr=2876,
                    spatial_rel="within",
                    distance=50,
                    units="meters",
                ),
                "esriGeometryPoint",
                "'within' can never match a polygon query geometry against a "
                "point layer",
            ),
        ],
        ids=["shapely", "dict", "buffered_point_as_polygon"],
    )
    async def test_raises_when_spatial_rel_can_never_match(
        self, query_op, mock_layer, query_filter, layer_type, match
    ):
        mock_layer.geometry_type.return_value = layer_type

        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_filter(query_filter)

    @pytest.mark.anyio
    async def test_passes_when_buffered_point_can_overlap_polygon_layer(self, query_op):
        result = await query_op._validate_filter(
            QueryFilter(
                geometry=Point(1, 2),
                in_sr=2876,
                spatial_rel="overlaps",
                distance=50,
                units="meters",
            )
        )

        assert result is None


class TestValidateSpatialRel:
    @pytest.mark.parametrize(
        "spatial_rel,query_type,layer_type", MATCHABLE_SPATIAL_REL_CASES
    )
    def test_passes_when_spatial_rel_can_match(
        self, query_op, spatial_rel, query_type, layer_type
    ):
        result = query_op._validate_spatial_rel(spatial_rel, query_type, layer_type)

        assert result is None

    @pytest.mark.parametrize(
        "spatial_rel,query_type,layer_type,match", NEVER_MATCHING_SPATIAL_REL_CASES
    )
    def test_raises_when_spatial_rel_can_never_match(
        self, query_op, spatial_rel, query_type, layer_type, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            query_op._validate_spatial_rel(spatial_rel, query_type, layer_type)

    @pytest.mark.parametrize(
        "spatial_rel", ["overlaps", "within"], ids=["overlaps", "within"]
    )
    def test_passes_when_envelope_matches_polygon_layer(self, query_op, spatial_rel):
        result = query_op._validate_spatial_rel(
            spatial_rel, "esriGeometryEnvelope", "esriGeometryPolygon"
        )

        assert result is None

    def test_raises_for_envelope_where_polygon_can_never_match(self, query_op):
        with pytest.raises(
            InvalidParameterError,
            match="'within' can never match a polygon query geometry against a "
            "line layer",
        ):
            query_op._validate_spatial_rel(
                "within", "esriGeometryEnvelope", "esriGeometryPolyline"
            )

    def test_skips_check_when_layer_type_has_no_shape_class(self, query_op):
        result = query_op._validate_spatial_rel(
            "overlaps", "esriGeometryPoint", "esriGeometryMultiPatch"
        )

        assert result is None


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


class TestFetchRemainingPages:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "window,first_data",
        [
            ({}, make_first_page(0, 1000, exceeded=False)),
            ({}, make_first_page(0, 1000, exceeded=False, in_properties=True)),
            ({"resultRecordCount": 1}, make_first_page(0, 1)),
            ({"resultOffset": 500, "resultRecordCount": 1}, make_first_page(500, 1)),
        ],
        ids=[
            "flag_not_set",
            "flag_not_set_in_properties",
            "record_count_met_by_first_page",
            "offset_and_record_count_met_by_first_page",
        ],
    )
    async def test_makes_no_requests_when_nothing_remains(
        self, query_op, mock_layer, window, first_data
    ):
        params = {"where": "1=1", **window}

        result = await query_op._fetch_remaining_pages(params, first_data)

        assert result == []
        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "window,first_data,total,expected_oids",
        [
            ({}, make_first_page(0, 1000), 1000, []),
            ({}, make_first_page(0, 1000), 2500, range(1000, 2500)),
            ({}, make_first_page(0, 500), 1200, range(500, 1200)),
            ({}, make_first_page(0, 1000, in_properties=True), 1500, range(1000, 1500)),
            ({}, make_first_page(0, 0), 1500, range(0, 1500)),
            (
                {"resultOffset": 500},
                make_first_page(500, 1000),
                2500,
                range(1500, 2500),
            ),
            (
                {"resultRecordCount": 1500},
                make_first_page(0, 1000),
                2500,
                range(1000, 1500),
            ),
            (
                {"resultOffset": 2000, "resultRecordCount": 1000},
                make_first_page(2000, 400),
                2500,
                range(2400, 2500),
            ),
        ],
        ids=[
            "total_equals_first_page",
            "full_first_page",
            "short_first_page_sizes_later_pages",
            "flag_in_properties",
            "empty_first_page_falls_back_to_max_record_count",
            "offset_pages_to_end",
            "record_count_above_max_trims_last_page",
            "offset_and_record_count_capped_by_total",
        ],
    )
    async def test_fetches_exactly_the_rest_of_the_window(
        self, query_op, mock_layer, window, first_data, total, expected_oids
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(total)
        params = {"where": "1=1", **window}

        result = await query_op._fetch_remaining_pages(params, first_data)

        assert [f["properties"]["OBJECTID"] for f in result] == list(expected_oids)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "key,value",
        [
            ("where", "Status = 'A'"),
            ("objectIds", "1,2,3"),
            ("geometry", '{"x": 1, "y": 2}'),
            ("geometryType", "esriGeometryPoint"),
            ("inSR", "2876"),
            ("spatialRel", "esriSpatialRelWithin"),
            ("distance", 50),
            ("units", "esriSRUnit_Meter"),
            ("time", "1700000000000"),
            ("datumTransformation", "1241"),
            ("returnDistinctValues", "true"),
            ("outFields", "OBJECTID,Name"),
        ],
        ids=[
            "where",
            "object_ids",
            "geometry",
            "geometry_type",
            "in_sr",
            "spatial_rel",
            "distance",
            "units",
            "time",
            "datum_transformation",
            "return_distinct_values",
            "out_fields",
        ],
    )
    async def test_count_request_keeps_param_when_it_affects_matching(
        self, query_op, mock_layer, key, value
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(1500)
        params = {"where": "1=1", key: value}

        await query_op._fetch_remaining_pages(params, make_first_page(0, 1000))

        assert get_count_request_params(mock_layer._client.post)[key] == value

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "key",
        [
            "orderByFields",
            "resultOffset",
            "resultRecordCount",
            "resultType",
            "resultPaginationToken",
            "returnExceededLimitFeatures",
            "returnGeometry",
            "outSR",
            "maxAllowableOffset",
            "geometryPrecision",
            "returnZ",
            "returnM",
            "multipatchOption",
            "quantizationParameters",
            "returnCentroid",
            "returnTrueCurves",
            "returnEnvelope",
            "returnIdsOnly",
            "returnExtentOnly",
            "returnUniqueIdsOnly",
            "outStatistics",
            "groupByFieldsForStatistics",
            "havingClause",
        ],
        ids=lambda key: key,
    )
    async def test_count_request_drops_param_when_it_only_shapes_output(
        self, query_op, mock_layer, key
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(1500)
        params = {"where": "1=1", key: 1500}

        await query_op._fetch_remaining_pages(params, make_first_page(0, 1000))

        assert key not in get_count_request_params(mock_layer._client.post)

    @pytest.mark.anyio
    async def test_count_request_uses_json_format_when_pages_use_geojson(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(1500)
        params = {"where": "1=1", "f": "geojson"}

        await query_op._fetch_remaining_pages(params, make_first_page(0, 1000))

        count_params = get_count_request_params(mock_layer._client.post)
        assert count_params["f"] == "json"
        assert count_params["returnCountOnly"] == "true"


class TestExecute:
    @pytest.mark.anyio
    async def test_returns_query_result_for_single_page(self, query_op, mock_layer):
        features = [make_feature(1), make_feature(2)]
        mock_layer._client.post.return_value = make_response({"features": features})

        result = await query_op.execute(where="1=1", out_fields=["OBJECTID", "Name"])

        assert isinstance(result, QueryResult)
        assert result.features == features

    @pytest.mark.anyio
    async def test_result_geojson_true_when_geometry_returned(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=True)

        assert result.geojson is True

    @pytest.mark.anyio
    async def test_result_geojson_false_and_crs_none_when_no_geometry(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=False)

        assert result.geojson is False
        assert result.crs is None

    @pytest.mark.anyio
    async def test_result_crs_equals_explicit_out_sr(self, query_op, mock_layer):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=True, out_sr=4326)

        assert result.crs == 4326

    @pytest.mark.anyio
    async def test_result_crs_defaults_to_layer_crs_when_out_sr_omitted(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=True)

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
        self, query_op, mock_layer, layer_crs, out_sr, expected
    ):
        mock_layer.crs.return_value = layer_crs
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=True, out_sr=out_sr)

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
    async def test_raises_when_out_sr_is_not_a_wkid(self, query_op, mock_layer, out_sr):
        mock_layer._client.post.return_value = make_response({"features": []})

        with pytest.raises(InvalidParameterError, match="WKID"):
            await query_op.execute(return_geometry=True, out_sr=out_sr)

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_result_crs_none_when_no_geometry_even_if_out_sr_provided(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        result = await query_op.execute(return_geometry=False, out_sr=4326)

        assert result.crs is None

    @pytest.mark.anyio
    async def test_paginates_when_exceeded_transfer_limit(
        self, query_op, mock_layer, mocker
    ):
        first_page = [make_feature(1)]
        second_page = [make_feature(2)]
        mock_layer._client.post.return_value = make_response(
            {"features": first_page, "exceededTransferLimit": True}
        )
        mocker.patch.object(
            query_op, "_fetch_remaining_pages", return_value=second_page
        )

        result = await query_op.execute(out_fields=["OBJECTID", "Name"])

        assert result.features == first_page + second_page

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_where_clause_has_bad_date_literal(
        self, query_op, mock_layer
    ):
        with pytest.raises(InvalidParameterError, match="bare string literal"):
            await query_op.execute(where="EventDate = '2020-01-01'")

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_sends_geometry_filter_when_geometry_given(
        self, query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(geometry=Point(1, 2), in_sr=2876, spatial_rel="within")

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
            geometry=Point(1, 2), in_sr=2876, distance=50, units="meters"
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
            geometry=geometry,
            geometryType="esriGeometryPoint",
            inSR="2876",
            spatialRel="esriSpatialRelWithin",
        )

        data = mock_layer._client.post.call_args.kwargs["data"]
        assert json.loads(data["geometry"]) == expected
        assert data["geometryType"] == "esriGeometryPoint"
        assert data["inSR"] == "2876"
        assert data["spatialRel"] == "esriSpatialRelWithin"

    @pytest.mark.anyio
    async def test_raises_before_request_when_geometry_filter_is_invalid(
        self, query_op, mock_layer
    ):
        with pytest.raises(InvalidParameterError, match="pass in_sr"):
            await query_op.execute(geometry=Point(1, 2))

        mock_layer._client.post.assert_not_called()

    @pytest.mark.anyio
    async def test_sends_where_in_post_body_when_clause_exceeds_url_limits(
        self, query_op, mock_layer
    ):
        long_where = f"OBJECTID IN ({','.join(str(i) for i in range(5000))})"
        mock_layer._client.post.return_value = make_response({"features": []})

        await query_op.execute(where=long_where, out_fields=["OBJECTID"])

        call = mock_layer._client.post.call_args
        assert call.kwargs["data"]["where"] == long_where
        mock_layer._client.get.assert_not_called()
