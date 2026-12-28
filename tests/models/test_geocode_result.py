"""Tests for GeocodeResult."""

import json
from dataclasses import asdict, replace

import geopandas as gpd
import pandas as pd
import pytest
from pydantic import TypeAdapter
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.models.geocode_result import GeocodeResult
from tests.helpers import make_geocode_item


class TestHasFailures:
    @pytest.mark.parametrize(
        "status, expected",
        [
            ("matched", False),
            ("tied", False),
            ("low_score", False),
            ("unmatched", False),
            ("screened", False),
            ("failed", True),
        ],
        ids=["matched", "tied", "low-score", "unmatched", "screened", "failed"],
    )
    def test_counts_only_failed_items_when_read(self, geocode_result, status, expected):
        result = replace(geocode_result, items=(make_geocode_item(status=status),))

        assert result.has_failures is expected


class TestFilter:
    @pytest.mark.parametrize(
        "criteria, expected",
        [
            ({}, [0, 1, 2, 3, 4, 5]),
            ({"statuses": "failed"}, [5]),
            ({"statuses": ["matched", "tied"]}, [0, 1]),
            ({"min_score": 90}, [0, 1]),
            ({"max_score": 90}, [1, 2]),
            ({"screen_rules": "po_box"}, [4]),
            ({"screen_rules": ["empty", "numeric_only"]}, []),
            ({"address_type": "PointAddress"}, [0]),
            ({"city": "Denver"}, [1, 2]),
            ({"city": "Denver", "min_score": 80}, [1]),
        ],
        ids=[
            "no-criteria",
            "one-status",
            "several-statuses",
            "min-score",
            "max-score",
            "screen-rule",
            "unused-screen-rules",
            "address-type",
            "attribute",
            "all-must-match",
        ],
    )
    def test_keeps_matching_items_in_order_when_filtered(
        self, geocode_result_of_each_status, criteria, expected
    ):
        result = geocode_result_of_each_status.filter(**criteria)

        assert [item.position for item in result.items] == expected

    def test_keeps_input_rows_lined_up_when_filtered(
        self, geocode_result_of_each_status
    ):
        result = geocode_result_of_each_status.filter(statuses=["tied", "failed"])

        assert result.to_frame(include_metadata=False)["site"].tolist() == ["b", "f"]

    def test_keeps_nothing_when_locator_answered_for_no_address(
        self, geocode_result_of_each_status
    ):
        unanswered = geocode_result_of_each_status.filter(
            statuses=["screened", "failed"]
        )

        result = unanswered.filter(city="Boulder")

        assert result.items == ()

    @pytest.mark.parametrize(
        "criteria, message",
        [
            ({"statuses": "succeeded"}, "Invalid statuses: succeeded"),
            ({"screen_rules": "pobox"}, "Invalid screen_rules: pobox"),
        ],
        ids=["status", "screen-rule"],
    )
    def test_raises_when_literal_value_is_invalid(
        self, geocode_result_of_each_status, criteria, message
    ):
        with pytest.raises(InvalidParameterError, match=message):
            geocode_result_of_each_status.filter(**criteria)


class TestToFrame:
    def test_puts_prefixed_metadata_beside_input_rows_when_called(self, geocode_result):
        result = geocode_result.to_frame()

        assert list(result.index) == [7, 7, 9]
        assert list(result.columns) == [
            "site",
            "_geocode_status",
            "_geocode_screen_rule",
            "_geocode_screen_reason",
            "_geocode_address",
            "_geocode_score",
            "_geocode_x",
            "_geocode_y",
            "_geocode_crs",
            "_geocode_City",
            "_geocode_Rank",
            "_geocode_error_code",
            "_geocode_error_description",
            "_geocode_error_exception",
            "_geocode_error_outcome_unknown",
            "_geocode_error_status_url",
        ]
        assert result["site"].tolist() == ["1777 Broadway", "", "1739 Broadway"]
        assert result["_geocode_status"].tolist() == ["matched", "screened", "failed"]

    def test_returns_unprefixed_metadata_with_position_when_input_left_out(
        self, geocode_result
    ):
        result = geocode_result.to_frame(include_input=False)

        assert "site" not in result.columns
        assert result["position"].tolist() == [0, 1, 2]
        assert result["screen_rule"].dropna().tolist() == ["empty"]
        assert result["error_exception"].dropna().tolist() == ["ReadTimeout"]

    def test_returns_only_input_rows_when_metadata_left_out(self, geocode_result):
        result = geocode_result.to_frame(include_metadata=False)

        pd.testing.assert_frame_equal(result, geocode_result._input)

    def test_keeps_whole_numbers_when_other_rows_have_none(self, geocode_result):
        result = geocode_result.to_frame(include_input=False)

        assert result["Rank"].dtype == "Int64"
        assert result["crs"].tolist() == [4326, None, None]

    def test_returns_plain_frame_when_input_is_a_geodataframe(self, geocode_result):
        frame = gpd.GeoDataFrame(
            geocode_result._input, geometry=[Point(0, 0)] * 3, crs=2876
        )

        result = replace(geocode_result, _input=frame).to_frame()

        assert type(result) is pd.DataFrame

    def test_returns_no_rows_when_there_are_no_items(self, geocode_result):
        empty = replace(geocode_result, items=())

        result = empty.to_frame()

        assert result.empty
        assert "_geocode_status" in result.columns

    def test_raises_when_input_and_metadata_both_left_out(self, geocode_result):
        with pytest.raises(InvalidParameterError, match="cannot both be False"):
            geocode_result.to_frame(include_input=False, include_metadata=False)

    def test_raises_when_input_has_a_metadata_column(self, geocode_result):
        geocoded = replace(geocode_result, _input=geocode_result.to_frame())

        with pytest.raises(InvalidParameterError, match="different metadata_prefix"):
            geocoded.to_frame()


class TestToGeodataframe:
    @pytest.mark.parametrize(
        "include_input, name, index",
        [(True, "_geocode_geometry", [7, 7, 9]), (False, "geometry", [0, 1, 2])],
        ids=["beside-input", "without-input"],
    )
    def test_adds_matched_points_in_crs_when_called(
        self, geocode_result, include_input, name, index
    ):
        result = geocode_result.to_geodataframe(include_input=include_input)

        assert result.geometry.name == name
        assert result.crs.to_epsg() == 4326
        assert result.geometry.tolist() == [Point(-105.28, 40.02), None, None]
        assert list(result.index) == index

    def test_keeps_input_geometry_apart_when_input_is_a_geodataframe(
        self, geocode_result
    ):
        frame = gpd.GeoDataFrame(
            geocode_result._input, geometry=[Point(5, 5)] * 3, crs=2876
        )

        result = replace(geocode_result, _input=frame).to_geodataframe()

        assert result["geometry"].tolist() == [Point(5, 5)] * 3
        assert result.geometry.tolist() == [Point(-105.28, 40.02), None, None]

    def test_keeps_crs_when_there_are_no_items(self, geocode_result):
        result = replace(geocode_result, items=()).to_geodataframe()

        assert result.empty
        assert result.crs.to_epsg() == 4326


class TestJson:
    def test_leaves_input_rows_out_when_dumped_to_json(self, geocode_result):
        result = json.loads(TypeAdapter(GeocodeResult).dump_json(geocode_result))

        assert result == {
            "items": [asdict(item) for item in geocode_result.items],
            "crs": 4326,
        }

    def test_output_schema_leaves_input_rows_out_when_generated(self):
        result = TypeAdapter(GeocodeResult).json_schema(mode="serialization")

        assert list(result["properties"]) == ["items", "crs"]
