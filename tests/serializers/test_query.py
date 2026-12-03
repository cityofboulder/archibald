"""Tests for serializers._query."""

from __future__ import annotations

import json

import pytest
from shapely.geometry import Polygon

from archibald.operations.query import QueryFilter
from archibald.models import FieldsResult
from archibald.serializers._query import (
    feature_params,
    filter_params,
    group_by_rename_pattern,
    group_by_renames,
    statistics_fields,
    statistics_params,
)
from tests.helpers import TRANSPORTATION_WKT, make_fields_result, make_specs


class TestFeatureParams:
    @pytest.mark.parametrize(
        "return_geometry, out_sr, expected",
        [
            (
                True,
                4326,
                {
                    "outFields": "OBJECTID",
                    "returnGeometry": "true",
                    "outSR": "4326",
                    "f": "geojson",
                },
            ),
            (
                True,
                None,
                {"outFields": "OBJECTID", "returnGeometry": "true", "f": "geojson"},
            ),
            (
                False,
                None,
                {"outFields": "OBJECTID", "returnGeometry": "false"},
            ),
        ],
        ids=["geometry_with_out_sr", "geometry_without_out_sr", "no_geometry"],
    )
    def test_builds_output_params_when_given_geometry_options(
        self, return_geometry, out_sr, expected
    ):
        result = feature_params("OBJECTID", return_geometry, out_sr)

        assert result == expected


class TestFilterParams:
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
    def test_shapely_geometry_sent_as_esri_json_with_embedded_sr(
        self, in_sr, expected_sr_object, expected_in_sr
    ):
        params = filter_params(
            QueryFilter(geometry=Polygon([(0, 0), (1, 0), (1, 1)]), in_sr=in_sr)
        )

        assert json.loads(params["geometry"]) == {
            "rings": [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 0.0]]],
            "spatialReference": expected_sr_object,
        }
        assert params["geometryType"] == "esriGeometryPolygon"
        assert params["inSR"] == expected_in_sr

    @pytest.mark.parametrize(
        "in_sr,expected_in_sr",
        [(None, None), (2876, "2876")],
        ids=["without_in_sr", "with_in_sr"],
    )
    def test_dict_geometry_sent_unchanged(self, in_sr, expected_in_sr):
        geometry = {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}

        params = filter_params(QueryFilter(geometry=geometry, in_sr=in_sr))

        assert params["geometry"] == json.dumps(geometry)
        assert params["geometryType"] == "esriGeometryEnvelope"
        assert params.get("inSR") == expected_in_sr

    def test_sends_only_where_when_no_geometry(self):
        params = filter_params(QueryFilter(where="Status = 1"))

        assert params == {"where": "Status = 1"}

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
            ("touches", "esriSpatialRelTouches"),
            ("within", "esriSpatialRelWithin"),
        ],
        ids=lambda value: value,
    )
    def test_spatial_rel_sent_as_esri_name(self, spatial_rel, expected):
        params = filter_params(
            QueryFilter(geometry={"x": 1, "y": 2}, spatial_rel=spatial_rel)
        )

        assert params["spatialRel"] == expected

    def test_relation_sent_with_relation_param(self):
        params = filter_params(
            QueryFilter(
                geometry={"x": 1, "y": 2},
                spatial_rel="relation",
                relation_param="T********",
            )
        )

        assert params["spatialRel"] == "esriSpatialRelRelation"
        assert params["relationParam"] == "T********"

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
    def test_buffer_sent_with_esri_units(self, units, expected):
        params = filter_params(
            QueryFilter(geometry={"x": 1, "y": 2}, distance=50, units=units)
        )

        assert params["distance"] == 50
        assert params["units"] == expected


class TestGroupByRenamePattern:
    @pytest.mark.parametrize(
        "served,expected",
        [
            ("b_HANDSHAKE", True),
            ("c_HANDSHAKE", True),
            ("B_HANDSHAKE", False),
            ("bb_HANDSHAKE", False),
            ("b_HANDSHAKE2", False),
        ],
        ids=[
            "alias_b",
            "alias_c",
            "uppercase_alias",
            "two_letter_alias",
            "longer_name",
        ],
    )
    def test_matches_only_single_letter_alias_form_when_field_is_qualified(
        self, served, expected
    ):
        pattern = group_by_rename_pattern("UTIL.Area.HANDSHAKE")

        assert pattern is not None
        assert (pattern.fullmatch(served) is not None) is expected

    def test_returns_none_when_field_is_unqualified(self):
        result = group_by_rename_pattern("HANDSHAKE")

        assert result is None


class TestGroupByRenames:
    @pytest.mark.parametrize(
        "served,group_by,expected",
        [
            (["Status", "n"], ["Status"], {}),
            (
                ["b_HANDSHAKE", "n"],
                ["UTIL.Area.HANDSHAKE"],
                {"b_HANDSHAKE": "UTIL.Area.HANDSHAKE"},
            ),
            (
                ["b_OBJECTID", "c_OBJECTID", "n"],
                ["UTIL.Area.OBJECTID", "UTIL.Iface.OBJECTID"],
                {
                    "b_OBJECTID": "UTIL.Area.OBJECTID",
                    "c_OBJECTID": "UTIL.Iface.OBJECTID",
                },
            ),
            (
                ["UTIL.Area.HANDSHAKE", "n"],
                ["UTIL.Area.HANDSHAKE"],
                {},
            ),
            (["x_Status", "n"], ["Status"], {}),
            ([], ["UTIL.Area.HANDSHAKE"], {}),
        ],
        ids=[
            "unqualified_exact",
            "qualified_renamed",
            "same_last_segment_in_order",
            "qualified_exact",
            "unqualified_never_renamed",
            "no_response_fields",
        ],
    )
    def test_maps_served_names_to_requested_when_renamed(
        self, served, group_by, expected
    ):
        result = group_by_renames(make_fields_result(served), group_by)

        assert result == expected


