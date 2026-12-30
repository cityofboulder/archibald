"""Tests for Portal."""

from dataclasses import replace

import pytest

from archibald.exceptions import ConfigurationError, InvalidParameterError
from archibald.models import SearchResult
from archibald.operations.search import SearchQueryFilter
from archibald.portal import Portal
from tests.helpers import (
    GROUP_ID,
    ITEM_ID,
    make_item_info,
    make_locator_json,
    make_search_portal,
)


class TestInit:
    def test_raises_configuration_error_when_no_portal_url_anywhere(self, client):
        with pytest.raises(ConfigurationError, match="Portal needs a portal URL"):
            Portal(client)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "portal_url,expected_root",
        [
            (None, "https://www.arcgis.com"),
            ("https://gis.example.com/portal", "https://gis.example.com/portal"),
            ("https://gis.example.com/portal/", "https://gis.example.com/portal"),
        ],
        ids=["auth_portal", "explicit", "explicit_trailing_slash"],
    )
    async def test_sends_requests_to_portal_root_when_portal_url_varies(
        self, scoped_client, sent_requests, portal_url, expected_root
    ):
        portal = Portal(scoped_client, portal_url=portal_url)

        await portal.org_id()

        assert str(sent_requests[0].url) == (
            f"{expected_root}/sharing/rest/portals/self?f=json"
        )


class TestGeocoders:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,expected",
        [
            (
                {
                    "helperServices": {
                        "geocode": [
                            make_locator_json(name="World"),
                            make_locator_json(name="City Locator"),
                        ]
                    }
                },
                ["World", "City Locator"],
            ),
            ({"helperServices": {"geocode": []}}, []),
            ({"helperServices": {}}, []),
            ({}, []),
        ],
        ids=["two_listed", "empty_list", "no_geocode", "no_helper_services"],
    )
    async def test_returns_locators_in_portal_order_when_any_are_listed(
        self, scoped_client, expected
    ):
        portal = Portal(scoped_client)

        result = await portal.geocoders()

        assert [item.name for item in result.items] == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [{"id": "abc123", "helperServices": {"geocode": [make_locator_json()]}}],
        ids=["one_listed"],
    )
    async def test_sends_no_second_request_when_portals_self_is_already_loaded(
        self, scoped_client, sent_requests
    ):
        portal = Portal(scoped_client)

        await portal.org_id()
        await portal.geocoders()

        assert [str(request.url) for request in sent_requests] == [
            "https://www.arcgis.com/sharing/rest/portals/self?f=json"
        ]


class TestItem:
    @pytest.mark.anyio
    async def test_passes_item_id_to_item_operation_when_called(
        self, mocker, scoped_client
    ):
        portal = Portal(scoped_client)
        execute = mocker.patch.object(portal._item_op, "execute", autospec=True)

        result = await portal.item(ITEM_ID)

        execute.assert_awaited_once_with(ITEM_ID)
        assert result is execute.return_value

    @pytest.mark.anyio
    async def test_leaves_groups_unset_without_fetching_them_by_default(
        self, mocker, scoped_client, item_info
    ):
        portal = Portal(scoped_client)
        mocker.patch.object(
            portal._item_op, "execute", autospec=True, return_value=item_info
        )
        fetch = mocker.patch.object(portal._item_groups_op, "execute", autospec=True)

        result = await portal.item(ITEM_ID)

        assert result.groups is None
        fetch.assert_not_awaited()

    @pytest.mark.anyio
    async def test_fills_in_groups_when_fetch_groups_is_true(
        self, mocker, scoped_client, item_info, group_info
    ):
        portal = Portal(scoped_client)
        mocker.patch.object(
            portal._item_op, "execute", autospec=True, return_value=item_info
        )
        mocker.patch.object(
            portal._item_groups_op,
            "execute",
            autospec=True,
            return_value=[(group_info,)],
        )

        result = await portal.item(ITEM_ID, fetch_groups=True)

        assert result == replace(item_info, groups=(group_info,))


