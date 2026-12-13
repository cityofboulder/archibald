"""Tests for Portal."""

import pytest

from archibald.exceptions import (
    ConfigurationError,
    InvalidParameterError,
    ServiceError,
)
from archibald.models import ItemInfo
from archibald.portal import Portal
from tests.helpers import ITEM_ID, make_item_json


class TestInit:
    def test_raises_configuration_error_when_no_portal_url_anywhere(self, client):
        with pytest.raises(ConfigurationError, match="Portal needs a portal URL"):
            Portal(client)


class TestItem:
    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    async def test_returns_item_info_when_item_exists(self, scoped_client, item_json):
        portal = Portal(scoped_client)

        result = await portal.item(ITEM_ID)

        assert result == ItemInfo._from_esri(item_json)

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    @pytest.mark.parametrize(
        "portal_url,expected_root",
        [
            (None, "https://www.arcgis.com"),
            ("https://gis.example.com/portal", "https://gis.example.com/portal"),
            ("https://gis.example.com/portal/", "https://gis.example.com/portal"),
        ],
        ids=["auth_portal", "explicit", "explicit_trailing_slash"],
    )
    async def test_requests_item_endpoint_under_portal_root_when_looked_up(
        self, scoped_client, sent_requests, portal_url, expected_root
    ):
        portal = Portal(scoped_client, portal_url=portal_url)

        await portal.item(ITEM_ID)

        assert str(sent_requests[0].url) == (
            f"{expected_root}/sharing/rest/content/items/{ITEM_ID}?f=json"
        )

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
        self, scoped_client, sent_requests, item_id
    ):
        portal = Portal(scoped_client)

        with pytest.raises(InvalidParameterError, match="Invalid item id"):
            await portal.item(item_id)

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
    async def test_propagates_service_error_when_item_is_missing(self, scoped_client):
        portal = Portal(scoped_client)

        with pytest.raises(
            ServiceError, match="Item does not exist or is inaccessible"
        ):
            await portal.item(ITEM_ID)


class TestOrgId:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,expected",
        [
            ({"id": "abc123", "name": "Example Org"}, "abc123"),
            ({"name": "ArcGIS Online"}, None),
            ({"id": ""}, None),
            ({"id": None}, None),
        ],
        ids=["present", "missing", "empty", "null"],
    )
    async def test_returns_org_id_or_none_when_portal_reports_itself(
        self, scoped_client, expected
    ):
        portal = Portal(scoped_client)

        result = await portal.org_id()

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [{"id": "abc123"}, {}], ids=["with_id", "without_id"]
    )
    async def test_requests_portals_self_once_when_called_twice(
        self, scoped_client, sent_requests
    ):
        portal = Portal(scoped_client)

        await portal.org_id()
        await portal.org_id()

        assert [str(request.url) for request in sent_requests] == [
            "https://www.arcgis.com/sharing/rest/portals/self?f=json"
        ]
