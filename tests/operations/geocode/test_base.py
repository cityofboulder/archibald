"""Tests for BaseGeocodeOperation."""

import pytest

from archibald.exceptions import InvalidParameterError
from tests.helpers import GEOCODE_SERVICE_PATH, make_geocode_metadata, make_response


class TestValidateCategory:
    @pytest.mark.parametrize(
        "category",
        [("Address", "Street Name"), ("street name",)],
        ids=["as-listed", "case-differs"],
    )
    @pytest.mark.anyio
    async def test_passes_when_every_category_is_listed(
        self, base_geocode_operation, mock_client, category
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(
                categories=[
                    {"name": "Address", "categories": [{"name": "Street Name"}]}
                ]
            )
        )

        await base_geocode_operation._validate_category(category)

    @pytest.mark.anyio
    async def test_raises_naming_only_the_unlisted_when_one_is_unlisted(
        self, base_geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}])
        )

        with pytest.raises(
            InvalidParameterError,
            match=f"Invalid category for {GEOCODE_SERVICE_PATH}: 'POI'.",
        ):
            await base_geocode_operation._validate_category(("Address", "POI"))
