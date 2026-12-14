"""Operations for a portal's /content/items/{id} endpoints."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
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
