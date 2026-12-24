"""Tests for operations.geocode._params."""

import re

import pytest
from shapely.geometry import LineString, Point, Polygon, box

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import SuggestParams
from archibald.operations.geocode._params import LocatorSearchParams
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
    def test_becomes_a_tuple_when_given(self, category, expected):
        params = LocatorSearchParams(category=category)

        assert params.category == expected

    @pytest.mark.parametrize(
        "category",
        [[], "", ["Address", " "]],
        ids=["empty_list", "empty_str", "one_blank"],
    )
    def test_raises_invalid_parameter_error_when_empty_or_blank(self, category):
        with pytest.raises(
            InvalidParameterError, match="category must be one or more names"
        ):
            LocatorSearchParams(category=category)


class TestGeometries:
    @pytest.mark.parametrize(
        "location",
        [Point(-105.28, 40.02), {"x": -105.28, "y": 40.02}, "-105.28,40.02"],
        ids=["shapely", "dict", "str"],
    )
    def test_location_becomes_esri_point_when_in_sr_given(self, location):
        params = LocatorSearchParams(location=location, in_sr=4326)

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
    def test_search_extent_becomes_bounding_box_when_in_sr_given(self, search_extent):
        params = LocatorSearchParams(search_extent=search_extent, in_sr=4326)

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
        self, spatial_reference
    ):
        params = LocatorSearchParams(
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
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            LocatorSearchParams(**arguments)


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
        self, arguments, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            LocatorSearchParams(**arguments)


class TestText:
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


class TestMaxSuggestions:
    @pytest.mark.parametrize(
        "max_suggestions",
        [0, -1, 5.0, "5", True],
        ids=["zero", "negative", "float", "str", "bool"],
    )
    def test_raises_invalid_parameter_error_when_not_a_positive_int(
        self, max_suggestions
    ):
        with pytest.raises(
            InvalidParameterError, match="max_suggestions must be an int of 1 or more"
        ):
            SuggestParams(text="Broadway", max_suggestions=max_suggestions)


class TestPreferredLabelValue:
    @pytest.mark.parametrize(
        "value,message",
        [
            ("postalCity", "did you mean 'postal_city' instead of 'postalCity'?"),
            ("localCity", "did you mean 'local_city' instead of 'localCity'?"),
            ("matched_city", "Invalid preferred_label_value: matched_city."),
        ],
        ids=["esri_postal", "esri_local", "unknown"],
    )
    def test_raises_invalid_parameter_error_when_not_a_simple_name(
        self, value, message
    ):
        with pytest.raises(InvalidParameterError, match=re.escape(message)):
            SuggestParams(text="Broadway", preferred_label_value=value)


class TestSuggestParams:
    def test_validates_shared_options_when_constructed(self):
        with pytest.raises(InvalidParameterError, match="category must be one or more"):
            SuggestParams(text="Broadway", category="")
