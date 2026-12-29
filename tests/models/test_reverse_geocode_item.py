"""Tests for models.reverse_geocode_item."""

import json
from dataclasses import asdict

import pytest
from pydantic import TypeAdapter

from archibald.models.reverse_geocode_item import ReverseGeocodeItem
from tests.helpers import TRANSPORTATION_WKT, make_reverse_item


class TestFromEsri:
    def test_reads_address_and_its_location_when_found(self):
        address = {
            "Match_addr": "1777 Broadway, Boulder",
            "Addr_type": "PointAddress",
            "X": 99,
        }
        location = {
            "x": 10,
            "y": 20,
            "spatialReference": {"wkid": 102653, "latestWkid": 2231},
        }

        result = ReverseGeocodeItem._from_esri(
            {"address": address, "location": location}, position=3
        )

        assert result == ReverseGeocodeItem(
            x=10,
            y=20,
            crs=2231,
            position=3,
            status="matched",
            address="1777 Broadway, Boulder",
            attributes=address,
        )

    def test_reads_response_when_locator_is_classic(self):
        data = {
            "address": {"Street": "1161 PATH", "Match_addr": "1161 PATH, BOULDER"},
            "location": {
                "x": 10,
                "y": 20,
                "spatialReference": {"wkt": TRANSPORTATION_WKT},
            },
        }

        result = ReverseGeocodeItem._from_esri(data, position=0)

        assert result.crs == TRANSPORTATION_WKT
        assert result.address == "1161 PATH, BOULDER"
        assert result.address_type is None


class TestAddressType:
    @pytest.mark.parametrize(
        "attributes, expected",
        [({"Addr_type": "Parcel"}, "Parcel"), ({"Addr_type": ""}, None), ({}, None)],
        ids=["given", "blank", "not-returned"],
    )
    def test_returns_addr_type_when_there_is_one(self, attributes, expected):
        item = make_reverse_item(attributes=attributes)

        result = item.address_type

        assert result == expected


class TestJson:
    @pytest.mark.parametrize(
        "item",
        [
            make_reverse_item(
                x=10, y=20, crs=2876, address="1777 Broadway", attributes={"X": 99}
            ),
            make_reverse_item(1, "failed", error={"code": 500, "details": ["Down"]}),
        ],
        ids=["matched", "failed"],
    )
    def test_has_every_field_when_dumped_to_json(self, item):
        result = json.loads(TypeAdapter(ReverseGeocodeItem).dump_json(item))

        assert result == asdict(item)

    def test_schema_lists_every_field_when_generated(self):
        result = TypeAdapter(ReverseGeocodeItem).json_schema(mode="serialization")

        assert list(result["properties"]) == [
            "x",
            "y",
            "crs",
            "position",
            "status",
            "address",
            "attributes",
            "error",
        ]
