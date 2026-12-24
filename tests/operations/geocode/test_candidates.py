"""Tests for CandidatesOperation."""

import json

import pytest
from shapely.geometry import Point, box

from archibald.exceptions import InvalidParameterError, ScreenedAddressError
from archibald.models.candidates_result import CandidatesResult
from archibald.operations.geocode import CandidatesParams
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    make_candidate,
    make_geocode_metadata,
    make_response,
)


class TestRequest:
    @pytest.mark.parametrize(
        "single_line_field",
        ["SingleLine", "Single Line Input"],
        ids=["modern", "classic"],
    )
    @pytest.mark.anyio
    async def test_posts_address_and_all_fields_when_no_options_given(
        self, candidates_operation, mock_client, single_line_field
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=single_line_field)
        )

        await candidates_operation.execute(CandidatesParams(address="1777 Broadway"))

        mock_client.post.assert_awaited_once_with(
            endpoint=f"{GEOCODE_SERVICE_PATH}/findAddressCandidates",
            data={single_line_field: "1777 Broadway", "outFields": "*"},
        )

    @pytest.mark.anyio
    async def test_posts_locator_spelling_when_address_fields_differ_in_case(
        self, candidates_operation, mock_client
    ):
        params = CandidatesParams(address={"address": "1777 Broadway", "POSTAL": 80302})

        await candidates_operation.execute(params)

        assert mock_client.post.await_args.kwargs["data"] == {
            "Address": "1777 Broadway",
            "Postal": "80302",
            "outFields": "*",
        }

    @pytest.mark.anyio
    async def test_posts_esri_names_and_values_when_every_option_given(
        self, candidates_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}, {"name": "Postal"}])
        )
        params = CandidatesParams(
            address="1777 Broadway",
            magic_key="key-1",
            max_locations=3,
            min_score=90,
            out_fields=["Addr_type", "City"],
            out_sr=2876,
            location=Point(-105.28, 40.02),
            search_extent=box(-105.3, 39.9, -105.2, 40.1),
            in_sr=4326,
            category=["Address", "Postal"],
            country_code="USA",
            location_type="rooftop",
            preferred_label_values=["matched_city", "primary_street"],
            match_out_of_range=False,
            lang_code="EN",
        )

        await candidates_operation.execute(params)

        assert mock_client.post.await_args.kwargs["data"] == {
            "SingleLine": "1777 Broadway",
            "magicKey": "key-1",
            "maxLocations": 3,
            "outFields": "Addr_type,City",
            "outSR": "2876",
            "location": json.dumps(params.location),
            "searchExtent": json.dumps(params.search_extent),
            "category": "Address,Postal",
            "sourceCountry": "USA",
            "locationType": "rooftop",
            "preferredLabelValues": "matchedCity,primaryStreet",
            "matchOutOfRange": "false",
            "langCode": "EN",
        }


class TestMetadataChecks:
    @pytest.mark.parametrize(
        "arguments, message",
        [
            ({"address": {"Zip": "80302"}}, "Unknown field names: Zip"),
            (
                {"address": "Broadway", "out_fields": "city"},
                "Unknown field names: city",
            ),
            ({"address": "Broadway", "category": "POI"}, "Invalid category"),
        ],
        ids=["address-field", "out-field-case-differs", "category"],
    )
    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_posting_when_name_unlisted(
        self, candidates_operation, mock_client, arguments, message
    ):
        params = CandidatesParams(**arguments)

        with pytest.raises(InvalidParameterError, match=message):
            await candidates_operation.execute(params)

        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_raises_listing_address_fields_when_locator_has_no_one_line_field(
        self, candidates_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=None)
        )

        with pytest.raises(
            InvalidParameterError,
            match="doesn't take one-line addresses.*Address, City, Region, Postal",
        ):
            await candidates_operation.execute(CandidatesParams(address="Broadway"))

        mock_client.post.assert_not_awaited()


class TestScreening:
    @pytest.mark.parametrize(
        "arguments, rule",
        [
            ({"address": " "}, "empty"),
            ({"address": {"City": None}}, "empty"),
            ({"address": "PO Box 791", "screen": ["po_box"]}, "po_box"),
            (
                {"address": {"address": "PO Box 791"}, "screen": ["po_box"]},
                "po_box",
            ),
        ],
        ids=["blank", "blank-fields", "one-line", "street-field"],
    )
    @pytest.mark.anyio
    async def test_raises_screened_address_error_without_posting_when_rule_applies(
        self, candidates_operation, mock_client, arguments, rule
    ):
        params = CandidatesParams(**arguments)

        with pytest.raises(ScreenedAddressError) as exc_info:
            await candidates_operation.execute(params)

        assert exc_info.value.rule == rule
        mock_client.post.assert_not_awaited()

    @pytest.mark.parametrize(
        "arguments",
        [
            {"address": "", "screen": None},
            {"address": "PO Box 791"},
            {"address": "Broadway", "screen": ["alpha_only"], "magic_key": "key-1"},
            {"address": "Broadway & Pearl St", "screen": ["alpha_only"]},
        ],
        ids=["screening-off", "rule-not-chosen", "magic-key", "locator-connector"],
    )
    @pytest.mark.anyio
    async def test_posts_when_no_rule_applies(
        self, candidates_operation, mock_client, arguments
    ):
        await candidates_operation.execute(CandidatesParams(**arguments))

        mock_client.post.assert_awaited_once()


class TestResponse:
    @pytest.mark.parametrize(
        "min_score, expected",
        [(None, [100, 90, 89.9]), (90, [100, 90]), (0, [100, 90, 89.9])],
        ids=["none", "keeps-equal-score", "zero"],
    )
    @pytest.mark.anyio
    async def test_keeps_candidates_at_or_above_min_score_when_response_parsed(
        self, candidates_operation, mock_client, min_score, expected
    ):
        mock_client.post.return_value = make_response(
            {
                "spatialReference": {"wkid": 4326},
                "candidates": [make_candidate(score=s) for s in (100, 90, 89.9)],
            }
        )

        result = await candidates_operation.execute(
            CandidatesParams(address="1777 Broadway", min_score=min_score)
        )

        assert [candidate.score for candidate in result.candidates] == expected

    @pytest.mark.anyio
    async def test_returns_empty_result_when_nothing_matches(
        self, candidates_operation
    ):
        result = await candidates_operation.execute(CandidatesParams(address="Nowhere"))

        assert result == CandidatesResult(candidates=(), crs=4326)
