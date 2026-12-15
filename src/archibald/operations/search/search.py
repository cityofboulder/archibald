"""SearchOperation: execute an item search against a portal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.errors import fetch_all_or_raise
from archibald.exceptions import (
    ConfigurationError,
    InvalidParameterError,
    TruncatedResponseError,
)
from archibald.models.item_info import ItemInfo
from archibald.models.search_result import SearchResult

if TYPE_CHECKING:
    from archibald.operations.search._filter import SearchQueryFilter
    from archibald.portal.portal import Portal


class SearchOperation:
    """Execute an item search on a Portal.

    Holds a reference to its owning portal to access the client, portal root
    and organization id. Instantiated once at Portal.__init__ time.
    """

    # Portals count and return no more than this many hits.
    _MAX_HITS = 10_000
    _PAGE_SIZE = 100

    def __init__(self, portal: Portal) -> None:
        self._portal = portal
        self._endpoint = f"{portal._portal_url}/sharing/rest/search"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self, query_filter: SearchQueryFilter, *, limit: int | None
    ) -> SearchResult:
        """Search the portal's items.

        Args:
            query_filter: What to search for, already validated.
            limit: The most items to return, 1 to 10,000. None returns every
                match.

        Returns:
            The items found, and how many matched in all.

        Raises:
            InvalidParameterError: If *limit* is out of range, or a group id
                isn't 32 lowercase hex characters.
            ConfigurationError: If the search is limited to the portal's
                organization and the portal reports none.
            TruncatedResponseError: If *limit* is None and the portal can't
                return every match.
        """
        if limit is not None and not 1 <= limit <= self._MAX_HITS:
            raise InvalidParameterError(
                f"Invalid limit {limit}: expected 1 to {self._MAX_HITS:,}, or None for "
                "every match."
            )
        for group_id in query_filter.group_ids or ():
            self._portal._validate_id(group_id, "group")
        query = await self._resolve_search_query(query_filter)
        return await self._fetch_search_hits(query, limit)

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _fetch_search_hits(self, query: str, limit: int | None) -> SearchResult:
        """Return the first *limit* hits for *query*, best match first.

        The first page's total says which pages are left; those are fetched
        concurrently and kept in page order.

        Raises:
            TruncatedResponseError: If *limit* is None and the portal can't
                return every hit.
            Exception: The first failing page's error, with its original type
                and a note naming the page's hits. The remaining pages are
                cancelled.
        """
        size = self._PAGE_SIZE
        first = await self._get_page(
            query, start=1, num=size if limit is None else min(size, limit)
        )
        total = first["total"]
        if limit is None and total >= self._MAX_HITS:
            raise TruncatedResponseError(
                f"The search matches {self._MAX_HITS:,} or more items, and a portal "
                "returns no more than that. Narrow the search or pass a limit."
            )

        wanted = total if limit is None else min(limit, total)

        def page_size(start: int) -> int:
            return min(size, wanted - start + 1)

        async def fetch(start: int) -> dict:
            return await self._get_page(query, start=start, num=page_size(start))

        rest = await fetch_all_or_raise(
            fetch,
            range(1 + size, wanted + 1, size),
            describe=lambda _, start: (
                f"search hits {start}-{start + page_size(start) - 1} of "
                f"{wanted} from {self._endpoint}"
            ),
        )
        return SearchResult(
            items=tuple(
                ItemInfo._from_esri(entry)
                for page in (first, *rest)
                for entry in page["results"]
            ),
            total=total,
        )

    async def _get_page(self, query: str, *, start: int, num: int) -> dict:
        """Return the JSON of one page: *num* hits from the 1-based *start*."""
        response = await self._portal._client.get(
            endpoint=self._endpoint, params={"q": query, "start": start, "num": num}
        )
        return response.json()

    async def _resolve_search_query(self, query_filter: SearchQueryFilter) -> str:
        """Return the search string, with the organization limit unless it's off.

        Args:
            query_filter: What to search for.

        Raises:
            ConfigurationError: If the limit applies and the portal reports no
                organization.
        """
        query = query_filter.build()
        if query_filter.outside_org:
            return query

        org_id = await self._portal.org_id()
        if org_id is None:
            raise ConfigurationError(
                f"{self._portal._portal_url} reports no organization to search. Use "
                "an organization's portal URL (https://org.maps.arcgis.com), or pass "
                "outside_org=True to search everything the portal can see."
            )
        org_clause = f"orgid:{org_id}"
        return f"{query} AND {org_clause}" if query else org_clause
