"""Tests for GeocodeResultItem."""

import json
from dataclasses import asdict

import pytest
from pydantic import TypeAdapter

from archibald.models.geocode_result_item import GeocodeResultItem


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
