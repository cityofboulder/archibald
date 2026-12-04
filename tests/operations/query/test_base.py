"""Tests for BaseQueryOperation."""

import json

import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.operations.query import QueryFilter
from tests.helpers import (
    MATCHABLE_SPATIAL_REL_CASES,
    NEVER_MATCHING_SPATIAL_REL_CASES,
    SERVICE_PATH,
    make_response,
)


class TestPost:
    @pytest.mark.anyio
    async def test_posts_params_to_layer_query_endpoint(
        self, base_query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response({"features": []})

        await base_query_op._post({"where": "1=1"})

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query", data={"where": "1=1"}
        )

    @pytest.mark.anyio
    async def test_returns_response_json(self, base_query_op, mock_layer):
        mock_layer._client.post.return_value = make_response({"count": 3})

        result = await base_query_op._post({"where": "1=1"})

        assert result == {"count": 3}


class TestResolveFilter:
    @pytest.mark.anyio
    async def test_returns_filter_params_when_filter_is_valid(self, base_query_op):
        result = await base_query_op._resolve_filter(
            QueryFilter(where="Status = 1", geometry=Point(1, 2), in_sr=2876)
        )

        assert result["where"] == "Status = 1"
        assert json.loads(result["geometry"]) == {
            "x": 1.0,
            "y": 2.0,
            "spatialReference": {"wkid": 2876},
        }
        assert result["geometryType"] == "esriGeometryPoint"

    @pytest.mark.anyio
    async def test_raises_when_filter_fails_metadata_validation(
        self, base_query_op, mock_layer
    ):
        mock_layer.geometry_type.return_value = None

        with pytest.raises(InvalidParameterError, match="has no geometry"):
            await base_query_op._resolve_filter(QueryFilter(geometry={"x": 1, "y": 2}))


class TestResolveFieldNames:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields,expected",
        [
            (["Name", "OBJECTID"], ["Name", "OBJECTID"]),
            ([" OBJECTID ", " Name "], ["OBJECTID", "Name"]),
            (["OBJECTID,Name"], ["OBJECTID", "Name"]),
            ("  Status,Score  ", ["Status", "Score"]),
            ("OBJECTID, Name", ["OBJECTID", "Name"]),
            (" Status ,Score ", ["Status", "Score"]),
            ("EventDate", ["EventDate"]),
        ],
        ids=[
            "list_keeps_order",
            "list_strips_whitespace_per_item",
            "list_item_with_comma_is_split",
            "string_is_stripped_and_split",
            "string_strips_space_after_comma",
            "string_strips_whitespace_per_item",
            "single_field",
        ],
    )
    async def test_returns_names_when_fields_are_valid(
        self, base_query_op, fields, expected
    ):
        result = await base_query_op._resolve_field_names(fields)

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields,match",
        [
            ("*", r"Unknown field names: \*"),
            (["OBJECTID", "Ghost"], "Unknown field names: Ghost"),
            ("Foo,Bar", "Unknown field names: Bar, Foo"),
            ("name", "Unknown field names: name"),
            ("Name,Name,Ghost", "Unknown field names: Ghost"),
        ],
        ids=[
            "wildcard_is_not_expanded",
            "list_with_unknown_field",
            "string_with_unknown_fields",
            "case_sensitive_mismatch",
            "unknown_wins_over_duplicate",
        ],
    )
    async def test_raises_when_fields_are_unknown(self, base_query_op, fields, match):
        with pytest.raises(InvalidParameterError, match=match):
            await base_query_op._resolve_field_names(fields)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields,duplicates",
        [
            (["OBJECTID", "OBJECTID"], "OBJECTID"),
            ("OBJECTID,Name,OBJECTID", "OBJECTID"),
            ("Name, Name ", "Name"),
            (["Status,Name", "Status", "Name"], "Name, Status"),
        ],
        ids=[
            "list_repeats_a_field",
            "string_repeats_a_field",
            "repeat_after_stripping",
            "several_repeats_listed_sorted",
        ],
    )
    async def test_raises_when_fields_are_duplicated(
        self, base_query_op, fields, duplicates
    ):
        with pytest.raises(
            InvalidParameterError,
            match=f"Duplicate field names: {duplicates}. Name each field once.",
        ):
            await base_query_op._resolve_field_names(fields)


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
            ("OBJECTID, Name", "OBJECTID,Name"),
            ("OBJECTID", "OBJECTID"),
            ("OBJECTID,Name,Status", "OBJECTID,Name,Status"),
        ],
        ids=[
            "none_returns_all_fields",
            "wildcard_returns_all_fields",
            "list_returns_comma_joined",
            "list_strips_whitespace_per_item",
            "string_is_stripped",
            "string_strips_whitespace_per_item",
            "single_field",
            "partial_fields",
        ],
    )
    async def test_resolves_out_fields_when_fields_are_valid(
        self, base_query_op, out_fields, expected
    ):
        result = await base_query_op._resolve_out_fields(out_fields)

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
    async def test_raises_for_unknown_fields(self, base_query_op, out_fields, match):
        with pytest.raises(InvalidParameterError, match=match):
            await base_query_op._resolve_out_fields(out_fields)

    @pytest.mark.anyio
    async def test_raises_when_out_fields_repeat_a_field(self, base_query_op):
        with pytest.raises(
            InvalidParameterError, match="Duplicate field names: OBJECTID"
        ):
            await base_query_op._resolve_out_fields("OBJECTID,OBJECTID")


