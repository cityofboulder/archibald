"""Tests for serializers._query."""

from __future__ import annotations

import json

import pytest
from shapely.geometry import Polygon

from archibald.operations.query import QueryFilter
from archibald.serializers._query import feature_params, filter_params
from tests.helpers import TRANSPORTATION_WKT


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
