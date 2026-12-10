"""Tests for ItemReference and is_item_page_url."""

import httpx
import pytest

from archibald.exceptions import ConfigurationError, InvalidParameterError
from archibald.portal._item_reference import ItemReference, is_item_page_url
from tests.helpers import ITEM_ID, make_item_json

AGOL_PAGE = f"https://org.maps.arcgis.com/home/item.html?id={ITEM_ID}"
ENTERPRISE_PAGE = f"https://gis.example.com/portal/home/item.html?id={ITEM_ID}"


class TestIsItemPageUrl:
    @pytest.mark.parametrize(
        "url,expected",
        [
            (AGOL_PAGE, True),
            (ENTERPRISE_PAGE, True),
            ("https://gis.example.com/Portal/Home/Item.HTML", True),
            (httpx.URL(ENTERPRISE_PAGE), True),
            ("https://example.com/arcgis/rest/services/Svc/FeatureServer", False),
            ("portal/home/item.html", False),
            (ITEM_ID, False),
        ],
        ids=[
            "agol_page",
            "enterprise_page",
            "mixed_case",
            "httpx_url",
            "rest_url",
            "relative",
            "item_id",
        ],
    )
    def test_is_item_page_url_returns_expected_when_given_url(self, url, expected):
        result = is_item_page_url(url)

        assert result is expected


class TestParse:
    def test_parse_keeps_info_when_given_item_info(self, item_info):
        result = ItemReference.parse(item_info)

        assert result == ItemReference(ITEM_ID, info=item_info)

    @pytest.mark.parametrize(
        "item,expected",
        [
            (ITEM_ID, ItemReference(ITEM_ID)),
            (AGOL_PAGE, ItemReference(ITEM_ID, "https://org.maps.arcgis.com")),
            (ENTERPRISE_PAGE, ItemReference(ITEM_ID, "https://gis.example.com/portal")),
            (
                f"{ENTERPRISE_PAGE}&sublayer=9#overview",
                ItemReference(ITEM_ID, "https://gis.example.com/portal", sublayer=9),
            ),
            (
                f"https://gis.example.com/Portal/Home/Item.html?id={ITEM_ID}",
                ItemReference(ITEM_ID, "https://gis.example.com/Portal"),
            ),
            (
                "https://gis.example.com/portal/home/item.html",
                ItemReference("", "https://gis.example.com/portal"),
            ),
        ],
        ids=[
            "item_id",
            "agol_page",
            "enterprise_page",
            "sublayer_and_fragment",
            "mixed_case_path",
            "page_without_id",
        ],
    )
    def test_parse_returns_reference_when_given_id_or_page_url(self, item, expected):
        result = ItemReference.parse(item)

        assert result == expected

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/arcgis/rest/services/Svc/FeatureServer/0",
            "https://org.maps.arcgis.com/home/index.html",
        ],
        ids=["rest_url", "portal_home"],
    )
    def test_parse_raises_when_absolute_url_is_not_item_page(self, url):
        with pytest.raises(
            InvalidParameterError, match="Expected an item id or item page URL"
        ):
            ItemReference.parse(url)

    @pytest.mark.parametrize(
        "sublayer",
        ["", "-1", "a", "1.5", "%D9%A3"],
        ids=["empty", "negative", "letter", "decimal", "non_ascii_digit"],
    )
    def test_parse_raises_when_sublayer_is_not_a_layer_id(self, sublayer):
        with pytest.raises(InvalidParameterError, match="Invalid sublayer"):
            ItemReference.parse(f"{ENTERPRISE_PAGE}&sublayer={sublayer}")


class TestResolve:
    @pytest.mark.anyio
    async def test_resolve_returns_info_without_request_when_info_is_set(
        self, scoped_client, sent_requests, item_info
    ):
        reference = ItemReference(ITEM_ID, info=item_info)

        result = await reference.resolve(scoped_client)

        assert (result, sent_requests) == (item_info, [])

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    @pytest.mark.parametrize(
        "portal_url,expected_root",
        [
            (None, "https://www.arcgis.com"),
            ("https://gis.example.com/portal", "https://gis.example.com/portal"),
        ],
        ids=["auth_portal", "page_portal"],
    )
    async def test_resolve_fetches_item_from_portal_when_info_is_not_set(
        self, scoped_client, sent_requests, item_info, portal_url, expected_root
    ):
        reference = ItemReference(ITEM_ID, portal_url)

        result = await reference.resolve(scoped_client)

        assert (result, str(sent_requests[0].url)) == (
            item_info,
            f"{expected_root}/sharing/rest/content/items/{ITEM_ID}?f=json",
        )

    @pytest.mark.anyio
    async def test_resolve_raises_without_request_when_item_id_is_empty(
        self, scoped_client, sent_requests
    ):
        reference = ItemReference.parse("https://gis.example.com/portal/home/item.html")

        with pytest.raises(InvalidParameterError, match="Invalid item id ''"):
            await reference.resolve(scoped_client)

        assert sent_requests == []

    @pytest.mark.anyio
    async def test_resolve_raises_when_no_portal_url_anywhere(self, client):
        reference = ItemReference(ITEM_ID)

        with pytest.raises(ConfigurationError, match="Portal needs a portal URL"):
            await reference.resolve(client)
