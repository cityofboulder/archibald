"""Tests for operations.geocode._params."""

import json
import re
from typing import Literal

import pandas as pd
import pytest
from shapely.geometry import LineString, Point, Polygon, box

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import (
    CandidatesParams,
    GeocodeParams,
    SuggestParams,
)
from archibald.operations.geocode._params import _validate_count, _validate_labels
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


class TestValidateLabels:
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
            _validate_labels("labels", values, Literal["local_city", "postal_city"])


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


class TestGeocodeParams:
    def test_keeps_addresses_as_given_when_normalizing_them(self):
        addresses = [" 1777  Broadway ", None]

        params = GeocodeParams(addresses=addresses)

        assert params.addresses is addresses
        assert params.normalized == ["1777 Broadway", ""]

    @pytest.mark.parametrize(
        "columns, expected",
        [
            ({"address_column": "street"}, ["1777 Broadway"]),
            (
                {"field_map": {"street": "Address", "zip": "Postal"}},
                [{"Address": "1777 Broadway", "Postal": "80302"}],
            ),
        ],
        ids=["address-column", "field-map"],
    )
    def test_reads_chosen_columns_when_given_a_dataframe(self, columns, expected):
        frame = pd.DataFrame({"street": ["1777 Broadway"], "zip": [80302]})

        params = GeocodeParams(addresses=frame, **columns)

        assert params.normalized == expected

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
            ({"addresses": "1777 Broadway"}, "use find_candidates() for one"),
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
            "one-address",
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
