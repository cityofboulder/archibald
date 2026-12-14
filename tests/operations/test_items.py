"""Tests for the portal item operations."""

import pytest

from archibald.exceptions import InvalidParameterError, ServiceError
from tests.helpers import (
    ITEM_ID,
    make_group_json,
    make_groups_portal,
    make_item_json,
)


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


class TestItemGroupsOperation:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,expected",
        [
            (
                {
                    "other": [make_group_json(title="Other")],
                    "member": [
                        make_group_json(title="Member 1"),
                        make_group_json(title="Member 2"),
                    ],
                    "admin": [make_group_json(title="Admin")],
                },
                [
                    ("Admin", "admin"),
                    ("Member 1", "member"),
                    ("Member 2", "member"),
                    ("Other", "other"),
                ],
            ),
            ({"admin": [], "member": [], "other": []}, []),
        ],
        ids=["every_role", "no_groups"],
    )
    async def test_returns_groups_with_roles_in_role_order_when_item_is_looked_up(
        self, item_groups_operation, expected
    ):
        (groups,) = await item_groups_operation.execute([ITEM_ID])

        assert [(group.title, group.caller_role) for group in groups] == expected

    @pytest.mark.anyio
    async def test_requests_groups_endpoint_when_executed(
        self, item_groups_operation, sent_requests
    ):
        await item_groups_operation.execute([ITEM_ID])

        assert [str(request.url) for request in sent_requests] == [
            f"https://www.arcgis.com/sharing/rest/content/items/{ITEM_ID}/groups?f=json"
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [
            make_groups_portal(
                {"a" * 32: "Group A", "b" * 32: "Group B"}, delays={"a" * 32: 0.05}
            )
        ],
        ids=["first_item_last"],
    )
    async def test_returns_groups_in_item_order_when_several_items_are_given(
        self, item_groups_operation
    ):
        result = await item_groups_operation.execute(["a" * 32, "b" * 32])

        assert [[group.title for group in groups] for groups in result] == [
            ["Group A"],
            ["Group B"],
        ]

    @pytest.mark.anyio
    async def test_raises_without_any_request_when_one_id_is_malformed(
        self, item_groups_operation, sent_requests
    ):
        with pytest.raises(InvalidParameterError, match="Invalid item id 'bad'"):
            await item_groups_operation.execute([ITEM_ID, "bad"])

        assert sent_requests == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [make_groups_portal({"a" * 32: "Group A"}, failing_id="b" * 32)],
        ids=["second_item"],
    )
    async def test_notes_the_item_when_a_lookup_fails(self, item_groups_operation):
        with pytest.raises(ServiceError, match="Item does not exist") as exc_info:
            await item_groups_operation.execute(["a" * 32, "b" * 32])

        assert exc_info.value.__notes__ == [
            "While fetching item groups from https://www.arcgis.com/sharing/rest/"
            f"content/items/{'b' * 32}/groups"
        ]
