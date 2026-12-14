"""Operations for a portal's /content/items/{id} endpoints."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from archibald.errors import fetch_all_or_raise
from archibald.exceptions import InvalidParameterError
from archibald.models.group_info import GroupInfo
from archibald.models.item_info import ItemInfo

if TYPE_CHECKING:
    from archibald.portal.portal import Portal


class BaseItemOperation:
    """Shared setup for operations on a portal's items.

    Holds a reference to its owning portal to access the client and portal
    root. Instantiated once at Portal.__init__ time.
    """

    def __init__(self, portal: Portal) -> None:
        self._portal = portal
        self._endpoint = f"{portal._portal_url}/sharing/rest/content/items"

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _resolve_item_endpoint(self, item_id: str) -> str:
        """Return the endpoint of one item, after checking its id.

        Item ids go into the request path, so anything but 32 lowercase hex
        characters could reach a different portal endpoint with the token.

        Raises:
            InvalidParameterError: If *item_id* isn't 32 lowercase hex
                characters.
        """
        if not re.fullmatch(r"[0-9a-f]{32}", item_id):
            raise InvalidParameterError(
                f"Invalid item id {item_id!r}: expected 32 lowercase "
                "hexadecimal characters."
            )
        return f"{self._endpoint}/{item_id}"


class ItemOperation(BaseItemOperation):
    """Fetch an item's details."""

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, item_id: str) -> ItemInfo:
        """Fetch an item's details.

        Args:
            item_id: The 32-character hexadecimal item id.

        Returns:
            The item.

        Raises:
            InvalidParameterError: If *item_id* isn't 32 lowercase hex
                characters.
        """
        response = await self._portal._client.get(
            endpoint=self._resolve_item_endpoint(item_id)
        )
        return ItemInfo._from_esri(response.json())


class ItemGroupsOperation(BaseItemOperation):
    """Fetch the groups in which items are shared."""

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, item_ids: Sequence[str]) -> list[tuple[GroupInfo, ...]]:
        """Fetch the groups of each item, one request per item, concurrently.

        Args:
            item_ids: The 32-character hexadecimal item ids.

        Returns:
            Each item's groups, in the order of *item_ids*. An item's groups
            are those the caller administers, then those they belong to, then
            the rest.

        Raises:
            InvalidParameterError: If any id isn't 32 lowercase hex
                characters. No request is sent.
            Exception: The first failing request's error, with its original
                type and a note naming the item. The remaining requests are
                cancelled.
        """
        endpoints = [self._resolve_item_endpoint(item_id) for item_id in item_ids]
        return await fetch_all_or_raise(
            self._get_groups,
            [f"{endpoint}/groups" for endpoint in endpoints],
            describe=lambda _, endpoint: f"item groups from {endpoint}",
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _get_groups(self, endpoint: str) -> tuple[GroupInfo, ...]:
        """Return one item's groups: admin, then member, then other."""
        response = await self._portal._client.get(endpoint=endpoint)
        body = response.json()
        return tuple(
            GroupInfo._from_esri(group, caller_role=role)
            for role in ("admin", "member", "other")
            for group in body.get(role) or ()
        )
