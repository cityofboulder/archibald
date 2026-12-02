"""Tests for QueryOperation."""

import json
import re

import pytest
from shapely.geometry import GeometryCollection, Point, Polygon

from archibald.exceptions import InvalidParameterError
from archibald.models import FieldsResult, QueryResult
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


class TestNormalizeOutFields:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "out_fields,expected",
        [
            (None, "OBJECTID,Name,Status,Score,EventDate"),
            ("*", "OBJECTID,Name,Status,Score,EventDate"),
            (["OBJECTID", "Name"], "OBJECTID,Name"),
            ([" OBJECTID ", " Name "], "OBJECTID,Name"),
            ("  OBJECTID,Name  ", "OBJECTID,Name"),
        ],
        ids=[
            "none_returns_all_fields",
            "wildcard_returns_all_fields",
            "list_returns_comma_joined",
            "list_strips_whitespace_per_item",
            "string_is_stripped",
        ],
    )
    async def test_normalizes_out_fields(self, query_op, out_fields, expected):
        result = await query_op._normalize_out_fields(out_fields)

        assert result == expected


class TestValidateFields:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "out_fields",
        ["OBJECTID", "OBJECTID,Name", "OBJECTID,Name,Status"],
        ids=["single_field", "partial_fields", "all_fields"],
    )
    async def test_passes_when_fields_are_valid(self, query_op, out_fields):
        result = await query_op._validate_fields(out_fields)

        assert result is None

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
            await query_op._validate_fields(out_fields)


class TestNormalizeGeometryParams:
    @pytest.mark.parametrize(
        "geometry,expected",
        [
            ('{"x": 1, "y": 2}', {"x": 1, "y": 2}),
            ("[1, 2]", [1, 2]),
            ("1,2", {"x": 1.0, "y": 2.0}),
            (" -105.3 , 40.0 ", {"x": -105.3, "y": 40.0}),
            ("0,0,1,1", {"xmin": 0.0, "ymin": 0.0, "xmax": 1.0, "ymax": 1.0}),
            ("1,2,3", "1,2,3"),
            ("a,b", "a,b"),
            ("", ""),
        ],
        ids=[
            "esri_json_parsed",
            "non_object_json_parsed",
            "simple_point",
            "simple_point_with_whitespace",
            "simple_envelope",
            "three_numbers_unchanged",
            "non_numeric_unchanged",
            "empty_unchanged",
        ],
    )
    def test_parses_str_geometry_when_possible(self, query_op, geometry, expected):
        result = query_op._normalize_geometry_params(geometry)

        assert result == expected

    @pytest.mark.parametrize(
        "geometry",
        [None, Point(1, 2), {"x": 1, "y": 2}],
        ids=["none", "shapely", "dict"],
    )
    def test_returns_geometry_unchanged_when_not_str(self, query_op, geometry):
        result = query_op._normalize_geometry_params(geometry)

        assert result is geometry


