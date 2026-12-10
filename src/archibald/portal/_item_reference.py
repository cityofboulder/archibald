"""ItemReference: a reference to a portal item, before it is fetched."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Self

import httpx

from archibald.client import ArchieClient
from archibald.exceptions import InvalidParameterError
from archibald.models.item_info import ItemInfo
from archibald.portal.portal import Portal

ITEM_PAGE_PATH = "/home/item.html"


def is_item_page_url(url: str | httpx.URL) -> bool:
    """Return whether *url* is a portal item page (``.../home/item.html``).

    Args:
        url: The URL to check.

    Returns:
        True if the URL is absolute and its path ends in ``/home/item.html``,
        in any case.
    """
    url = httpx.URL(url)
    return url.is_absolute_url and url.path.lower().endswith(ITEM_PAGE_PATH)


@dataclass(frozen=True)
class ItemReference:
    """Where to find a portal item, and the layer the reference names.

    Built by ``parse``, which does no I/O; ``resolve`` fetches the item.

    Attributes:
        item_id: The item id. Validated by ``Portal.item()`` before any
            request.
        portal_url: The portal root from an item page URL; None to use the
            client's auth portal.
        sublayer: The layer id from an item page URL's ``sublayer``.
        info: The item, when the caller already had it.
    """

    item_id: str
    portal_url: str | None = None
    sublayer: int | None = None
    info: ItemInfo | None = None

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    @classmethod
    def parse(cls, item: str | ItemInfo) -> Self:
        """Build a reference from an item id, item page URL or ``ItemInfo``.

        Args:
            item: An item id, an item page URL
                (``https://host/portal/home/item.html?id=...&sublayer=N``)
                or an ``ItemInfo``.

        Returns:
            The reference.

        Raises:
            InvalidParameterError: If *item* is an absolute URL that isn't an
                item page, or its ``sublayer`` isn't a non-negative integer.
        """
        if isinstance(item, ItemInfo):
            return cls(item.id, info=item)
        url = httpx.URL(item)
        if not url.is_absolute_url:
            return cls(item)
        if not is_item_page_url(url):
            raise InvalidParameterError(
                f"Expected an item id or item page URL, got: {item}"
            )
        root = url.copy_with(
            path=url.path[: -len(ITEM_PAGE_PATH)], query=None, fragment=None
        )
        return cls(
            url.params.get("id", ""),
            portal_url=str(root),
            sublayer=cls._parse_sublayer(url.params.get("sublayer")),
        )

    async def resolve(self, client: ArchieClient) -> ItemInfo:
        """Return the item, fetching it from the portal unless already known.

        Args:
            client: The client to fetch the item with.

        Returns:
            The item.

        Raises:
            ConfigurationError: If the item must be fetched and there is no
                portal URL (none from the item page and none on the auth).
            InvalidParameterError: If the item id is invalid.
            ServiceError: If the item doesn't exist or isn't accessible.
            AuthorizationError: If the item is private and the request has
                no token.
        """
        if self.info is not None:
            return self.info
        return await Portal(client, portal_url=self.portal_url).item(self.item_id)

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_sublayer(value: str | None) -> int | None:
        """Return an item page URL's ``sublayer`` as an int; None if absent.

        Raises:
            InvalidParameterError: If it isn't ASCII digits.
        """
        if value is None:
            return None
        if not re.fullmatch(r"\d+", value, re.ASCII):
            raise InvalidParameterError(
                f"Invalid sublayer {value!r} in item page URL: expected a layer id."
            )
        return int(value)
