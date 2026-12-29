"""Tests for models.reverse_geocode_result."""

import json
from dataclasses import asdict, replace

import geopandas as gpd
import pandas as pd
import pytest
from pydantic import TypeAdapter
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.models.reverse_geocode_result import ReverseGeocodeResult
from tests.helpers import make_reverse_item


class TestHasFailures:
    @pytest.mark.parametrize(
        "status, expected",
        [
            ("matched", False),
            ("unmatched", False),
            ("screened", False),
            ("failed", True),
        ],
        ids=["matched", "unmatched", "screened", "failed"],
    )
    def test_counts_only_failed_items_when_read(
        self, reverse_geocode_result, status, expected
    ):
        geocoded = replace(
            reverse_geocode_result, items=(make_reverse_item(0, status),)
        )

        result = geocoded.has_failures

        assert result is expected


class TestFilter:
    @pytest.mark.parametrize(
        "criteria, positions",
        [
            ({}, [0, 1, 2, 3]),
            ({"statuses": "unmatched"}, [1]),
            ({"statuses": ["failed", "screened"]}, [2, 3]),
            ({"address_type": "PointAddress"}, [0]),
            ({"city": ["Boulder", None]}, [0]),
            ({"statuses": "failed", "city": "Boulder"}, []),
        ],
        ids=[
            "no-criteria",
            "one-status",
            "statuses",
            "address-type",
            "attribute-skips-unmatched",
            "status-and-attribute",
        ],
    )
    def test_keeps_matching_items_in_order_when_filtered(
        self, reverse_geocode_result, criteria, positions
    ):
        result = reverse_geocode_result.filter(**criteria)

        assert [item.position for item in result.items] == positions

    def test_accepts_any_attribute_when_no_address_was_found(
        self, reverse_geocode_result
    ):
        missed = reverse_geocode_result.filter(statuses="unmatched")

        result = missed.filter(city="Boulder")

        assert result.items == ()

    @pytest.mark.parametrize(
        "criteria, message",
        [
            ({"statuses": "tied"}, "Invalid statuses: tied"),
            ({"cty": "Boulder"}, "No match has the attribute"),
        ],
        ids=["status", "attribute"],
    )
    def test_raises_when_criterion_is_invalid(
        self, reverse_geocode_result, criteria, message
    ):
        with pytest.raises(InvalidParameterError, match=message):
            reverse_geocode_result.filter(**criteria)


class TestToFrame:
    def test_puts_prefixed_metadata_beside_input_rows_when_called(
        self, reverse_geocode_result
    ):
        result = reverse_geocode_result.to_frame(metadata_prefix="_r_")

        assert list(result.index) == [7, 7, 8, 9]
        assert list(result.columns) == [
            "parcel",
            "geometry",
            "_r_status",
            "_r_address",
            "_r_x",
            "_r_y",
            "_r_crs",
            "_r_Addr_type",
            "_r_City",
            "_r_error_code",
            "_r_error_description",
            "_r_error_exception",
            "_r_error_outcome_unknown",
            "_r_error_status_url",
        ]

    def test_returns_metadata_alone_when_input_left_out(self, reverse_geocode_result):
        result = reverse_geocode_result.to_frame(include_input=False)

        assert result["position"].tolist() == [0, 1, 2, 3]
        assert result["status"].dtype == pd.CategoricalDtype(
            ["matched", "unmatched", "screened", "failed"]
        )

    def test_failed_rows_keep_crs_when_rebuilt_as_a_geodataframe(
        self, reverse_geocode_result
    ):
        failed = reverse_geocode_result.filter(statuses="failed")

        rows = failed.to_frame(include_metadata=False)
        result = gpd.GeoDataFrame(rows, geometry="geometry")

        assert list(result.columns) == ["parcel", "geometry"]
        assert result.geometry.tolist() == [Point(5, 6)]
        assert result.crs == "EPSG:4326"


class TestToGeodataframe:
    def test_keeps_input_points_apart_from_address_points_when_beside_input(
        self, reverse_geocode_result
    ):
        result = reverse_geocode_result.to_geodataframe()

        assert result.geometry.name == "_geocode_geometry"
        assert result.geometry.tolist() == [Point(10, 20), None, None, None]
        assert result.crs == "EPSG:2876"
        assert result["geometry"].tolist()[0] == Point(1, 2)

    def test_names_points_geometry_when_input_left_out(self, reverse_geocode_result):
        result = reverse_geocode_result.to_geodataframe(include_input=False)

        assert result.geometry.name == "geometry"
        assert result.geometry.tolist()[0] == Point(10, 20)


class TestJson:
    def test_leaves_input_rows_out_when_dumped_to_json(self, reverse_geocode_result):
        adapter = TypeAdapter(ReverseGeocodeResult)

        result = json.loads(adapter.dump_json(reverse_geocode_result))

        assert result == {
            "items": [asdict(item) for item in reverse_geocode_result.items],
            "crs": 2876,
        }

    def test_schema_leaves_input_rows_out_when_generated(self):
        result = TypeAdapter(ReverseGeocodeResult).json_schema(mode="serialization")

        assert list(result["properties"]) == ["items", "crs"]
