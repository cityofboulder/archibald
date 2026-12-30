"""Tests for GeocodeResultItem."""

import json
from dataclasses import asdict

import pytest
from pydantic import TypeAdapter

from archibald.models.geocode_result_item import GeocodeResultItem
from tests.helpers import make_batch_location


class TestFromEsri:
    def test_reads_every_field_when_address_matched(self):
        entry = make_batch_location(
            7,
            address="1777 BROADWAY, BOULDER, CO, 80302",
            score=98,
            location={"x": -105.28, "y": 40.02},
            attributes={"City": "Boulder"},
        )

        result = GeocodeResultItem._from_esri(entry, 4326, min_score=None)

        assert result == GeocodeResultItem(
            x=-105.28,
            y=40.02,
            crs=4326,
            position=7,
            status="matched",
            address="1777 BROADWAY, BOULDER, CO, 80302",
            score=98.0,
            attributes={"Status": "M", "City": "Boulder"},
        )

    @pytest.mark.parametrize(
        "esri_status, score, min_score, expected",
        [
            ("T", 82, None, "tied"),
            ("M", 90, 90, "matched"),
            ("M", 89.9, 90, "low_score"),
            ("T", 82, 90, "low_score"),
        ],
        ids=["tie", "at-min-score", "under-min-score", "tie-under-min-score"],
    )
    def test_sets_status_and_keeps_the_match_when_scored(
        self, esri_status, score, min_score, expected
    ):
        entry = make_batch_location(
            0,
            esri_status,
            address="COLORADO AVE",
            score=score,
            location={"x": -105.28, "y": 40.02},
        )

        result = GeocodeResultItem._from_esri(entry, 4326, min_score=min_score)

        assert (result.status, result.address, result.score, result.x) == (
            expected,
            "COLORADO AVE",
            score,
            -105.28,
        )

    @pytest.mark.parametrize(
        "location", [None, {"x": "NaN", "y": "NaN"}], ids=["absent", "classic-nan"]
    )
    def test_has_no_match_data_when_status_is_unmatched(self, location):
        entry = make_batch_location(0, "U", location=location)

        result = GeocodeResultItem._from_esri(entry, 4326, min_score=90)

        assert result == GeocodeResultItem(
            x=None,
            y=None,
            crs=4326,
            position=0,
            status="unmatched",
            attributes={"Status": "U"},
        )


class TestAddressType:
    @pytest.mark.parametrize(
        "status, attributes, expected",
        [
            ("matched", {"Addr_type": "PointAddress"}, "PointAddress"),
            ("matched", {"City": "Boulder"}, None),
            ("unmatched", {"Addr_type": ""}, None),
        ],
        ids=["requested", "not-requested", "blank-without-a-match"],
    )
    def test_returns_addr_type_or_none_when_read(self, status, attributes, expected):
        item = GeocodeResultItem(
            x=None, y=None, crs=4326, position=0, status=status, attributes=attributes
        )

        result = item.address_type

        assert result == expected


class TestJson:
    @pytest.mark.parametrize(
        "item",
        [
            GeocodeResultItem(
                x=-105.28,
                y=40.02,
                crs=4326,
                position=0,
                status="matched",
                address="1777 Broadway, Boulder, CO, 80302",
                score=98.5,
                attributes={"City": "Boulder", "Rank": 20},
            ),
            GeocodeResultItem(
                x=None,
                y=None,
                crs=4326,
                position=1,
                status="screened",
                screen_rule="empty",
                screen_reason="Address is blank.",
            ),
            GeocodeResultItem(
                x=None,
                y=None,
                crs=None,
                position=2,
                status="failed",
                error={
                    "code": -1,
                    "description": "Timed out",
                    "exception": "ReadTimeout",
                    "outcome_unknown": False,
                },
            ),
        ],
        ids=["matched", "screened", "failed"],
    )
    def test_has_every_field_when_dumped_to_json(self, item):
        result = json.loads(TypeAdapter(GeocodeResultItem).dump_json(item))

        assert result == asdict(item)

    def test_schema_lists_every_field_when_generated(self):
        result = TypeAdapter(GeocodeResultItem).json_schema(mode="serialization")

        assert list(result["properties"]) == [
            "x",
            "y",
            "crs",
            "position",
            "status",
            "address",
            "score",
            "attributes",
            "screen_rule",
            "screen_reason",
            "error",
        ]
