"""Tests for the geocode serializer helpers."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.serializers._geocode import attribute_filter


class TestAttributeFilter:
    @pytest.mark.parametrize(
        "criteria, expected",
        [
            ({"StName": "Broadway"}, True),
            ({"st_name": "Broadway"}, True),
            ({"stname": "Broadway"}, True),
            ({"st_name": ["Pearl", "Broadway"]}, True),
            ({"st_name": "BROADWAY"}, False),
            ({"st_name": "Pearl"}, False),
            ({"st_name": "Broadway", "rank": 20}, True),
            ({"st_name": "Broadway", "rank": 5}, False),
            ({}, True),
        ],
        ids=[
            "locator-spelling",
            "underscored-name",
            "lower-case-name",
            "several-values",
            "value-case-differs",
            "other-value",
            "all-match",
            "one-does-not-match",
            "no-criteria",
        ],
    )
    def test_accepts_only_wanted_values_when_checked(self, criteria, expected):
        attributes = {"StName": "Broadway", "Rank": 20}

        result = attribute_filter([attributes], criteria)(attributes)

        assert result is expected

    @pytest.mark.parametrize(
        "wanted, expected",
        [
            (None, [None, "", " "]),
            (["Boulder", None], ["Boulder", None, "", " "]),
            ("", [""]),
        ],
        ids=["none", "value-or-none", "blank-text"],
    )
    def test_finds_missing_values_when_none_wanted(self, wanted, expected):
        records = [{"City": city} for city in ("Boulder", "Denver", None, "", " ")]

        result = attribute_filter(records, {"city": wanted})

        assert [r["City"] for r in records if result(r)] == expected

    @pytest.mark.parametrize("wanted", ["Boulder", None], ids=["value", "none"])
    def test_rejects_match_when_it_has_no_attributes(self, wanted):
        result = attribute_filter([{"City": "Boulder"}], {"city": wanted})

        assert result({}) is False

    @pytest.mark.parametrize(
        "records, available",
        [
            ([{"StName": "Broadway"}, {"City": "Boulder"}], "StName, City"),
            ([{}], "none"),
        ],
        ids=["some-returned", "none-returned"],
    )
    def test_raises_listing_available_names_when_name_unknown(self, records, available):
        with pytest.raises(
            InvalidParameterError, match=f"'ctiy'.*Available: {available}"
        ):
            attribute_filter(records, {"ctiy": "Boulder"})

    def test_does_not_raise_when_there_are_no_records(self):
        result = attribute_filter([], {"city": "Boulder"})

        assert result({}) is False
