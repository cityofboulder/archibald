"""Tests for the portal item operations."""

import pytest

from archibald.exceptions import InvalidParameterError, ServiceError
from tests.helpers import ITEM_ID, make_item_json


class TestItemOperation:
    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    async def test_returns_item_info_when_item_exists(self, item_operation, item_info):
        result = await item_operation.execute(ITEM_ID)

        assert result == item_info

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    async def test_requests_item_endpoint_once_when_executed(
        self, item_operation, sent_requests
    ):
        await item_operation.execute(ITEM_ID)

        assert [str(request.url) for request in sent_requests] == [
            f"https://www.arcgis.com/sharing/rest/content/items/{ITEM_ID}?f=json"
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "item_id",
        [
            "../../portals/self",
            ITEM_ID.upper(),
            ITEM_ID + "0",
        ],
        ids=["path_traversal", "uppercase", "too_long"],
    )
    async def test_raises_invalid_parameter_error_without_request_when_id_is_malformed(
        self, item_operation, sent_requests, item_id
    ):
        with pytest.raises(InvalidParameterError, match="Invalid item id"):
            await item_operation.execute(item_id)

        assert sent_requests == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [
            {
                "error": {
                    "code": 400,
                    "message": "Item does not exist or is inaccessible.",
                }
            }
        ],
        ids=["400_missing"],
    )
    async def test_propagates_service_error_when_item_is_missing(self, item_operation):
        with pytest.raises(
            ServiceError, match="Item does not exist or is inaccessible"
        ):
            await item_operation.execute(ITEM_ID)
