"""Tests for QueryFilter."""

import re

import pytest
from shapely.geometry import GeometryCollection, Point

from archibald.exceptions import InvalidParameterError
from archibald.operations.query import QueryFilter
from tests.helpers import TRANSPORTATION_WKT


class TestParseGeometry:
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
    def test_parses_str_geometry_when_possible(self, geometry, expected):
        result = QueryFilter._parse_geometry(geometry)

        assert result == expected

    @pytest.mark.parametrize(
        "geometry",
        [None, Point(1, 2), {"x": 1, "y": 2}],
        ids=["none", "shapely", "dict"],
    )
    def test_returns_geometry_unchanged_when_not_str(self, geometry):
        result = QueryFilter._parse_geometry(geometry)

        assert result is geometry


class TestQueryFilter:
    def test_stores_parsed_geometry_when_given_str(self):
        query_filter = QueryFilter(geometry="1,2")

        assert query_filter.geometry == {"x": 1.0, "y": 2.0}

    @pytest.mark.parametrize(
        "geometry,in_sr,expected",
        [
            (None, None, None),
            (Point(1, 2), 2876, "esriGeometryPoint"),
            (
                {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1},
                None,
                "esriGeometryEnvelope",
            ),
        ],
        ids=["no_geometry", "shapely", "dict"],
    )
    def test_geometry_type_matches_geometry(self, geometry, in_sr, expected):
        query_filter = QueryFilter(geometry=geometry, in_sr=in_sr)

        assert query_filter.geometry_type == expected

    @pytest.mark.parametrize(
        "geometry,in_sr,spatial_rel",
        [
            (None, None, None),
            (Point(1, 2), 2876, None),
            (Point(1, 2), TRANSPORTATION_WKT, "within"),
            ({"x": 1, "y": 2}, None, None),
            ({"x": 1, "y": 2}, 2876, None),
            ({"x": 1, "y": 2, "spatialReference": {"wkid": 2876}}, None, None),
        ],
        ids=[
            "no_geometry",
            "shapely_with_wkid",
            "shapely_with_wkt",
            "dict_without_sr",
            "dict_with_in_sr",
            "dict_with_embedded_sr",
        ],
    )
    def test_constructs_when_geometry_params_are_valid(
        self, geometry, in_sr, spatial_rel
    ):
        query_filter = QueryFilter(
            geometry=geometry, in_sr=in_sr, spatial_rel=spatial_rel
        )

        assert query_filter.in_sr == in_sr

    @pytest.mark.parametrize(
        "geometry,in_sr,spatial_rel,match",
        [
            (None, 2876, None, "require a geometry"),
            (None, None, "within", "require a geometry"),
            (Point(1, 2), True, None, "must be a WKID"),
            ("not a geometry", None, None, "must be ESRI JSON or simple syntax"),
            ([1, 2], None, None, "got list"),
            (Point(1, 2), None, None, "pass in_sr"),
            (Point(), 2876, None, "must not be empty"),
            (GeometryCollection([Point(0, 0)]), 2876, None, "'GeometryCollection'"),
            ({"x": 1}, None, None, "exactly one of"),
            (
                {"x": 1, "y": 2, "spatialReference": {"wkid": 2876}},
                2876,
                None,
                "either in_sr or a spatialReference",
            ),
            ({"x": 1, "y": 2}, None, "near", "Invalid spatial_rel: near"),
        ],
        ids=[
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
            "unknown_spatial_rel",
        ],
    )
    def test_raises_when_geometry_params_are_invalid(
        self, geometry, in_sr, spatial_rel, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            QueryFilter(geometry=geometry, in_sr=in_sr, spatial_rel=spatial_rel)

    @pytest.mark.parametrize(
        "distance,units",
        [(50, "meters"), (0.5, "miles"), (100, "us_nautical_miles")],
        ids=["int_distance", "float_distance", "multiword_units"],
    )
    def test_constructs_when_buffer_params_are_valid(self, distance, units):
        query_filter = QueryFilter(
            geometry=Point(1, 2), in_sr=2876, distance=distance, units=units
        )

        assert (query_filter.distance, query_filter.units) == (distance, units)

    @pytest.mark.parametrize(
        "geometry,distance,units,match",
        [
            (None, 50, "meters", "require a geometry"),
            (None, None, "meters", "require a geometry"),
            (Point(1, 2), 50, None, "must be given together"),
            (Point(1, 2), None, "meters", "must be given together"),
            (Point(1, 2), 0, "meters", "must be > 0, got 0"),
            (Point(1, 2), -5, "meters", "must be > 0, got -5"),
            (Point(1, 2), float("nan"), "meters", "must be > 0, got nan"),
            (Point(1, 2), True, "meters", "must be a number, got bool"),
            (Point(1, 2), "50", "meters", "must be a number, got str"),
            (Point(1, 2), 50, "yards", "Invalid units: yards"),
        ],
        ids=[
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
    def test_raises_when_buffer_params_are_invalid(
        self, geometry, distance, units, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            QueryFilter(geometry=geometry, in_sr=2876, distance=distance, units=units)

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
    def test_raises_with_simple_name_hint_when_given_esri_name(
        self, geometry, spatial_rel, distance, units, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            QueryFilter(
                geometry=geometry,
                in_sr=2876,
                spatial_rel=spatial_rel,
                distance=distance,
                units=units,
            )

    @pytest.mark.parametrize(
        "relation_param",
        ["T********", "FF*FF****", "0FFFFF212", "212101212"],
        ids=["t_wildcards", "disjoint", "exact_matrix", "all_digits"],
    )
    def test_constructs_when_relation_param_is_de9im_pattern(self, relation_param):
        query_filter = QueryFilter(
            geometry={"x": 1, "y": 2},
            spatial_rel="relation",
            relation_param=relation_param,
        )

        assert query_filter.relation_param == relation_param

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
    def test_raises_when_relation_param_is_not_de9im_pattern(self, relation_param):
        with pytest.raises(
            InvalidParameterError,
            match=r"relation_param must be a 9-character DE-9IM pattern .* got "
            + re.escape(repr(relation_param)),
        ):
            QueryFilter(
                geometry={"x": 1, "y": 2},
                spatial_rel="relation",
                relation_param=relation_param,
            )

    @pytest.mark.parametrize(
        "geometry,spatial_rel,relation_param,match",
        [
            ({"x": 1, "y": 2}, "relation", None, "requires relation_param"),
            (
                {"x": 1, "y": 2},
                None,
                "T********",
                "relation_param has no effect unless spatial_rel='relation'",
            ),
            (
                {"x": 1, "y": 2},
                "within",
                "T********",
                "relation_param has no effect unless spatial_rel='relation'",
            ),
            (None, None, "T********", "require a geometry"),
        ],
        ids=[
            "relation_without_relation_param",
            "relation_param_without_rel",
            "relation_param_with_other_rel",
            "relation_param_without_geometry",
        ],
    )
    def test_raises_when_relation_params_are_unpaired(
        self, geometry, spatial_rel, relation_param, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            QueryFilter(
                geometry=geometry,
                spatial_rel=spatial_rel,
                relation_param=relation_param,
            )
