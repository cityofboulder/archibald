"""Portal: item search and lookups on an ArcGIS Online or Enterprise portal."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date

from archibald.client import Client
from archibald.exceptions import ConfigurationError, InvalidParameterError
from archibald.models.group_info import GroupInfo
from archibald.models.item_info import ItemInfo
from archibald.models.locator_info import LocatorInfo
from archibald.models.locators_result import LocatorsResult
from archibald.models.search_result import SearchResult
from archibald.operations.items import ItemGroupsOperation, ItemOperation
from archibald.operations.search import SearchOperation, SearchQueryFilter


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

    def __init__(self, client: Client, *, portal_url: str | None = None) -> None:
        self._client = client
        self._portal_url = self._resolve_portal_url(portal_url)
        self._self_metadata: dict | None = None
        self._item_op = ItemOperation(self)
        self._item_groups_op = ItemGroupsOperation(self)
        self._search_op = SearchOperation(self)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def geocoders(self) -> LocatorsResult:
        """List the locators the portal offers its users for geocoding.

        Open one with ``GeocodeService.from_url(client, info.url)``. A server
        can have locators that the portal doesn't list; ``Server.walk()``
        finds those.

        The list can include Esri's World locator, where batch geocoding
        costs ArcGIS Online credits.

        The portal's details are requested once and reused by later calls.

        Returns:
            The locators, in the portal's order; empty when it lists none.

        Raises:
            ServiceError: If an entry has no name or URL.
        """
        services = (await self._get_self()).get("helperServices") or {}
        return LocatorsResult(
            items=tuple(
                LocatorInfo._from_esri(entry) for entry in services.get("geocode") or ()
            )
        )

    async def item(self, item_id: str, *, fetch_groups: bool = False) -> ItemInfo:
        """Fetch an item's details.

        Args:
            item_id: The 32-character hexadecimal item id.
            fetch_groups: Also fetch the groups the item is shared with,
                into ``ItemInfo.groups``. Costs a second request.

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
        item = await self._item_op.execute(item_id)
        if fetch_groups:
            item = replace(item, groups=await self.item_groups(item_id))
        return item

    async def item_groups(self, item_id: str) -> tuple[GroupInfo, ...]:
        """Fetch the groups an item is shared with.

        Only groups the caller can see are returned, so the result can differ
        between callers.

        Args:
            item_id: The 32-character hexadecimal item id.

        Returns:
            The groups: those the caller administers, then those they belong
            to, then the rest. Empty if the item is in no group the caller
            can see. An item the caller can't access also gives an empty
            result rather than an error, unlike ``item()``.

        Raises:
            InvalidParameterError: If *item_id* isn't 32 lowercase hex
                characters.
            ServiceError: If the item doesn't exist.
        """
        (groups,) = await self._item_groups_op.execute([item_id])
        return groups

    async def org_id(self) -> str | None:
        """Return the id of the portal's organization.

        The portal's details are requested once and reused by later calls.

        Returns:
            The organization id; None if the portal doesn't report one, as
            ``www.arcgis.com`` doesn't to an anonymous caller.
        """
        return (await self._get_self()).get("id") or None

    async def search(
        self,
        text: str | Sequence[str] | None = None,
        *,
        title: str | Sequence[str] | None = None,
        tags: str | Sequence[str] | None = None,
        owner: str | Sequence[str] | None = None,
        types: str | Sequence[str] | None = None,
        group_ids: str | Sequence[str] | None = None,
        exclude: str | Sequence[str] | None = None,
        exclude_tags: str | Sequence[str] | None = None,
        created_after: str | date | None = None,
        created_before: str | date | None = None,
        modified_after: str | date | None = None,
        modified_before: str | date | None = None,
        outside_org: bool = False,
        limit: int | None = 100,
        fetch_groups: bool = False,
    ) -> SearchResult:
        """Search the portal's items, best match first.

        An item must match every argument given. Several values in one
        argument mean any of them::

            await portal.search("trails")                # anywhere
            await portal.search(title="trails")          # in the title
            await portal.search("osmp", title="trails")  # "osmp" anywhere,
                                                         # "trails" in the title
            await portal.search(
                "trails", types=("Feature Service", "Map Service")
            )

        All words in a *text* or *title* value must match, so a few keywords
        find more than a sentence does. Values are plain words: wildcards and
        ESRI search syntax aren't supported.

        Only items the caller can see are found.

        Args:
            text: Words to find anywhere in an item: its title, summary,
                description, tags or type. Start here: title matches already
                rank near the top. Leave it out to search by the other
                arguments alone.
            title: Words that must be in the item's title. Use it instead of
                *text* to search only titles, or with *text* to require
                different words in each. Repeating the same words in both is
                the same as using *title* alone.
            tags: Tags to match. A value also matches words inside a longer
                tag: ``"space"`` finds ``"open space"``.
            owner: Owner usernames.
            types: Item types, such as ``"Feature Service"``. A misspelled
                type finds nothing.
            group_ids: Ids of groups the item is shared with, from
                ``item_groups()`` or *fetch_groups*. A group can hold other
                organizations' items: pass ``outside_org=True`` to find those
                too. An id that doesn't exist finds nothing.
            exclude: Words that leave an item out, found anywhere in it like
                *text*.
            exclude_tags: Tags that leave an item out, matched like *tags*.
            created_after: Earliest creation date, included. A ``date`` or
                ``"YYYY-MM-DD"`` is midnight UTC; a ``datetime`` needs a time
                zone.
            created_before: Latest creation date, not included.
            modified_after: Earliest modification date, included.
            modified_before: Latest modification date, not included.
            outside_org: Search everything the portal can see, not only its
                own organization's items. The default also leaves out items
                that other organizations shared with the caller.
            limit: The most items to return, 1 to 10,000. None returns every
                match.
            fetch_groups: Also fetch the groups each item is shared with,
                into ``ItemInfo.groups``. Costs one more request per item
                returned, so keep *limit* small. If one lookup fails, the
                search fails.

        Returns:
            The items found, and how many matched in all.

        Raises:
            InvalidParameterError: If a value has no letter or digit, a
                sequence is empty, a group id or date is invalid, *limit* is
                out of range, or *outside_org* is the only argument.
            ConfigurationError: If the portal reports no organization and
                *outside_org* is False.
            TruncatedResponseError: If *limit* is None and 10,000 or more
                items match, which is more than a portal returns.
        """
        query_filter = SearchQueryFilter(
            text=text,
            title=title,
            tags=tags,
            owner=owner,
            types=types,
            group_ids=group_ids,
            exclude=exclude,
            exclude_tags=exclude_tags,
            created_after=created_after,
            created_before=created_before,
            modified_after=modified_after,
            modified_before=modified_before,
            outside_org=outside_org,
        )
        result = await self._search_op.execute(query_filter, limit=limit)
        if fetch_groups:
            groups = await self._item_groups_op.execute([i.id for i in result.items])
            items = tuple(
                replace(item, groups=item_groups)
                for item, item_groups in zip(result.items, groups, strict=True)
            )
            result = replace(result, items=items)
        return result

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _get_self(self) -> dict:
        """Return the portal's ``portals/self`` response, fetched once.

        Returns:
            The raw JSON, as this client's caller sees it.
        """
        if self._self_metadata is None:
            response = await self._client.get(
                url=f"{self._portal_url}/sharing/rest/portals/self"
            )
            self._self_metadata = response.json()
        return self._self_metadata  # type: ignore[return-value]

    def _resolve_portal_url(self, portal_url: str | None) -> str:
        """Return the portal root: *portal_url*, else the auth's, without a trailing slash.

        Raises:
            ConfigurationError: If neither is set.
        """
        url = portal_url or self._client.auth.portal_url
        if not url:
            raise ConfigurationError(
                "Portal needs a portal URL: pass portal_url=, or use an auth "
                "with one (PortalTokenAuth(portal_url=...))."
            )
        return url.rstrip("/")

    @staticmethod
    def _validate_id(value: str, kind: str) -> None:
        """Check that *value* is 32 lowercase hex characters, as portal ids are.

        Args:
            value: The id.
            kind: What it identifies (``"item"``, ``"group"``), for the error.

        Raises:
            InvalidParameterError: If it isn't.
        """
        if not re.fullmatch(r"[0-9a-f]{32}", value):
            raise InvalidParameterError(
                f"Invalid {kind} id {value!r}: expected 32 lowercase hexadecimal "
                "characters."
            )