class TestValidateGeometryParams:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,in_sr,spatial_rel,kwargs",
        [
            (None, None, None, {}),
            (Point(1, 2), 2876, None, {}),
            (Point(1, 2), TRANSPORTATION_WKT, "within", {}),
            ({"x": 1, "y": 2}, None, None, {}),
            ({"x": 1, "y": 2}, 2876, None, {}),
            ({"x": 1, "y": 2, "spatialReference": {"wkid": 2876}}, None, None, {}),
            (
                {"x": 1, "y": 2},
                None,
                None,
                {"inSR": "2876", "geometryType": "esriGeometryPoint"},
            ),
            ({"x": 1, "y": 2}, None, None, {"spatialRel": "esriSpatialRelWithin"}),
            ({"x": 1, "y": 2}, None, "relation", {"relationParam": "T********"}),
        ],
        ids=[
            "no_geometry",
            "shapely_with_wkid",
            "shapely_with_wkt",
            "dict_without_sr",
            "dict_with_in_sr",
            "dict_with_embedded_sr",
            "esri_kwargs_matching_geometry",
            "spatial_rel_kwarg_alone",
            "relation_with_relation_param",
        ],
    )
    async def test_passes_when_geometry_params_are_valid(
        self, query_op, geometry, in_sr, spatial_rel, kwargs
    ):
        result = await query_op._validate_geometry_params(
            geometry, in_sr, spatial_rel, kwargs
        )

        assert result is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,in_sr,spatial_rel,kwargs,match",
        [
            (None, 2876, None, {"inSR": "2876"}, "either in_sr or the inSR kwarg"),
            (
                Point(1, 2),
                2876,
                "within",
                {"spatialRel": "esriSpatialRelWithin"},
                "either spatial_rel or the spatialRel kwarg",
            ),
            (None, 2876, None, {}, "require a geometry"),
            (None, None, "within", {}, "require a geometry"),
            (Point(1, 2), True, None, {}, "must be a WKID"),
            ("not a geometry", None, None, {}, "must be ESRI JSON or simple syntax"),
            ([1, 2], None, None, {}, "got list"),
            (Point(1, 2), None, None, {}, "pass in_sr"),
            (Point(), 2876, None, {}, "must not be empty"),
            (GeometryCollection([Point(0, 0)]), 2876, None, {}, "'GeometryCollection'"),
            ({"x": 1}, None, None, {}, "exactly one of"),
            (
                {"x": 1, "y": 2, "spatialReference": {"wkid": 2876}},
                2876,
                None,
                {},
                "either in_sr or a spatialReference",
            ),
            (
                {"x": 1, "y": 2},
                None,
                None,
                {"geometryType": "esriGeometryPolygon"},
                "disagrees",
            ),
            ({"x": 1, "y": 2}, None, "near", {}, "Invalid spatial_rel: near"),
            ({"x": 1, "y": 2}, None, "relation", {}, "requires a relationParam"),
        ],
        ids=[
            "in_sr_and_in_sr_kwarg",
            "spatial_rel_and_spatial_rel_kwarg",
            "in_sr_without_geometry",
            "spatial_rel_without_geometry",
            "in_sr_not_wkid_or_wkt",
            "unparsed_str",
            "unsupported_type",
            "shapely_without_in_sr",
            "empty_shapely",
            "unsupported_shapely_type",
            "invalid_dict",
            "embedded_sr_and_in_sr",
            "geometry_type_kwarg_mismatch",
            "unknown_spatial_rel",
            "relation_without_relation_param",
        ],
    )
    async def test_raises_when_geometry_params_are_invalid(
        self, query_op, geometry, in_sr, spatial_rel, kwargs, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_geometry_params(
                geometry, in_sr, spatial_rel, kwargs
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "distance,units",
        [(50, "meters"), (0.5, "miles"), (100, "us_nautical_miles")],
        ids=["int_distance", "float_distance", "multiword_units"],
    )
    async def test_passes_when_buffer_params_are_valid(self, query_op, distance, units):
        result = await query_op._validate_geometry_params(
            Point(1, 2), 2876, None, {}, distance=distance, units=units
        )

        assert result is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,kwargs,distance,units,match",
        [
            (
                Point(1, 2),
                {"distance": 50},
                50,
                "meters",
                "either distance or the distance kwarg",
            ),
            (
                Point(1, 2),
                {"units": "esriSRUnit_Meter"},
                50,
                "meters",
                "either units or the units kwarg",
            ),
            (None, {}, 50, "meters", "require a geometry"),
            (None, {}, None, "meters", "require a geometry"),
            (Point(1, 2), {}, 50, None, "must be given together"),
            (Point(1, 2), {}, None, "meters", "must be given together"),
            (Point(1, 2), {}, 0, "meters", "must be > 0, got 0"),
            (Point(1, 2), {}, -5, "meters", "must be > 0, got -5"),
            (Point(1, 2), {}, float("nan"), "meters", "must be > 0, got nan"),
            (Point(1, 2), {}, True, "meters", "must be a number, got bool"),
            (Point(1, 2), {}, "50", "meters", "must be a number, got str"),
            (Point(1, 2), {}, 50, "yards", "Invalid units: yards"),
        ],
        ids=[
            "distance_and_distance_kwarg",
            "units_and_units_kwarg",
            "distance_without_geometry",
            "units_without_geometry",
            "distance_without_units",
            "units_without_distance",
            "zero_distance",
            "negative_distance",
            "nan_distance",
            "bool_distance",
            "str_distance",
            "unknown_units",
        ],
    )
    async def test_raises_when_buffer_params_are_invalid(
        self, query_op, geometry, kwargs, distance, units, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_geometry_params(
                geometry, 2876, None, kwargs, distance=distance, units=units
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,spatial_rel,distance,units,match",
        [
            (
                Point(1, 2),
                "esriSpatialRelWithin",
                None,
                None,
                "did you mean spatial_rel='within' instead of 'esriSpatialRelWithin'",
            ),
            (
                Point(1, 2),
                None,
                50,
                "esriSRUnit_StatuteMile",
                "did you mean units='miles' instead of 'esriSRUnit_StatuteMile'",
            ),
            (
                None,
                "esriSpatialRelIntersects",
                None,
                None,
                "did you mean spatial_rel='intersects'",
            ),
        ],
        ids=["spatial_rel", "units", "hint_before_missing_geometry"],
    )
    async def test_raises_with_simple_name_hint_when_given_esri_name(
        self, query_op, geometry, spatial_rel, distance, units, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_geometry_params(
                geometry, 2876, spatial_rel, {}, distance=distance, units=units
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "relation_param",
        ["T********", "FF*FF****", "0FFFFF212", "212101212"],
        ids=["t_wildcards", "disjoint", "exact_matrix", "all_digits"],
    )
    async def test_passes_when_relation_param_is_de9im_pattern(
        self, query_op, relation_param
    ):
        result = await query_op._validate_geometry_params(
            {"x": 1, "y": 2}, None, "relation", {"relationParam": relation_param}
        )

        assert result is None

    @pytest.mark.anyio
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
    async def test_raises_when_relation_param_is_not_de9im_pattern(
        self, query_op, relation_param
    ):
        with pytest.raises(
            InvalidParameterError,
            match=r"relationParam must be a 9-character DE-9IM pattern .* got "
            + re.escape(repr(relation_param)),
        ):
            await query_op._validate_geometry_params(
                {"x": 1, "y": 2}, None, "relation", {"relationParam": relation_param}
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,spatial_rel",
        [({"x": 1, "y": 2}, None), ({"x": 1, "y": 2}, "within"), (None, None)],
        ids=["no_rel", "other_rel", "no_geometry"],
    )
    async def test_raises_when_relation_param_given_without_relation(
        self, query_op, geometry, spatial_rel
    ):
        with pytest.raises(
            InvalidParameterError,
            match="relationParam has no effect unless spatial_rel='relation'",
        ):
            await query_op._validate_geometry_params(
                geometry, None, spatial_rel, {"relationParam": "T********"}
            )

    @pytest.mark.anyio
    async def test_passes_when_relation_param_given_with_raw_spatial_rel_kwarg(
        self, query_op
    ):
        kwargs = {"spatialRel": "esriSpatialRelRelation", "relationParam": "T********"}

        result = await query_op._validate_geometry_params(
            {"x": 1, "y": 2}, None, None, kwargs
        )

        assert result is None

    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_geometry(self, query_op, mock_layer):
        mock_layer.geometry_type.return_value = None

        with pytest.raises(InvalidParameterError, match="has no geometry"):
            await query_op._validate_geometry_params({"x": 1, "y": 2}, None, None, {})

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "geometry,distance,units,spatial_rel,layer_type,match",
        [
            (
                Point(1, 2),
                None,
                None,
                "overlaps",
                "esriGeometryPolygon",
                "'overlaps' can never match a point query geometry against a "
                "polygon layer",
            ),
            (
                {"x": 1, "y": 2},
                None,
                None,
                "overlaps",
                "esriGeometryPolygon",
                "'overlaps' can never match a point query geometry against a "
                "polygon layer",
            ),
            (
                Point(1, 2),
                50,
                "meters",
                "within",
                "esriGeometryPoint",
                "'within' can never match a polygon query geometry against a "
                "point layer",
            ),
        ],
        ids=["shapely", "dict", "buffered_point_as_polygon"],
    )
    async def test_raises_when_spatial_rel_can_never_match(
        self,
        query_op,
        mock_layer,
        geometry,
        distance,
        units,
        spatial_rel,
        layer_type,
        match,
    ):
        mock_layer.geometry_type.return_value = layer_type

        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_geometry_params(
                geometry, 2876, spatial_rel, {}, distance=distance, units=units
            )

    @pytest.mark.anyio
    async def test_passes_when_buffered_point_can_overlap_polygon_layer(self, query_op):
        result = await query_op._validate_geometry_params(
            Point(1, 2), 2876, "overlaps", {}, distance=50, units="meters"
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


class TestValidateDateLiterals:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "where",
        [
            "Status = 1",
            "EventDate = DATE '2020-01-01'",
            "EventDate = TIMESTAMP '2020-01-01 10:00:00'",
            "EventDate BETWEEN DATE '2020-01-01' AND DATE '2020-01-05'",
            "EventDate NOT BETWEEN DATE '2020-01-01' AND DATE '2020-01-05'",
            "EventDate IN (DATE '2020-01-01', DATE '2020-01-02')",
            "EventDate NOT IN (DATE '2020-01-01')",
            "Name = '2020-01-01'",
        ],
        ids=[
            "no_date_field_referenced",
            "date_keyword",
            "timestamp_keyword",
            "between_valid",
            "not_between_valid",
            "in_list_valid",
            "not_in_list_valid",
            "string_field_resembling_date_ignored",
        ],
    )
    async def test_passes_for_valid_where_clauses(self, query_op, where):
        await query_op._validate_date_literals(where)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "where, match",
        [
            ("EventDate = '2020-01-01'", "bare string literal"),
            ("EventDate = DATE '01/01/2020'", "malformed DATE literal"),
            ("EventDate = TIMESTAMP '2020-01-01'", "malformed TIMESTAMP literal"),
            (
                "EventDate BETWEEN DATE '2020/01/01' AND DATE '2020-01-05'",
                "malformed DATE literal",
            ),
            (
                "EventDate BETWEEN '2020-01-01' AND DATE '2020-01-05'",
                "bare string literal",
            ),
            (
                "EventDate NOT BETWEEN DATE '2020-01-01' AND DATE '2020/01/05'",
                "malformed DATE literal",
            ),
            (
                "EventDate IN (DATE '2020-01-01', DATE '2020/01/02')",
                "malformed DATE literal",
            ),
            (
                "EventDate IN (DATE '2020-01-01', '2020-01-02')",
                "bare string literal",
            ),
            (
                "EventDate NOT IN (DATE '2020/01/01')",
                "malformed DATE literal",
            ),
            ("EventDate = TIME '14:35:00'", "does not support the 'TIME' keyword"),
        ],
        ids=[
            "bare_literal",
            "malformed_date_format",
            "timestamp_missing_time",
            "between_first_literal_malformed",
            "between_first_literal_bare",
            "not_between_second_literal_malformed",
            "in_list_contains_malformed_literal",
            "in_list_contains_bare_literal",
            "not_in_list_contains_malformed_literal",
            "wrong_keyword_for_field_type",
        ],
    )
    async def test_raises_for_invalid_where_clauses(self, query_op, where, match):
        with pytest.raises(InvalidParameterError, match=match):
            await query_op._validate_date_literals(where)

    @pytest.mark.anyio
    async def test_raises_when_dateonly_field_given_timestamp_keyword(
        self, query_op, mock_layer
    ):
        mock_layer.fields.return_value = FieldsResult(
            fields=[{"name": "EventDateOnly", "type": "esriFieldTypeDateOnly"}]
        )

        with pytest.raises(
            InvalidParameterError, match="does not support the 'TIMESTAMP' keyword"
        ):
            await query_op._validate_date_literals(
                "EventDateOnly = TIMESTAMP '2020-01-01 10:00:00'"
            )

    @pytest.mark.anyio
    async def test_raises_when_timeonly_field_given_date_keyword(
        self, query_op, mock_layer
    ):
        mock_layer.fields.return_value = FieldsResult(
            fields=[{"name": "EventTimeOnly", "type": "esriFieldTypeTimeOnly"}]
        )

        with pytest.raises(
            InvalidParameterError, match="does not support the 'DATE' keyword"
        ):
            await query_op._validate_date_literals("EventTimeOnly = DATE '2020-01-01'")

    @pytest.mark.anyio
    async def test_raises_when_timestamp_offset_literal_missing_offset(
        self, query_op, mock_layer
    ):
        mock_layer.fields.return_value = FieldsResult(
            fields=[{"name": "EventTsOffset", "type": "esriFieldTypeTimestampOffset"}]
        )

        with pytest.raises(InvalidParameterError, match="malformed TIMESTAMP literal"):
            await query_op._validate_date_literals(
                "EventTsOffset = TIMESTAMP '2020-01-01 10:00:00'"
            )


