"""QueryDistinctOperation: distinct value combinations among the rows a filter matches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models.query_result import QueryResult
from archibald.operations.query._pagination import fetch_aggregate_pages
from archibald.operations.query.base import BaseQueryOperation
from archibald.serializers._query import feature_params

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter


class QueryDistinctOperation(BaseQueryOperation):
    """List distinct field values on a BaseLayer with returnDistinctValues.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self, query_filter: QueryFilter, *, fields: list[str] | str
    ) -> QueryResult:
        """List the distinct combinations of fields among the matching rows.

        Never returns geometry: servers either reject distinct with geometry
        or return rows that aren't distinct. Orders by fields, which keeps
        paging deterministic and avoids the object-ID ordering servers reject
        with distinct.

        Args:
            query_filter: Rows to match, validated without layer metadata.
            fields: Field names whose distinct combinations to return, as a
                list or a comma-separated string. The object ID field, and so
                ``"*"``, is rejected: it's distinct on every row.

        Returns:
            QueryResult with one attribute-only row per distinct combination,
            and the requested fields' definitions from the layer.

        Raises:
            InvalidParameterError: If fields fails
                ``_resolve_distinct_fields``.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
            TruncatedResponseError: If the results are truncated and the
                layer can't page aggregated queries.
        """
        out_fields = await self._resolve_distinct_fields(fields)
        params = {
            **await self._resolve_filter(query_filter),
            **feature_params(out_fields, return_geometry=False, out_sr=None),
            "returnDistinctValues": "true",
            "orderByFields": out_fields,
        }

        _, features = await fetch_aggregate_pages(self, params)

        return QueryResult(
            features=features,
            fields=(await self._layer.fields()).filter(names=out_fields.split(",")),
            geojson=False,
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _resolve_distinct_fields(self, fields: list[str] | str) -> str:
        """Normalize fields to a comma-separated string fit for distinct.

        Args:
            fields: Field names, as a list or a comma-separated string.

        Returns:
            Comma-separated field string.

        Raises:
            InvalidParameterError: If fields is ``"*"``.
            InvalidParameterError: If fields contains unknown field names.
            InvalidParameterError: If fields names a field more than once.
            InvalidParameterError: If fields includes the object ID field.
        """
        if fields == "*":
            raise InvalidParameterError(
                "fields can't be '*': it includes the object ID, so every row "
                "is distinct. Name the fields to get distinct values of."
            )
        names = await self._resolve_field_names(fields)
        layer_fields = await self._layer.fields()
        for oid in layer_fields.filter(types="esriFieldTypeOID").names:
            if oid in names:
                raise InvalidParameterError(
                    f"fields can't include the object ID field {oid!r}: it's "
                    "distinct on every row, so every row would come back."
                )
        return ",".join(names)