class TestStatisticsFields:
    def test_takes_group_by_fields_from_layer_when_response_lacks_domain(
        self, fields_result_with_domains
    ):
        response = FieldsResult(
            fields=[
                {"name": "Status", "type": "esriFieldTypeInteger"},
                {"name": "n", "type": "esriFieldTypeInteger"},
            ]
        )

        result = statistics_fields(
            response,
            fields_result_with_domains,
            make_specs({"n": ("OBJECTID", "count")}),
            ["Status"],
        )

        assert (
            result.fields[0]
            == fields_result_with_domains.filter(names=["Status"]).fields[0]
        )

    def test_orders_group_by_then_outputs_in_stats_order_when_response_differs(
        self, fields_result
    ):
        response = FieldsResult(
            fields=[
                {"name": "total", "type": "esriFieldTypeDouble"},
                {"name": "n", "type": "esriFieldTypeInteger"},
                {"name": "Status", "type": "esriFieldTypeInteger"},
            ]
        )

        result = statistics_fields(
            response,
            fields_result,
            make_specs({"n": ("OBJECTID", "count"), "total": ("Score", "sum")}),
            ["Status"],
        )

        assert result.names == ["Status", "n", "total"]

    @pytest.mark.parametrize(
        "spec",
        [
            ("EventDate", "min"),
            ("EventDate", "max"),
            ("EventDate", "percentile_discrete", 0.5),
        ],
        ids=["min", "max", "percentile_discrete"],
    )
    def test_types_output_as_source_field_when_statistic_returns_a_value(
        self, fields_result, spec
    ):
        response = FieldsResult(fields=[{"name": "x", "type": "esriFieldTypeDouble"}])

        result = statistics_fields(response, fields_result, make_specs({"x": spec}), [])

        assert result.field_type_map == {"x": "esriFieldTypeDate"}

    def test_keeps_response_type_when_percentile_is_continuous(self, fields_result):
        response = FieldsResult(fields=[{"name": "x", "type": "esriFieldTypeDouble"}])

        result = statistics_fields(
            response,
            fields_result,
            make_specs({"x": ("Status", "percentile_continuous", 0.5)}),
            [],
        )

        assert result.field_type_map == {"x": "esriFieldTypeDouble"}

    @pytest.mark.parametrize(
        "spec,expected_type",
        [
            (("OBJECTID", "count"), "esriFieldTypeInteger"),
            (("Score", "avg"), "esriFieldTypeDouble"),
            (("Name", "max"), "esriFieldTypeString"),
            (("Status", "percentile_continuous", 0.5), "esriFieldTypeDouble"),
            (("Name", "percentile_discrete", 0.5), "esriFieldTypeString"),
        ],
        ids=[
            "count",
            "avg",
            "max_takes_source_type",
            "percentile_continuous",
            "percentile_discrete_takes_source_type",
        ],
    )
    def test_synthesizes_output_fields_when_response_has_none(
        self, fields_result, spec, expected_type
    ):
        result = statistics_fields(
            FieldsResult(fields=[]), fields_result, make_specs({"x": spec}), ["Status"]
        )

        assert result.field_type_map == {
            "Status": "esriFieldTypeInteger",
            "x": expected_type,
        }


class TestStatisticsParams:
    @pytest.mark.parametrize(
        "group_by,having,expected_extra",
        [
            ([], None, {}),
            (
                ["Status", "Name"],
                None,
                {
                    "groupByFieldsForStatistics": "Status,Name",
                    "orderByFields": "Status,Name",
                },
            ),
            (
                ["Status"],
                "COUNT(OBJECTID) > 1",
                {
                    "groupByFieldsForStatistics": "Status",
                    "orderByFields": "Status",
                    "having": "COUNT(OBJECTID) > 1",
                    "havingClause": "COUNT(OBJECTID) > 1",
                },
            ),
        ],
        ids=["ungrouped", "grouped", "grouped_with_having"],
    )
    def test_builds_group_and_having_params_when_given(
        self, group_by, having, expected_extra
    ):
        result = statistics_params(
            make_specs({"n": ("OBJECTID", "count")}), group_by, having
        )

        assert {k: v for k, v in result.items() if k != "outStatistics"} == (
            expected_extra
        )

    def test_serializes_out_statistics_in_stats_order_when_several_given(self):
        specs = make_specs({"total": ("Score", "sum"), "n": ("OBJECTID", "count")})

        result = statistics_params(specs, [], None)

        assert json.loads(result["outStatistics"]) == [
            {
                "statisticType": "sum",
                "onStatisticField": "Score",
                "outStatisticFieldName": "total",
            },
            {
                "statisticType": "count",
                "onStatisticField": "OBJECTID",
                "outStatisticFieldName": "n",
            },
        ]

    @pytest.mark.parametrize(
        "spec,expected_type,expected_order",
        [
            (("Score", "percentile_continuous", 0.9), "percentile_cont", "ASC"),
            (("Score", "percentile_discrete", 0.9, "desc"), "percentile_disc", "DESC"),
        ],
        ids=["continuous_asc", "discrete_desc"],
    )
    def test_serializes_percentile_with_esri_name_and_parameters_when_given(
        self, spec, expected_type, expected_order
    ):
        result = statistics_params(make_specs({"p": spec}), [], None)

        assert json.loads(result["outStatistics"]) == [
            {
                "statisticType": expected_type,
                "onStatisticField": "Score",
                "outStatisticFieldName": "p",
                "statisticParameters": {"value": 0.9, "orderBy": expected_order},
            }
        ]