class TestValidateFilter:
    @pytest.mark.anyio
    async def test_raises_when_where_has_bad_date_literal(self, base_query_op):
        with pytest.raises(InvalidParameterError, match="bare string literal"):
            await base_query_op._validate_filter(
                QueryFilter(where="EventDate = '2020-01-01'")
            )

    @pytest.mark.anyio
    async def test_skips_layer_geometry_check_when_filter_has_no_geometry(
        self, base_query_op, mock_layer
    ):
        mock_layer.geometry_type.return_value = None

        result = await base_query_op._validate_filter(QueryFilter())

        assert result is None

    @pytest.mark.anyio
    async def test_raises_when_layer_has_no_geometry(self, base_query_op, mock_layer):
        mock_layer.geometry_type.return_value = None

        with pytest.raises(InvalidParameterError, match="has no geometry"):
            await base_query_op._validate_filter(QueryFilter(geometry={"x": 1, "y": 2}))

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
        self, base_query_op, mock_layer, query_filter, layer_type, match
    ):
        mock_layer.geometry_type.return_value = layer_type

        with pytest.raises(InvalidParameterError, match=match):
            await base_query_op._validate_filter(query_filter)

    @pytest.mark.anyio
    async def test_passes_when_buffered_point_can_overlap_polygon_layer(
        self, base_query_op
    ):
        result = await base_query_op._validate_filter(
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
        self, base_query_op, spatial_rel, query_type, layer_type
    ):
        result = base_query_op._validate_spatial_rel(
            spatial_rel, query_type, layer_type
        )

        assert result is None

    @pytest.mark.parametrize(
        "spatial_rel,query_type,layer_type,match", NEVER_MATCHING_SPATIAL_REL_CASES
    )
    def test_raises_when_spatial_rel_can_never_match(
        self, base_query_op, spatial_rel, query_type, layer_type, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            base_query_op._validate_spatial_rel(spatial_rel, query_type, layer_type)

    @pytest.mark.parametrize(
        "spatial_rel", ["overlaps", "within"], ids=["overlaps", "within"]
    )
    def test_passes_when_envelope_matches_polygon_layer(
        self, base_query_op, spatial_rel
    ):
        result = base_query_op._validate_spatial_rel(
            spatial_rel, "esriGeometryEnvelope", "esriGeometryPolygon"
        )

        assert result is None

    def test_raises_for_envelope_where_polygon_can_never_match(self, base_query_op):
        with pytest.raises(
            InvalidParameterError,
            match="'within' can never match a polygon query geometry against a "
            "line layer",
        ):
            base_query_op._validate_spatial_rel(
                "within", "esriGeometryEnvelope", "esriGeometryPolyline"
            )

    def test_skips_check_when_layer_type_has_no_shape_class(self, base_query_op):
        result = base_query_op._validate_spatial_rel(
            "overlaps", "esriGeometryPoint", "esriGeometryMultiPatch"
        )

        assert result is None
