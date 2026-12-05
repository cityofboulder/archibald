"""QueryIdsOperation: list the object IDs a filter matches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.operations.query._pagination import fetch_ids
from archibald.operations.query.base import BaseQueryOperation

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter


class QueryIdsOperation(BaseQueryOperation):
    """List matching object IDs on a BaseLayer with returnIdsOnly.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, query_filter: QueryFilter) -> list[int]:
        """List the object IDs of the rows the filter matches.

        Servers return the IDs in no guaranteed order, and ``null`` or ``[]``
        when nothing matches.

        Args:
            query_filter: Rows to match, validated without layer metadata.

        Returns:
            The matching object IDs in ascending order; empty if none match.

        Raises:
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
            TruncatedResponseError: If the server flags the response as
                truncated; see ``fetch_ids``.
        """
        params = {
            **await self._resolve_filter(query_filter),
            "returnIdsOnly": "true",
        }
        return sorted(await fetch_ids(self, params))
