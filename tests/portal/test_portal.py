"""Tests for Portal."""

import pytest

from archibald.exceptions import ConfigurationError
from archibald.models import GroupInfo
from archibald.operations.search import SearchQueryFilter
from archibald.portal import Portal
from tests.helpers import ITEM_ID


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


class TestItemGroups:
    @pytest.mark.anyio
    async def test_returns_the_items_groups_when_called(
        self, mocker, scoped_client, group_json
    ):
        portal = Portal(scoped_client)
        groups = (GroupInfo._from_esri(group_json, caller_role="other"),)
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
