"""QueryCountOperation: count the rows a filter matches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.operations.query.base import BaseQueryOperation

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter


class QueryCountOperation(BaseQueryOperation):
    """Count matching rows on a BaseLayer with returnCountOnly.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, query_filter: QueryFilter) -> int:
        """Count the rows the filter matches.

        Args:
            query_filter: Rows to match, validated without layer metadata.

        Returns:
            The number of matching rows.

        Raises:
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
        """
        params = {
            **await self._resolve_filter(query_filter),
            "returnCountOnly": "true",
        }
        return (await self._post(params))["count"]
