"""Tests for AddressCandidate."""

import pytest
from pydantic import TypeAdapter
from shapely.geometry import Point

from archibald.exceptions import MissingGeometryError
from archibald.models.address_candidate import AddressCandidate
from tests.helpers import make_candidate


class TestFromEsri:
    def test_reads_every_field_when_candidate_has_a_location(self):
        entry = make_candidate(
            "1777 Broadway",
            score=98,
            location={"x": -105.28, "y": 40.02},
            attributes={"City": "Boulder"},
        )

        result = AddressCandidate._from_esri(entry, 4326)

        assert result == AddressCandidate(
            address="1777 Broadway",
            score=98.0,
            x=-105.28,
            y=40.02,
            crs=4326,
            attributes={"City": "Boulder"},
        )

    @pytest.mark.parametrize(
        "location", [None, {"x": "NaN", "y": "NaN"}], ids=["absent", "classic-nan"]
    )
    def test_has_no_coordinates_when_location_missing(self, location):
        result = AddressCandidate._from_esri(make_candidate(location=location), 4326)

        assert (result.x, result.y) == (None, None)


class TestAddressType:
    @pytest.mark.parametrize(
        "attributes, expected",
        [({"Addr_type": "PointAddress"}, "PointAddress"), ({}, None)],
        ids=["requested", "not-requested"],
    )
    def test_returns_addr_type_or_none_when_read(self, attributes, expected):
        candidate = AddressCandidate._from_esri(
            make_candidate(attributes=attributes), 4326
        )

        result = candidate.address_type

        assert result == expected


class TestToShapely:
    def test_returns_point_when_candidate_has_a_location(self):
        candidate = AddressCandidate._from_esri(
            make_candidate(location={"x": -105.28, "y": 40.02}), 4326
        )

        result = candidate.to_shapely()

        assert result == Point(-105.28, 40.02)

    def test_raises_missing_geometry_error_when_no_location(self):
        candidate = AddressCandidate._from_esri(make_candidate(location=None), 4326)

        with pytest.raises(MissingGeometryError, match="has no location"):
            candidate.to_shapely()


class TestJson:
    def test_survives_a_round_trip_when_dumped_to_json(self):
        candidate = AddressCandidate._from_esri(
            make_candidate(attributes={"City": "Boulder", "Rank": 20}), 4326
        )
        adapter = TypeAdapter(AddressCandidate)

        result = adapter.validate_json(adapter.dump_json(candidate))

        assert result == candidate

    def test_schema_lists_every_field_when_generated(self):
        result = TypeAdapter(AddressCandidate).json_schema()

        assert list(result["properties"]) == [
            "address",
            "score",
            "x",
            "y",
            "crs",
            "attributes",
        ]