class TestItemGroups:
    @pytest.mark.anyio
    async def test_returns_the_items_groups_when_called(
        self, mocker, scoped_client, group_info
    ):
        portal = Portal(scoped_client)
        groups = (group_info,)
        execute = mocker.patch.object(
            portal._item_groups_op, "execute", autospec=True, return_value=[groups]
        )

        result = await portal.item_groups(ITEM_ID)

        execute.assert_awaited_once_with([ITEM_ID])
        assert result is groups


class TestOrgId:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,expected",
        [
            ({"id": "abc123", "name": "Example Org"}, "abc123"),
            ({"name": "ArcGIS Online"}, None),
            ({"id": ""}, None),
        ],
        ids=["present", "missing", "empty"],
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


class TestSearch:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "criteria,options,expected_limit",
        [
            ({}, {}, 100),
            (
                {
                    "text": "osmp",
                    "title": "trails",
                    "tags": "bike",
                    "owner": "jdoe",
                    "types": "Map Service",
                    "group_ids": GROUP_ID,
                    "exclude": "draft",
                    "exclude_tags": "archive",
                    "created_after": "2022-01-01",
                    "created_before": "2023-01-01",
                    "modified_after": "2024-01-01",
                    "modified_before": "2025-01-01",
                    "outside_org": True,
                },
                {"limit": 5},
                5,
            ),
        ],
        ids=["defaults", "every_argument"],
    )
    async def test_passes_arguments_to_search_operation_when_called(
        self, mocker, scoped_client, criteria, options, expected_limit
    ):
        portal = Portal(scoped_client)
        execute = mocker.patch.object(portal._search_op, "execute", autospec=True)

        result = await portal.search(**criteria, **options)

        execute.assert_awaited_once_with(
            SearchQueryFilter(**criteria), limit=expected_limit
        )
        assert result is execute.return_value

    @pytest.mark.anyio
    async def test_leaves_groups_unset_without_fetching_them_by_default(
        self, mocker, scoped_client, item_info
    ):
        portal = Portal(scoped_client)
        found = SearchResult(items=(item_info,), total=1)
        mocker.patch.object(
            portal._search_op, "execute", autospec=True, return_value=found
        )
        fetch = mocker.patch.object(portal._item_groups_op, "execute", autospec=True)

        result = await portal.search("trails")

        assert result.items[0].groups is None
        fetch.assert_not_awaited()

    @pytest.mark.anyio
    async def test_gives_each_item_its_own_groups_when_fetch_groups_is_true(
        self, mocker, scoped_client, group_info
    ):
        portal = Portal(scoped_client)
        first, second = make_item_info(id="a" * 32), make_item_info(id="b" * 32)
        mocker.patch.object(
            portal._search_op,
            "execute",
            autospec=True,
            return_value=SearchResult(items=(first, second), total=250),
        )
        fetch = mocker.patch.object(
            portal._item_groups_op,
            "execute",
            autospec=True,
            return_value=[(group_info,), ()],
        )

        result = await portal.search("trails", fetch_groups=True)

        fetch.assert_awaited_once_with([first.id, second.id])
        assert result == SearchResult(
            items=(replace(first, groups=(group_info,)), replace(second, groups=())),
            total=250,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_search_portal(0)], ids=["no_hits"])
    async def test_returns_no_items_when_fetching_groups_for_no_hits(
        self, scoped_client
    ):
        portal = Portal(scoped_client)

        result = await portal.search("trails", fetch_groups=True)

        assert result == SearchResult(items=(), total=0)


class TestValidateId:
    def test_accepts_value_when_it_is_32_lowercase_hex_characters(self):
        assert Portal._validate_id(ITEM_ID, "item") is None

    @pytest.mark.parametrize(
        "value",
        ["", "../../portals/self", ITEM_ID.upper(), ITEM_ID[:-1], ITEM_ID + "0"],
        ids=["empty", "path_traversal", "uppercase", "too_short", "too_long"],
    )
    @pytest.mark.parametrize("kind", ["item", "group"], ids=["item", "group"])
    def test_raises_invalid_parameter_error_naming_kind_when_value_is_malformed(
        self, value, kind
    ):
        with pytest.raises(
            InvalidParameterError, match=f"^Invalid {kind} id {value!r}: expected 32"
        ):
            Portal._validate_id(value, kind)