class TestBuildParams:
    @pytest.mark.anyio
    async def test_core_keys_always_present(self, query_op):
        params = await query_op._build_params(
            where="Status = 1",
            out_fields="OBJECTID,Name",
            return_geometry=False,
        )

        assert params["where"] == "Status = 1"
        assert params["outFields"] == "OBJECTID,Name"
        assert params["returnGeometry"] == "false"

    @pytest.mark.anyio
    async def test_adds_geojson_format_when_return_geometry_true(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=True
        )

        assert params["f"] == "geojson"

    @pytest.mark.anyio
    async def test_overrides_format_param_when_return_geometry_true(self, query_op):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=True,
            f="json",
        )

        assert params["f"] == "geojson"

    @pytest.mark.anyio
    async def test_omits_format_param_when_return_geometry_false(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=False
        )

        assert "f" not in params

    @pytest.mark.anyio
    async def test_out_sr_stringified_when_provided(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=True, out_sr=4326
        )

        assert params["outSR"] == "4326"

    @pytest.mark.anyio
    async def test_out_sr_omitted_when_none(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=True
        )

        assert "outSR" not in params

    @pytest.mark.anyio
    async def test_default_order_by_objectid_asc(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=False
        )

        assert params["orderByFields"] == "OBJECTID ASC"

    @pytest.mark.anyio
    async def test_default_order_by_overridden_when_param_provided(self, query_op):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            orderByFields="Name DESC",
        )

        assert params["orderByFields"] == "Name DESC"

    @pytest.mark.anyio
    async def test_extra_kwargs_merged_into_params(self, query_op):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            resultType="tile",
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
        self, query_op, window, expected
    ):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            **window,
        )

        actual = {
            k: params[k] for k in ("resultOffset", "resultRecordCount") if k in params
        }
        assert actual == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "in_sr,expected_sr_object,expected_in_sr",
        [
            (2876, {"wkid": 2876}, "2876"),
            (
                TRANSPORTATION_WKT,
                {"wkt": TRANSPORTATION_WKT},
                json.dumps({"wkt": TRANSPORTATION_WKT}),
            ),
        ],
        ids=["wkid", "wkt"],
    )
    async def test_shapely_geometry_sent_as_esri_json_with_embedded_sr(
        self, query_op, in_sr, expected_sr_object, expected_in_sr
    ):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            geometry=Polygon([(0, 0), (1, 0), (1, 1)]),
            in_sr=in_sr,
        )

        assert json.loads(params["geometry"]) == {
            "rings": [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 0.0]]],
            "spatialReference": expected_sr_object,
        }
        assert params["geometryType"] == "esriGeometryPolygon"
        assert params["inSR"] == expected_in_sr

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "in_sr,expected_in_sr",
        [(None, None), (2876, "2876")],
        ids=["without_in_sr", "with_in_sr"],
    )
    async def test_dict_geometry_sent_unchanged(self, query_op, in_sr, expected_in_sr):
        geometry = {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}

        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            geometry=geometry,
            in_sr=in_sr,
        )

        assert params["geometry"] == json.dumps(geometry)
        assert params["geometryType"] == "esriGeometryEnvelope"
        assert params.get("inSR") == expected_in_sr

    @pytest.mark.anyio
    async def test_geometry_filter_keys_omitted_when_no_geometry(self, query_op):
        params = await query_op._build_params(
            where="1=1", out_fields="OBJECTID", return_geometry=False
        )

        assert params.keys().isdisjoint(
            {"geometry", "geometryType", "inSR", "spatialRel", "distance", "units"}
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "spatial_rel,expected",
        [
            ("contains", "esriSpatialRelContains"),
            ("crosses", "esriSpatialRelCrosses"),
            ("disjoint", "esriSpatialRelDisjoint"),
            ("envelope_intersects", "esriSpatialRelEnvelopeIntersects"),
            ("index_intersects", "esriSpatialRelIndexIntersects"),
            ("intersects", "esriSpatialRelIntersects"),
            ("overlaps", "esriSpatialRelOverlaps"),
            ("relation", "esriSpatialRelRelation"),
            ("touches", "esriSpatialRelTouches"),
            ("within", "esriSpatialRelWithin"),
        ],
        ids=lambda value: value,
    )
    async def test_spatial_rel_sent_as_esri_name(self, query_op, spatial_rel, expected):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            geometry={"x": 1, "y": 2},
            spatial_rel=spatial_rel,
        )

        assert params["spatialRel"] == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "units,expected",
        [
            ("feet", "esriSRUnit_Foot"),
            ("kilometers", "esriSRUnit_Kilometer"),
            ("meters", "esriSRUnit_Meter"),
            ("miles", "esriSRUnit_StatuteMile"),
            ("nautical_miles", "esriSRUnit_NauticalMile"),
            ("us_nautical_miles", "esriSRUnit_USNauticalMile"),
        ],
        ids=lambda value: value,
    )
    async def test_buffer_sent_with_esri_units(self, query_op, units, expected):
        params = await query_op._build_params(
            where="1=1",
            out_fields="OBJECTID",
            return_geometry=False,
            geometry={"x": 1, "y": 2},
            distance=50,
            units=units,
        )

        assert params["distance"] == 50
        assert params["units"] == expected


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
