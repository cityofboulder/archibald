"""Tests for the shared DataFrame helpers in serializers._frames."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.serializers._frames import (
    add_points,
    concat_frames,
    error_frame,
    geometry_spec,
    item_frame,
    join_input,
)
from tests.helpers import ESRI_ROLLBACK_ERROR, make_geo_frame, make_geocode_item


class TestAddPoints:
    def test_adds_a_point_per_item_when_some_have_no_location(self):
        frame = pd.DataFrame({"site": ["a", "b"]}, index=[7, 7])
        items = [make_geocode_item(0, x=1, y=2, crs=2876), make_geocode_item(1)]

        result = add_points(frame, items, name="matched", crs=2876)

        assert result.geometry.name == "matched"
        assert result.geometry.tolist() == [Point(1, 2), None]
        assert list(result.index) == [7, 7]
        assert result.crs == "EPSG:2876"

    def test_keeps_crs_when_there_are_no_items(self):
        result = add_points(pd.DataFrame({"site": []}), [], name="geometry", crs=2876)

        assert result.empty
        assert result.crs == "EPSG:2876"

    def test_raises_when_frame_already_has_the_column(self):
        frame = make_geo_frame(1)

        with pytest.raises(
            InvalidParameterError, match=r"\['geometry'\] already exist"
        ):
            add_points(frame, [make_geocode_item()], name="geometry", crs=2876)


class TestConcatFrames:
    def test_restores_integer_columns_when_missing_from_some_frames(self):
        frames = [
            pd.DataFrame({"oid": [1], "value": [1.5], "count": [3]}),
            pd.DataFrame({"value": [2.5], "count": [4]}),
        ]

        result = concat_frames(frames)

        assert result.dtypes.astype(str).to_dict() == {
            "oid": "Int64",
            "value": "float64",
            "count": "int64",
        }

    def test_returns_geodataframe_when_a_later_frame_is_geo(self):
        frames = [pd.DataFrame({"name": ["x"]}), make_geo_frame(1)]

        result = concat_frames(frames)

        assert isinstance(result, gpd.GeoDataFrame)
        assert result.geometry.isna().tolist() == [True, False]


class TestGeometrySpec:
    def test_returns_none_when_no_frame_is_geo(self):
        frames = [pd.DataFrame({"a": [1]})]

        result = geometry_spec(frames)

        assert result is None

    def test_returns_name_and_crs_when_geo_frames_agree(self):
        frames = [make_geo_frame(1, geometry_name="shape"), pd.DataFrame()]

        result = geometry_spec(frames)

        assert result == ("shape", "EPSG:4326")

    @pytest.mark.parametrize(
        "other, match",
        [
            (make_geo_frame(1, crs="EPSG:3857"), "different CRS"),
            (make_geo_frame(1, geometry_name="shape"), "different geometry columns"),
        ],
        ids=["crs-mismatch", "geometry-name-mismatch"],
    )
    def test_raises_when_geo_frames_disagree(self, other, match):
        frames = [make_geo_frame(1), other]

        with pytest.raises(InvalidParameterError, match=match):
            geometry_spec(frames)


class TestErrorFrame:
    @pytest.mark.parametrize(
        "error, expected",
        [
            (
                ESRI_ROLLBACK_ERROR,
                "Unable to complete operation. Operation rolled back. "
                "Setting of value for SITEGUID failed.",
            ),
            ({"code": 400, "message": "Only a message."}, "Only a message."),
            ({"code": 400, "details": ["First.", "Second."]}, "First. Second."),
            ({"code": 400, "description": "", "message": "Empty."}, "Empty."),
            ({"code": 400, "description": "Only desc."}, "Only desc."),
        ],
        ids=[
            "message-and-details",
            "message-only",
            "details-only",
            "empty-description",
            "description-only",
        ],
    )
    def test_description_is_filled_when_esri_sent_none(self, error, expected):
        frame = error_frame([error])

        assert frame.loc[0, "error_description"] == expected

    def test_description_is_null_when_no_text_is_available(self):
        frame = error_frame([{"code": 400}])

        assert pd.isna(frame.loc[0, "error_description"])


class TestItemFrame:
    def test_orders_fields_then_attributes_then_errors_when_items_have_all(self):
        items = [
            make_geocode_item(0, attributes={"City": "Boulder"}),
            make_geocode_item(1, "failed", error={"code": 500, "description": "Down"}),
        ]

        result = item_frame(items, {"status": "string", "position": "int64"})

        assert list(result.columns) == [
            "status",
            "position",
            "City",
            "error_code",
            "error_description",
            "error_exception",
            "error_outcome_unknown",
            "error_status_url",
        ]
        assert result["status"].tolist() == ["matched", "failed"]
        assert result["error_code"].dropna().tolist() == [500]

    def test_keeps_whole_numbers_when_other_items_lack_the_attribute(self):
        items = [make_geocode_item(0, attributes={"Rank": 20}), make_geocode_item(1)]

        result = item_frame(items, {"position": "int64"})

        assert result["Rank"].dtype == "Int64"

    def test_keeps_fields_and_dtypes_when_there_are_no_items(self):
        result = item_frame([], {"position": "int64", "status": "string"})

        assert result.empty
        assert result["position"].dtype == "int64"
        assert result["status"].dtype == "string"


class TestJoinInput:
    def test_lines_up_rows_by_position_when_items_were_filtered(
        self, input_rows, item_metadata
    ):
        result = join_input(
            input_rows,
            item_metadata,
            include_input=True,
            include_metadata=True,
            metadata_prefix="_m_",
        )

        expected = pd.DataFrame(
            {"site": ["c", "b"], "_m_status": ["failed", "matched"]}, index=[9, 7]
        )
        pd.testing.assert_frame_equal(result, expected)

    def test_returns_only_the_items_rows_when_metadata_left_out(
        self, input_rows, item_metadata
    ):
        result = join_input(
            input_rows,
            item_metadata,
            include_input=True,
            include_metadata=False,
            metadata_prefix="_m_",
        )

        pd.testing.assert_frame_equal(result, input_rows.iloc[[2, 1]])

    def test_returns_metadata_unchanged_when_input_left_out(
        self, input_rows, item_metadata
    ):
        result = join_input(
            input_rows,
            item_metadata,
            include_input=False,
            include_metadata=True,
            metadata_prefix="_m_",
        )

        pd.testing.assert_frame_equal(result, item_metadata)

    @pytest.mark.parametrize(
        "include_metadata", [True, False], ids=["with-metadata", "without-metadata"]
    )
    def test_returns_plain_frame_when_input_is_a_geodataframe(
        self, input_rows, item_metadata, include_metadata
    ):
        geo_rows = gpd.GeoDataFrame(input_rows, geometry=[Point(0, 0)] * 3)

        result = join_input(
            geo_rows,
            item_metadata,
            include_input=True,
            include_metadata=include_metadata,
            metadata_prefix="_m_",
        )

        assert type(result) is pd.DataFrame

    def test_raises_when_both_left_out(self, input_rows, item_metadata):
        with pytest.raises(InvalidParameterError, match="cannot both be False"):
            join_input(
                input_rows,
                item_metadata,
                include_input=False,
                include_metadata=False,
                metadata_prefix="_m_",
            )

    def test_raises_when_input_has_a_prefixed_metadata_column(
        self, input_rows, item_metadata
    ):
        with pytest.raises(InvalidParameterError, match="different metadata_prefix"):
            join_input(
                input_rows.rename(columns={"site": "_m_status"}),
                item_metadata,
                include_input=True,
                include_metadata=True,
                metadata_prefix="_m_",
            )
