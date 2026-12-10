"""Portal: item lookups on an ArcGIS Online or Enterprise portal."""

from __future__ import annotations

import re

from archibald.client import ArchieClient
from archibald.exceptions import ConfigurationError, InvalidParameterError
from archibald.models.item_info import ItemInfo


class Portal:
    """An ArcGIS Online or Enterprise portal, reached through a client.

    Requests go through the client, so they get its ``f=json``, error
    mapping, token refresh and token host scoping: the token goes to the
    portal only if the client trusts the portal's host.

    Args:
        client: The client to send requests with.
        portal_url: Root URL of the portal (``https://org.maps.arcgis.com``,
            ``https://host/portal``). Defaults to ``client.auth.portal_url``.

    Raises:
        ConfigurationError: If *portal_url* isn't given and the client's auth
            has no portal URL.
    """

    def __init__(self, client: ArchieClient, *, portal_url: str | None = None) -> None:
        self._client = client
        self._portal_url = self._resolve_portal_url(portal_url)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def item(self, item_id: str) -> ItemInfo:
        """Fetch an item's details.

        Args:
            item_id: The 32-character hexadecimal item id.

        Returns:
            The item.

        Raises:
            InvalidParameterError: If *item_id* isn't 32 lowercase hex
                characters.
            ServiceError: If the item doesn't exist or isn't accessible to
                the caller (ESRI reports both as a 400).
            AuthorizationError: If the item is private and the request has
                no token.
        """
        self._validate_item_id(item_id)
        response = await self._client.get(
            url=f"{self._portal_url}/sharing/rest/content/items/{item_id}"
        )
        return ItemInfo._from_esri(response.json())

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _resolve_portal_url(self, portal_url: str | None) -> str:
        """Return the portal root: *portal_url*, else the auth's, without a trailing slash.

        Raises:
            ConfigurationError: If neither is set.
        """
        url = portal_url or self._client.auth.portal_url
        if not url:
            raise ConfigurationError(
                "Portal needs a portal URL: pass portal_url=, or use an auth "
                "with one (UserTokenAuth(portal_url=...))."
            )
        return url.rstrip("/")

    @staticmethod
    def _validate_item_id(item_id: str) -> None:
        """Check that *item_id* is 32 lowercase hex characters.

        Item ids go into the request path, so anything else could reach a
        different portal endpoint with the token.

        Raises:
            InvalidParameterError: If it isn't.
        """
        if not re.fullmatch(r"[0-9a-f]{32}", item_id):
            raise InvalidParameterError(
                f"Invalid item id {item_id!r}: expected 32 lowercase "
                "hexadecimal characters."
            )
