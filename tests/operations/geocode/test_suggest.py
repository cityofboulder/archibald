"""Tests for SuggestOperation."""

import json

import pytest
from shapely.geometry import Point, box

from archibald.exceptions import InvalidParameterError
from archibald.models.suggest_result import SuggestResult
from archibald.models.suggestion import Suggestion
from archibald.operations.geocode import SuggestParams
from tests.helpers import GEOCODE_SERVICE_PATH, make_geocode_metadata, make_response


class TestRequest:
    @pytest.mark.anyio
    async def test_posts_only_text_when_no_options_given(
        self, suggest_operation, mock_client
    ):
        mock_client.post.return_value = make_response({"suggestions": []})

        await suggest_operation.execute(SuggestParams(text="Broadway"))

        mock_client.post.assert_awaited_once_with(
            endpoint=f"{GEOCODE_SERVICE_PATH}/suggest", data={"text": "Broadway"}
        )

    @pytest.mark.anyio
    async def test_posts_esri_names_and_values_when_every_option_given(
        self, suggest_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}, {"name": "Postal"}])
        )
        mock_client.post.return_value = make_response({"suggestions": []})
        params = SuggestParams(
            text="Broadway",
            max_suggestions=3,
            location=Point(-105.28, 40.02),
            search_extent=box(-105.3, 39.9, -105.2, 40.1),
            in_sr=4326,
            category=["Address", "Postal"],
            country_code="USA",
            preferred_label_value="postal_city",
        )

        await suggest_operation.execute(params)

        assert mock_client.post.await_args.kwargs["data"] == {
            "text": "Broadway",
            "maxSuggestions": 3,
            "location": json.dumps(params.location),
            "searchExtent": json.dumps(params.search_extent),
            "category": "Address,Postal",
            "countryCode": "USA",
            "preferredLabelValues": "postalCity",
        }


class TestCategory:
    @pytest.mark.anyio
    async def test_sends_category_as_typed_when_case_differs_from_metadata(
        self, suggest_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Street Name"}])
        )
        mock_client.post.return_value = make_response({"suggestions": []})

        await suggest_operation.execute(
            SuggestParams(text="Broadway", category="street name")
        )

        assert mock_client.post.await_args.kwargs["data"]["category"] == "street name"

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_posting_when_one_is_unlisted(
        self, suggest_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}])
        )
        params = SuggestParams(text="Broadway", category=["Address", "POI"])

        with pytest.raises(
            InvalidParameterError,
            match=f"Invalid category for {GEOCODE_SERVICE_PATH}: 'POI'.",
        ):
            await suggest_operation.execute(params)

        mock_client.post.assert_not_awaited()


class TestResponse:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "entries,expected",
        [
            (
                [
                    {"text": "BROADWAY B", "magicKey": "key-1", "isCollection": False},
                    {"text": "BROADWAY A", "magicKey": "key-2", "isCollection": True},
                ],
                (
                    Suggestion(
                        text="BROADWAY B", magic_key="key-1", is_collection=False
                    ),
                    Suggestion(
                        text="BROADWAY A", magic_key="key-2", is_collection=True
                    ),
                ),
            ),
            ([], ()),
        ],
        ids=["several", "none"],
    )
    async def test_returns_suggestions_in_server_order_when_response_parsed(
        self, suggest_operation, mock_client, entries, expected
    ):
        mock_client.post.return_value = make_response({"suggestions": entries})

        result = await suggest_operation.execute(SuggestParams(text="Broadway"))

        assert result == SuggestResult(suggestions=expected)
