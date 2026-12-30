"""Tests for operations.geocode._params."""

import json
import math
import re
from typing import Literal

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString, Point, Polygon, box

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import (
    CandidatesParams,
    GeocodeParams,
    ReverseGeocodeParams,
    SuggestParams,
)
from archibald.operations.geocode._params import (
    _read_point,
    _validate_count,
    _validate_simple_names,
)
from tests.helpers import TRANSPORTATION_WKT


class TestCategory:
    @pytest.mark.parametrize(
        "category,expected",
        [
            ("Address", ("Address",)),
            (["Address", "Postal"], ("Address", "Postal")),
            (" Address ", ("Address",)),
            (None, None),
        ],
        ids=["one", "several", "padded", "none"],
    )
    def test_becomes_a_tuple_when_given(self, search_params, category, expected):
        params = search_params(category=category)

        assert params.category == expected

    @pytest.mark.parametrize(
        "category",
        [[], "", ["Address", " "]],
        ids=["empty_list", "empty_str", "one_blank"],
    )
    def test_raises_invalid_parameter_error_when_empty_or_blank(
        self, search_params, category
    ):
        with pytest.raises(
            InvalidParameterError, match="category must be one or more names"
        ):
            search_params(category=category)


class TestGeometries:
    @pytest.mark.parametrize(
        "location",
        [Point(-105.28, 40.02), {"x": -105.28, "y": 40.02}, "-105.28,40.02"],
        ids=["shapely", "dict", "str"],
    )
    def test_location_becomes_esri_point_when_in_sr_given(
        self, search_params, location
    ):
        params = search_params(location=location, in_sr=4326)

        assert params.location == {
            "x": -105.28,
            "y": 40.02,
            "spatialReference": {"wkid": 4326},
        }

    @pytest.mark.parametrize(
        "search_extent",
        [
            box(-105.3, 39.9, -105.2, 40.1),
            Polygon([(-105.3, 39.9), (-105.2, 39.9), (-105.25, 40.1)]),
            LineString([(-105.3, 39.9), (-105.2, 40.1)]),
            {"xmin": -105.3, "ymin": 39.9, "xmax": -105.2, "ymax": 40.1},
            "-105.3,39.9,-105.2,40.1",
        ],
        ids=["box", "triangle", "diagonal_line", "dict", "str"],
    )
    def test_search_extent_becomes_bounding_box_when_in_sr_given(
        self, search_params, search_extent
    ):
        params = search_params(search_extent=search_extent, in_sr=4326)

        assert params.search_extent == {
            "xmin": -105.3,
            "ymin": 39.9,
            "xmax": -105.2,
            "ymax": 40.1,
            "spatialReference": {"wkid": 4326},
        }

    @pytest.mark.parametrize(
        "spatial_reference",
        [{"wkid": 2876}, {"wkt": TRANSPORTATION_WKT}],
        ids=["wkid", "wkt"],
    )
    def test_keeps_own_spatial_reference_when_in_sr_is_for_the_other_geometry(
        self, search_params, spatial_reference
    ):
        params = search_params(
            location={
                "x": 3066000.0,
                "y": 1246000.0,
                "spatialReference": spatial_reference,
            },
            search_extent=box(-105.3, 39.9, -105.2, 40.1),
            in_sr=4326,
        )

        assert isinstance(params.location, dict)
        assert isinstance(params.search_extent, dict)
        assert params.location["spatialReference"] == spatial_reference
        assert params.search_extent["spatialReference"] == {"wkid": 4326}

    @pytest.mark.parametrize(
        "arguments,message",
        [
            (
                {"location": box(0, 0, 1, 1), "in_sr": 4326},
                "location must be a point, got a Polygon.",
            ),
            ({"location": Point(), "in_sr": 4326}, "location must not be empty."),
            (
                {"location": "Boulder", "in_sr": 4326},
                "location must be a shapely geometry or ESRI JSON, got 'Boulder'.",
            ),
            (
                {"location": {"lon": -105.28, "lat": 40.02}, "in_sr": 4326},
                "Invalid location:",
            ),
            (
                {"location": {"x": 1.0, "y": 2.0, "spatialReference": 4326}},
                "Invalid location: spatialReference must be a dict",
            ),
            (
                {"search_extent": Point(-105.28, 40.02), "in_sr": 4326},
                "search_extent must cover an area; the bounding box of this Point",
            ),
            (
                {"search_extent": Polygon(), "in_sr": 4326},
                "search_extent must not be empty.",
            ),
        ],
        ids=[
            "location_polygon",
            "location_empty",
            "location_place_name",
            "location_unknown_keys",
            "location_bare_wkid",
            "extent_point",
            "extent_empty",
        ],
    )
    def test_raises_invalid_parameter_error_when_geometry_is_unusable(
        self, search_params, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            search_params(**arguments)


class TestInSr:
    @pytest.mark.parametrize(
        "arguments,message",
        [
            (
                {"location": Point(-105.28, 40.02)},
                "location has no spatial reference; pass in_sr.",
            ),
            (
                {"search_extent": "-105.3,39.9,-105.2,40.1"},
                "search_extent has no spatial reference; pass in_sr.",
            ),
            ({"in_sr": 4326}, "in_sr has no effect"),
            (
                {
                    "location": {
                        "x": -105.28,
                        "y": 40.02,
                        "spatialReference": {"wkid": 4326},
                    },
                    "in_sr": 4326,
                },
                "in_sr has no effect",
            ),
            ({"location": Point(-105.28, 40.02), "in_sr": ""}, "WKID"),
        ],
        ids=[
            "missing_for_location",
            "missing_for_extent",
            "no_geometry",
            "geometry_has_its_own",
            "empty_str",
        ],
    )
    def test_raises_invalid_parameter_error_when_missing_unneeded_or_invalid(
        self, search_params, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            search_params(**arguments)


class TestReadPoint:
    @pytest.mark.parametrize(
        "value, expected",
        [
            (Point(1, 2), (Point(1, 2), None)),
            ("1,2", (Point(1, 2), None)),
            ({"x": 1, "y": 2}, (Point(1, 2), None)),
            (
                {"x": 1, "y": 2, "spatialReference": {"wkid": 2876}},
                (Point(1, 2), 2876),
            ),
            (
                '{"x": 1, "y": 2, "spatialReference": {"wkid": 2876}}',
                (Point(1, 2), 2876),
            ),
        ],
        ids=["shapely", "xy-str", "dict", "dict-with-sr", "json-str"],
    )
    def test_returns_point_and_its_sr_when_value_is_a_point(self, value, expected):
        result = _read_point("point", value)

        assert result == expected

    def test_keeps_z_when_point_has_one(self):
        point, _ = _read_point("point", Point(1, 2, 3))

        assert point is not None
        assert point.z == 3

    @pytest.mark.parametrize(
        "value",
        [
            None,
            math.nan,
            pd.NA,
            " ",
            Point(),
            Point(math.nan, math.nan),
            {"x": "NaN", "y": "NaN"},
        ],
        ids=["none", "nan", "pd-na", "blank", "empty", "nan-coords", "esri-nan"],
    )
    def test_returns_no_point_when_value_is_missing(self, value):
        point, _ = _read_point("point", value)

        assert point is None

    @pytest.mark.parametrize(
        "value, message",
        [
            (box(0, 0, 1, 1), "The point must be a point, got a Polygon"),
            ("-105.3,39.9,-105.2,40.1", "The point must be a point, got a Polygon"),
            ("1777 Broadway", "point must be a shapely geometry or ESRI JSON"),
            (-105.2, "point must be a shapely geometry or ESRI JSON"),
            ({"lon": 1, "lat": 2}, "Invalid point: Expected an ESRI JSON geometry"),
        ],
        ids=["polygon", "extent-str", "address", "number", "other-dict"],
    )
    def test_raises_when_value_is_not_a_point(self, value, message):
        with pytest.raises(InvalidParameterError, match=message):
            _read_point("point", value)


class TestValidateCount:
    @pytest.mark.parametrize(
        "value",
        [0, -1, 5.0, "5", True],
        ids=["zero", "negative", "float", "str", "bool"],
    )
    def test_raises_invalid_parameter_error_when_not_a_positive_int(self, value):
        with pytest.raises(
            InvalidParameterError, match="max_things must be an int of 1 or more"
        ):
            _validate_count("max_things", value)


class TestValidateSimpleNames:
    @pytest.mark.parametrize(
        "values, message",
        [
            ("postalCity", "did you mean 'postal_city' instead of 'postalCity'?"),
            (["localCity"], "did you mean 'local_city' instead of 'localCity'?"),
            ("matched_city", "Invalid labels: matched_city."),
            ("matchedCity", "Invalid labels: matchedCity."),
        ],
        ids=["esri-name", "esri-name-in-list", "not-allowed", "esri-name-not-allowed"],
    )
    def test_raises_invalid_parameter_error_when_not_an_allowed_simple_name(
        self, values, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            _validate_simple_names(
                "labels", values, Literal["local_city", "postal_city"]
            )


class TestCandidatesParams:
    @pytest.mark.parametrize(
        "arguments, name, expected",
        [
            ({"address": " 1777  Broadway "}, "address", "1777 Broadway"),
            ({"address": {"Postal": 80302.0}}, "address", {"Postal": "80302"}),
            ({"out_fields": "Addr_type, City"}, "out_fields", ("Addr_type", "City")),
            ({"out_fields": ["Addr_type"]}, "out_fields", ("Addr_type",)),
            ({"out_fields": "*"}, "out_fields", None),
            ({"out_sr": 2876}, "out_sr", "2876"),
            (
                {"out_sr": TRANSPORTATION_WKT},
                "out_sr",
                json.dumps({"wkt": TRANSPORTATION_WKT}),
            ),
            (
                {"preferred_label_values": "postal_city"},
                "preferred_label_values",
                ("postal_city",),
            ),
            (
                {"preferred_label_values": ["postal_city", "matched_street"]},
                "preferred_label_values",
                ("postal_city", "matched_street"),
            ),
            ({}, "screen", frozenset({"empty"})),
            ({"screen": None}, "screen", frozenset()),
        ],
        ids=[
            "address-line",
            "address-fields",
            "fields-str",
            "fields-list",
            "fields-star",
            "wkid",
            "wkt",
            "one-label",
            "city-and-street-label",
            "default-screen",
            "no-screen",
        ],
    )
    def test_normalizes_option_when_given(self, arguments, name, expected):
        params = CandidatesParams(**{"address": "Broadway"} | arguments)

        assert getattr(params, name) == expected

    @pytest.mark.parametrize(
        "arguments, message",
        [
            ({"address": 1777}, "address must be a str or a mapping"),
            ({"magic_key": " "}, "magic_key must be a str that isn't blank"),
            (
                {"address": {"City": "Boulder"}, "magic_key": "key-1"},
                "magic_key needs a one-line address",
            ),
            ({"max_locations": 0}, "max_locations must be an int of 1 or more"),
            ({"min_score": -1}, "min_score must be a number from 0 to 100"),
            ({"min_score": 100.5}, "min_score must be a number from 0 to 100"),
            ({"min_score": float("nan")}, "min_score must be a number from 0 to 100"),
            ({"min_score": "90"}, "min_score must be a number from 0 to 100"),
            ({"out_sr": ""}, "must be a WKID"),
            ({"location_type": "roof"}, "Invalid location_type: roof."),
            ({"for_storage": "false"}, "for_storage must be True or False"),
            ({"screen": ["pobox"]}, "Invalid screen: pobox."),
            (
                {"preferred_label_values": "matchedCity"},
                "preferred_label_values takes simple names",
            ),
            (
                {"preferred_label_values": ["local_city", "postal_city"]},
                "takes one city name, got 'local_city', 'postal_city'.",
            ),
            (
                {"preferred_label_values": ["matched_street", "primary_street"]},
                "takes one street name, got 'matched_street', 'primary_street'.",
            ),
        ],
        ids=[
            "address-type",
            "blank-key",
            "key-with-fields",
            "max-locations",
            "score-low",
            "score-high",
            "score-nan",
            "score-str",
            "blank-out-sr",
            "location-type",
            "for-storage-str",
            "screen",
            "esri-label",
            "two-cities",
            "two-streets",
        ],
    )
    def test_raises_invalid_parameter_error_when_option_invalid(
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            CandidatesParams(**{"address": "Broadway"} | arguments)


class TestGeocodeParamsOptions:
    @pytest.mark.parametrize(
        "arguments, name, expected",
        [
            ({"out_fields": "Addr_type, City"}, "out_fields", ("Addr_type", "City")),
            ({"out_sr": 2876}, "out_sr", "2876"),
            (
                {"search_extent": "-105.3,39.9,-105.2,40.1", "in_sr": 4326},
                "search_extent",
                {
                    "xmin": -105.3,
                    "ymin": 39.9,
                    "xmax": -105.2,
                    "ymax": 40.1,
                    "spatialReference": {"wkid": 4326},
                },
            ),
            ({"category": " Address "}, "category", ("Address",)),
            (
                {"preferred_label_values": "postal_city"},
                "preferred_label_values",
                ("postal_city",),
            ),
            ({}, "screen", frozenset({"empty"})),
            ({"screen": None}, "screen", frozenset()),
        ],
        ids=[
            "out-fields",
            "out-sr",
            "extent",
            "category",
            "label",
            "default-screen",
            "no-screen",
        ],
    )
    def test_normalizes_option_when_given(self, arguments, name, expected):
        params = GeocodeParams(addresses=["Broadway"], **arguments)

        assert getattr(params, name) == expected

    @pytest.mark.parametrize(
        "arguments, message",
        [
            ({"batch_size": 0}, "batch_size must be an int of 1 or more"),
            ({"min_score": 101}, "min_score must be a number from 0 to 100"),
            ({"out_sr": ""}, "must be a WKID"),
            (
                {"search_extent": "-105.3,39.9,-105.2,40.1"},
                "search_extent has no spatial reference; pass in_sr.",
            ),
            (
                {"in_sr": 4326},
                "in_sr has no effect: it needs a search_extent that doesn't carry",
            ),
            ({"category": ""}, "category must be one or more names"),
            ({"location_type": "roof"}, "Invalid location_type: roof."),
            (
                {"preferred_label_values": "postalCity"},
                "preferred_label_values takes simple names",
            ),
            ({"screen": ["pobox"]}, "Invalid screen: pobox."),
        ],
        ids=[
            "batch-size",
            "min-score",
            "blank-out-sr",
            "extent-without-in-sr",
            "in-sr-without-extent",
            "category",
            "location-type",
            "esri-label",
            "screen",
        ],
    )
    def test_raises_invalid_parameter_error_when_argument_invalid(
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            GeocodeParams(**{"addresses": ["Broadway"]} | arguments)


class TestGeocodeParamsReadColumns:
    @pytest.mark.parametrize(
        "columns, expected",
        [
            ({"address_column": "site"}, ["1777 Broadway", "", "1739 Broadway"]),
            (
                {"field_map": {"street": "Address", "zip": " Postal "}},
                [
                    {"Address": "1777 Broadway", "Postal": "80302"},
                    {},
                    {"Address": "1739 Broadway", "Postal": "80302"},
                ],
            ),
        ],
        ids=["address-column", "field-map"],
    )
    def test_reads_chosen_columns_when_input_is_a_dataframe(
        self, address_frame, columns, expected
    ):
        result = GeocodeParams(addresses=address_frame, **columns).normalized

        assert result == expected

    @pytest.mark.parametrize(
        "columns",
        [{"address_column": "site"}, {"field_map": {"street": "Address"}}],
        ids=["address-column", "field-map"],
    )
    def test_returns_nothing_when_dataframe_has_no_rows(self, address_frame, columns):
        result = GeocodeParams(addresses=address_frame.iloc[:0], **columns).normalized

        assert result == []

    @pytest.mark.parametrize(
        "columns, message",
        [
            ({}, "needs either address_column .* or field_map"),
            (
                {"address_column": "site", "field_map": {"street": "Address"}},
                "needs either address_column .* or field_map",
            ),
            ({"address_column": "adress"}, r"\['adress'\] are not in the DataFrame"),
            (
                {"field_map": {"Address": "street"}},
                r"\['Address'\] are not in the DataFrame",
            ),
            ({"field_map": {}}, "must map one or more columns"),
            ({"field_map": {"street": None}}, "must map one or more columns"),
            (
                {"field_map": {"site": "Address", "street": "address"}},
                "more than one column to the same field",
            ),
        ],
        ids=[
            "neither",
            "both",
            "unknown-address-column",
            "reversed-field-map",
            "empty-field-map",
            "field-map-to-none",
            "two-columns-to-one-field",
        ],
    )
    def test_raises_when_dataframe_columns_are_not_usable(
        self, address_frame, columns, message
    ):
        with pytest.raises(InvalidParameterError, match=message):
            GeocodeParams(addresses=address_frame, **columns)

    def test_raises_when_chosen_column_is_repeated(self, address_frame):
        repeated = pd.concat([address_frame, address_frame["site"]], axis=1)

        with pytest.raises(InvalidParameterError, match="more than once"):
            GeocodeParams(addresses=repeated, address_column="site")


class TestGeocodeParamsResolveAddresses:
    @pytest.mark.parametrize(
        "addresses, expected",
        [
            ([" 1777  Broadway ", "1739 Broadway"], ["1777 Broadway", "1739 Broadway"]),
            (
                [{"Address": "1777 Broadway", "Postal": 80302}],
                [{"Address": "1777 Broadway", "Postal": "80302"}],
            ),
            (
                [{"Address": "1777 Broadway"}, None],
                [{"Address": "1777 Broadway"}, ""],
            ),
            (
                ["1777 Broadway", None, float("nan"), pd.NA],
                ["1777 Broadway", "", "", ""],
            ),
            ([], []),
        ],
        ids=["one-line", "mappings", "mapping-and-missing", "missing", "empty"],
    )
    def test_normalizes_each_address_when_input_is_a_list(self, addresses, expected):
        result = GeocodeParams(addresses=addresses).normalized

        assert result == expected

    def test_normalizes_each_address_when_input_is_a_series(self, address_frame):
        result = GeocodeParams(addresses=address_frame["site"]).normalized

        assert result == ["1777 Broadway", "", "1739 Broadway"]

    @pytest.mark.parametrize(
        "addresses, message",
        [
            (["1777 Broadway", 1739], "position 1: address must be a str or a mapping"),
            (
                pd.Series(["1777 Broadway", 1739], index=[7, 7]),
                "position 1: address must be a str or a mapping",
            ),
            (
                [{"City": "Boulder"}, {"City": True}],
                "position 1: Address field 'City' must be a str or a number",
            ),
        ],
        ids=[
            "number-in-list",
            "number-in-series",
            "bad-field-value",
        ],
    )
    def test_raises_with_position_when_address_is_not_usable(self, addresses, message):
        with pytest.raises(InvalidParameterError, match=message):
            GeocodeParams(addresses=addresses)


class TestGeocodeParamsResolveRows:
    @pytest.mark.parametrize(
        "addresses, expected",
        [
            (
                [" 1777  Broadway ", None],
                pd.DataFrame({"address": [" 1777  Broadway ", None]}),
            ),
            (
                [{"Address": "1777 Broadway", "Postal": "80302"}, {"Address": "PO"}],
                pd.DataFrame(
                    {"Address": ["1777 Broadway", "PO"], "Postal": ["80302", None]}
                ),
            ),
            (
                [{"Address": "1777 Broadway"}, None],
                pd.DataFrame({"Address": ["1777 Broadway", None]}),
            ),
        ],
        ids=["one-line", "mappings", "mapping-and-missing"],
    )
    def test_frame_has_a_row_per_address_when_input_is_a_list(
        self, addresses, expected
    ):
        result = GeocodeParams(addresses=addresses).frame

        pd.testing.assert_frame_equal(result, expected)

    @pytest.mark.parametrize(
        "addresses", [[], [None, None]], ids=["empty", "all-missing"]
    )
    def test_frame_keeps_address_column_when_list_has_no_addresses(self, addresses):
        result = GeocodeParams(addresses=addresses).frame

        assert list(result.columns) == ["address"]
        assert len(result) == len(addresses)

    @pytest.mark.parametrize(
        "name, column", [("site", "site"), (None, "address")], ids=["named", "unnamed"]
    )
    def test_frame_keeps_index_and_name_when_input_is_a_series(
        self, address_frame, name, column
    ):
        series = address_frame["site"].rename(name)

        result = GeocodeParams(addresses=series).frame

        pd.testing.assert_series_equal(result[column], series, check_names=False)
        assert list(result.columns) == [column]

    def test_frame_has_same_rows_when_input_is_a_dataframe(self, address_frame):
        result = GeocodeParams(addresses=address_frame, address_column="site").frame

        pd.testing.assert_frame_equal(result, address_frame)

    def test_frame_is_unaffected_when_input_dataframe_changes_later(
        self, address_frame
    ):
        result = GeocodeParams(addresses=address_frame, address_column="site").frame

        address_frame["parcel"] = "changed"

        assert list(result["parcel"]) == ["A-1", "A-2", "A-3"]

    @pytest.mark.parametrize(
        "addresses, message",
        [
            ("1777 Broadway", r"use find_candidates\(\) for one"),
            ({"Address": "1777 Broadway"}, r"use find_candidates\(\) for one"),
            (None, "must be a list, a Series or a DataFrame, got NoneType"),
            (
                ["1777 Broadway", {"Address": "1739 Broadway"}],
                "all one-line addresses or all mappings, not both",
            ),
        ],
        ids=[
            "bare-str",
            "bare-mapping",
            "none",
            "one-line-and-mapping",
        ],
    )
    def test_raises_when_input_type_is_not_usable(self, addresses, message):
        with pytest.raises(InvalidParameterError, match=message):
            GeocodeParams(addresses=addresses)

    @pytest.mark.parametrize(
        "columns",
        [{"address_column": "site"}, {"field_map": {"street": "Address"}}],
        ids=["address-column", "field-map"],
    )
    def test_raises_when_columns_are_named_without_a_dataframe(self, columns):
        with pytest.raises(InvalidParameterError, match="only apply to a DataFrame"):
            GeocodeParams(addresses=["1777 Broadway"], **columns)


class TestReverseGeocodeParamsOptions:
    @pytest.mark.parametrize(
        "arguments, name, expected",
        [
            ({"feature_types": "parcel"}, "feature_types", ("parcel",)),
            (
                {"feature_types": ["point_address", "street_intersection"]},
                "feature_types",
                ("point_address", "street_intersection"),
            ),
            ({"feature_types": []}, "feature_types", None),
            ({"out_fields": "City, Distance"}, "out_fields", ("City", "Distance")),
            ({"out_sr": 2876}, "out_sr", "2876"),
            (
                {"preferred_label_values": "postal_city"},
                "preferred_label_values",
                ("postal_city",),
            ),
        ],
        ids=[
            "feature-type",
            "feature-types",
            "no-feature-types",
            "out-fields",
            "out-sr",
            "label",
        ],
    )
    def test_normalizes_option_when_given(self, arguments, name, expected):
        params = ReverseGeocodeParams(points="1,2", in_sr=4326, **arguments)

        assert getattr(params, name) == expected

    @pytest.mark.parametrize(
        "arguments, message",
        [
            (
                {"feature_types": "PointAddress"},
                "did you mean 'point_address' instead of 'PointAddress'?",
            ),
            ({"feature_types": ["address"]}, "Invalid feature_types: address."),
            ({"location_type": "roof"}, "Invalid location_type: roof."),
            ({"out_sr": ""}, "must be a WKID"),
            (
                {"preferred_label_values": ["postal_city", "local_city"]},
                "preferred_label_values takes one city name",
            ),
            ({"for_storage": "false"}, "for_storage must be True or False"),
        ],
        ids=[
            "esri-feature-type",
            "feature-type",
            "location-type",
            "blank-out-sr",
            "two-city-labels",
            "for-storage-str",
        ],
    )
    def test_raises_invalid_parameter_error_when_option_invalid(
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            ReverseGeocodeParams(points="1,2", in_sr=4326, **arguments)


class TestReverseGeocodeParamsResolvePoints:
    def test_uses_in_sr_only_for_points_without_their_own_when_list_is_mixed(self):
        points = [
            Point(1, 2),
            {"x": 3, "y": 4, "spatialReference": {"wkid": 2876}},
            "5,6",
        ]

        params = ReverseGeocodeParams(points=points, in_sr=4326)

        assert params.normalized == [
            {"x": 1, "y": 2, "spatialReference": {"wkid": 4326}},
            {"x": 3, "y": 4, "spatialReference": {"wkid": 2876}},
            {"x": 5, "y": 6, "spatialReference": {"wkid": 4326}},
        ]

    @pytest.mark.parametrize(
        "read_points",
        [
            lambda frame: frame,
            lambda frame: frame.geometry,
            lambda frame: pd.DataFrame(frame)["geometry"],
        ],
        ids=["geodataframe", "geoseries", "plain-geometry-column"],
    )
    def test_uses_crs_and_keeps_missing_rows_when_input_has_one(
        self, point_frame, read_points
    ):
        params = ReverseGeocodeParams(points=read_points(point_frame))

        assert params.normalized == [
            {"x": 1, "y": 2, "spatialReference": {"wkid": 2876}},
            None,
            {"x": 3, "y": 4, "spatialReference": {"wkid": 2876}},
        ]

    def test_uses_in_sr_when_geodataframe_has_no_crs(self):
        frame = gpd.GeoDataFrame(geometry=[Point(1, 2)])

        params = ReverseGeocodeParams(points=frame, in_sr=4326)

        assert params.normalized == [
            {"x": 1, "y": 2, "spatialReference": {"wkid": 4326}}
        ]

    @pytest.mark.parametrize(
        "points, expected", [([], []), ([None], [None])], ids=["empty", "all-missing"]
    )
    def test_accepts_in_sr_when_there_is_no_point_to_use_it(self, points, expected):
        params = ReverseGeocodeParams(points=points, in_sr=4326)

        assert params.normalized == expected

    @pytest.mark.parametrize(
        "points, in_sr, message",
        [
            (
                [None, Point(1, 2)],
                None,
                "The value at position 1 has no spatial reference; pass in_sr.",
            ),
            (
                [{"x": 1, "y": 2, "spatialReference": {"wkid": 2876}}],
                4326,
                "in_sr has no effect",
            ),
            (gpd.GeoSeries([Point(1, 2)], crs=4326), 4326, "in_sr has no effect"),
            ([Point(1, 2)], "", "must be a WKID"),
        ],
        ids=["missing", "unneeded-by-esri-json", "same-as-crs", "blank"],
    )
    def test_raises_when_in_sr_is_missing_unneeded_or_invalid(
        self, points, in_sr, message
    ):
        with pytest.raises(InvalidParameterError, match=message):
            ReverseGeocodeParams(points=points, in_sr=in_sr)

    def test_raises_with_position_when_a_value_is_not_a_point(self):
        points = [Point(1, 2), box(0, 0, 1, 1)]

        with pytest.raises(
            InvalidParameterError, match="value at position 1 must be a point"
        ):
            ReverseGeocodeParams(points=points, in_sr=4326)


class TestReverseGeocodeParamsResolveRows:
    @pytest.mark.parametrize(
        "points, expected",
        [
            (Point(1, 2), [Point(1, 2)]),
            ("1,2", ["1,2"]),
            ({"x": 1, "y": 2}, [{"x": 1, "y": 2}]),
            ([Point(1, 2), "3,4", None], [Point(1, 2), "3,4", None]),
            ([], []),
        ],
        ids=["shapely", "str", "dict", "list", "empty"],
    )
    def test_frame_has_a_row_per_point_as_given_when_input_is_not_pandas(
        self, points, expected
    ):
        frame = ReverseGeocodeParams(points=points, in_sr=4326).frame

        assert list(frame.columns) == ["point"]
        assert list(frame["point"]) == expected

    @pytest.mark.parametrize(
        "name, column",
        [("coords", "coords"), (None, "point")],
        ids=["named", "unnamed"],
    )
    def test_frame_keeps_index_and_name_when_input_is_a_series(self, name, column):
        series = pd.Series(["1,2", None], index=[7, 7], name=name)

        frame = ReverseGeocodeParams(points=series, in_sr=4326).frame

        assert list(frame.columns) == [column]
        pd.testing.assert_series_equal(frame[column], series, check_names=False)

    def test_frame_has_same_rows_when_input_is_a_geodataframe(self, point_frame):
        frame = ReverseGeocodeParams(points=point_frame).frame

        pd.testing.assert_frame_equal(frame, point_frame)

    def test_frame_is_unaffected_when_input_geodataframe_changes_later(
        self, point_frame
    ):
        frame = ReverseGeocodeParams(points=point_frame).frame

        point_frame["parcel"] = "changed"

        assert list(frame["parcel"]) == ["A-1", "A-2", "A-3"]

    @pytest.mark.parametrize(
        "points, message",
        [
            (None, "points must be a point, a list, .* got NoneType"),
            (pd.DataFrame({"coords": ["1,2"]}), "can't be a plain DataFrame"),
            (gpd.GeoDataFrame({"parcel": ["A-1"]}), "without an active geometry"),
        ],
        ids=["none", "dataframe", "geodataframe-without-geometry"],
    )
    def test_raises_when_input_type_is_not_usable(self, points, message):
        with pytest.raises(InvalidParameterError, match=message):
            ReverseGeocodeParams(points=points, in_sr=4326)


class TestSuggestParams:
    def test_stores_cleaned_text_when_given_stray_characters(self):
        params = SuggestParams(text="  1777\u200b  Broad ")

        assert params.text == "1777 Broad"

    @pytest.mark.parametrize(
        "text",
        ["", "   ", "\u200b", None, 1777],
        ids=["empty", "spaces", "invisible", "none", "int"],
    )
    def test_raises_invalid_parameter_error_when_blank_or_not_a_str(self, text):
        with pytest.raises(
            InvalidParameterError, match="text must be a str that isn't blank"
        ):
            SuggestParams(text=text)

    @pytest.mark.parametrize(
        "arguments, message",
        [
            ({"max_suggestions": 0}, "max_suggestions must be an int of 1 or more"),
            (
                {"preferred_label_value": "matched_city"},
                "Invalid preferred_label_value: matched_city.",
            ),
        ],
        ids=["max-suggestions", "label"],
    )
    def test_raises_invalid_parameter_error_when_option_invalid(
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            SuggestParams(text="Broadway", **arguments)
