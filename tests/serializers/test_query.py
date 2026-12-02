"""Tests for serializers._query."""

from __future__ import annotations

import pytest

from archibald.serializers._query import feature_params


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
