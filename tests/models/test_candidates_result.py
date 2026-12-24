"""Tests for CandidatesResult."""

import pytest
from pydantic import TypeAdapter
from shapely.geometry import Point

from archibald.exceptions import InvalidParameterError
from archibald.models.candidates_result import CandidatesResult
from tests.helpers import TRANSPORTATION_WKT, make_candidate


class TestFromEsri:
    @pytest.mark.parametrize(
        "spatial_reference, expected",
        [
            ({"wkid": 102653, "latestWkid": 2231}, 2231),
            ({"wkt": TRANSPORTATION_WKT}, TRANSPORTATION_WKT),
        ],
        ids=["wkid", "wkt-only"],
    )
    def test_gives_result_and_candidates_the_response_crs_when_parsed(
        self, spatial_reference, expected
    ):
        data = {"spatialReference": spatial_reference, "candidates": [make_candidate()]}

        result = CandidatesResult._from_esri(data)

        assert (result.crs, result.candidates[0].crs) == (expected, expected)

    def test_keeps_server_order_when_scores_are_not_sorted(self):
        data = {
            "spatialReference": {"wkid": 4326},
            "candidates": [
                make_candidate("Nearest", score=90),
                make_candidate("Best", score=100),
            ],
        }

        result = CandidatesResult._from_esri(data)

        assert [c.address for c in result.candidates] == ["Nearest", "Best"]

    def test_keeps_crs_when_nothing_matches(self):
        data = {"spatialReference": {"wkid": 4326}, "candidates": []}

        result = CandidatesResult._from_esri(data)

        assert result == CandidatesResult(candidates=(), crs=4326)


class TestFilter:
    @pytest.mark.parametrize(
        "criteria, expected",
        [
            ({"address_type": "PointAddress"}, [0]),
            ({"address_type": ["PointAddress", "Subaddress"]}, [0, 2]),
            ({"city": "Boulder"}, [0, 2]),
            ({"st_name": "Broadway"}, [0, 1]),
            ({"StName": "Broadway"}, [0, 1]),
            ({"address_type": "PointAddress", "city": "Boulder"}, [0]),
            ({"address_type": "PointAddress", "city": "Denver"}, []),
            ({"city": "BOULDER"}, []),
            ({"city": None}, [0, 1, 2]),
            ({}, [0, 1, 2]),
        ],
        ids=[
            "address-type",
            "several-values",
            "lower-case-name",
            "underscored-name",
            "locator-spelling",
            "all-must-match",
            "none-match-all",
            "value-case-differs",
            "none-keeps-all",
            "no-criteria",
        ],
    )
    def test_keeps_matching_candidates_in_order_when_filtered(
        self, candidates_result, criteria, expected
    ):
        result = candidates_result.filter(**criteria)

        assert result == CandidatesResult(
            candidates=tuple(candidates_result.candidates[i] for i in expected),
            crs=4326,
        )

    @pytest.mark.parametrize("value", ["Boulder", None], ids=["value", "none"])
    def test_raises_listing_available_names_when_name_unknown(
        self, candidates_result, value
    ):
        with pytest.raises(
            InvalidParameterError, match="'ctiy'.*Available: Addr_type, StName, City"
        ):
            candidates_result.filter(ctiy=value)

    def test_raises_when_address_type_was_not_requested(self):
        result = CandidatesResult._from_esri(
            {"spatialReference": {"wkid": 4326}, "candidates": [make_candidate()]}
        )

        with pytest.raises(InvalidParameterError, match="'Addr_type'.*Available: none"):
            result.filter(address_type="PointAddress")

    def test_stays_empty_when_there_are_no_candidates(self):
        empty = CandidatesResult(candidates=(), crs=4326)

        result = empty.filter(address_type="PointAddress", city="Boulder")

        assert result == empty


class TestToFrame:
    def test_returns_location_then_attributes_when_candidates_found(
        self, candidates_result
    ):
        result = candidates_result.to_frame()

        assert len(result) == 3
        assert result.iloc[1].to_dict() == {
            "address": "Broadway, Denver",
            "score": 90.5,
            "x": -104.99,
            "y": 39.74,
            "Addr_type": "StreetName",
            "StName": "Broadway",
            "City": "Denver",
        }

    def test_keeps_x_attribute_apart_from_location_when_both_present(self):
        candidate = make_candidate(
            location={"x": 3066000.5, "y": 1245000.5},
            attributes={"X": -105.28, "Y": 40.02},
        )
        candidates = CandidatesResult._from_esri(
            {"spatialReference": {"wkid": 2876}, "candidates": [candidate]}
        )

        result = candidates.to_frame()

        assert result[["x", "y", "X", "Y"]].values.tolist() == [
            [3066000.5, 1245000.5, -105.28, 40.02]
        ]

    def test_has_location_columns_when_there_are_no_candidates(self):
        result = CandidatesResult(candidates=(), crs=4326).to_frame()

        assert result.empty
        assert list(result.columns) == ["address", "score", "x", "y"]


class TestToGeodataframe:
    def test_adds_points_in_crs_when_candidates_found(self, candidates_result):
        result = candidates_result.to_geodataframe()

        assert result.crs.to_epsg() == 4326
        assert result.geometry.tolist() == [
            Point(-105.28, 40.02),
            Point(-104.99, 39.74),
            Point(-105.28, 40.02),
        ]
        assert list(result.columns) == [
            *candidates_result.to_frame().columns,
            "geometry",
        ]

    def test_has_null_geometry_when_a_candidate_has_no_location(self):
        candidates = CandidatesResult._from_esri(
            {
                "spatialReference": {"wkid": 4326},
                "candidates": [make_candidate(), make_candidate(location=None)],
            }
        )

        result = candidates.to_geodataframe()

        assert result.geometry.isna().tolist() == [False, True]

    def test_keeps_crs_when_there_are_no_candidates(self):
        result = CandidatesResult(candidates=(), crs=4326).to_geodataframe()

        assert result.empty
        assert result.crs is not None
        assert result.crs.to_epsg() == 4326


class TestJson:
    def test_survives_a_round_trip_when_dumped_to_json(self, candidates_result):
        adapter = TypeAdapter(CandidatesResult)

        result = adapter.validate_json(adapter.dump_json(candidates_result))

        assert result == candidates_result

    def test_schema_lists_every_field_when_generated(self):
        result = TypeAdapter(CandidatesResult).json_schema()

        assert list(result["properties"]) == ["candidates", "crs"]
