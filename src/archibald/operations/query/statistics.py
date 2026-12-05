"""QueryStatisticsOperation: statistics over the rows a filter matches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models.fields_result import FieldsResult
from archibald.models.statistics_result import StatisticsResult
from archibald.operations.query._pagination import fetch_aggregate_pages
from archibald.operations.query.base import BaseQueryOperation
from archibald.serializers._query import (
    group_by_rename_pattern,
    group_by_renames,
    statistics_fields,
    statistics_params,
)

if TYPE_CHECKING:
    from archibald.models.statistics import StatisticSpec
    from archibald.operations.query._filter import QueryFilter


class QueryStatisticsOperation(BaseQueryOperation):
    """Compute statistics on a BaseLayer with outStatistics.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self,
        query_filter: QueryFilter,
        *,
        specs: list[StatisticSpec],
        group_by: list[str] | str | None,
        having: str | None,
    ) -> StatisticsResult:
        """Compute statistics over the matching rows, optionally per group.

        Group-by fields that ArcGIS Enterprise renames on joined layers come
        back under their requested names.

        Args:
            query_filter: Rows to match, validated without layer metadata.
            specs: Statistic specs, validated without layer metadata.
            group_by: Field names to group by, as a list or a comma-separated
                string, or None.
            having: HAVING clause over the groups, or None.

        Returns:
            StatisticsResult with one row per group (one row when ungrouped).

        Raises:
            InvalidParameterError: If specs, group_by or having fails
                ``_resolve_stats``.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
            TruncatedResponseError: If the results are truncated and the
                layer can't page aggregated queries.
        """
        group_fields = await self._resolve_stats(specs, group_by, having)
        params = {
            **await self._resolve_filter(query_filter),
            **statistics_params(specs, group_fields, having),
        }

        response_fields, features = await fetch_aggregate_pages(self, params)

        renames = group_by_renames(response_fields, group_fields)
        rows = [
            {renames.get(k, k): v for k, v in f.get("attributes", {}).items()}
            for f in features
        ]
        response_fields = FieldsResult(
            fields=[
                {**f, "name": renames.get(f["name"], f["name"])}
                for f in response_fields.fields
            ]
        )
        return StatisticsResult(
            rows=rows,
            fields=statistics_fields(
                response_fields, await self._layer.fields(), specs, group_fields
            ),
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _resolve_stats(
        self,
        specs: list[StatisticSpec],
        group_by: list[str] | str | None,
        having: str | None,
    ) -> list[str]:
        """Validate specs, group_by and having against the layer, and normalize group_by.

        Args:
            specs: Statistic specs, validated without layer metadata.
            group_by: Field names, as a list or a comma-separated string, or
                None.
            having: HAVING clause, or None.

        Returns:
            The group-by field names (empty when ungrouped).

        Raises:
            InvalidParameterError: If specs or group_by names unknown fields.
            InvalidParameterError: If group_by names a field more than once.
            InvalidParameterError: If ``avg``, ``stddev``, ``sum``, ``var``
                or ``percentile_continuous`` is on a non-numeric field.
            InvalidParameterError: If group_by is ``"*"``.
            InvalidParameterError: If an output name equals a group-by field.
            InvalidParameterError: If an output name matches the name ArcGIS
                Enterprise gives a qualified group-by field on joined layers.
            InvalidParameterError: If having is given without group_by.
            InvalidParameterError: If having is given with a percentile.
        """
        await self._resolve_field_names(
            list(dict.fromkeys(spec.field for spec in specs))
        )

        numeric_only = {"avg", "percentile_continuous", "stddev", "sum", "var"}
        numeric_types = {
            "esriFieldTypeBigInteger",
            "esriFieldTypeDouble",
            "esriFieldTypeInteger",
            "esriFieldTypeOID",
            "esriFieldTypeSingle",
            "esriFieldTypeSmallInteger",
        }
        field_types = (await self._layer.fields()).field_type_map
        for spec in specs:
            field_type = field_types[spec.field]
            if spec.statistic in numeric_only and field_type not in numeric_types:
                alternatives = (
                    "'percentile_discrete'"
                    if spec.is_percentile
                    else "'count', 'min' or 'max'"
                )
                raise InvalidParameterError(
                    f"stats[{spec.name!r}]: {spec.statistic!r} needs a numeric "
                    f"field, but {spec.field!r} is {field_type}. Use "
                    f"{alternatives} on non-numeric fields."
                )

        if group_by == "*":
            raise InvalidParameterError(
                "group_by can't be '*'. Name a narrower set of fields."
            )
        group_fields = await self._resolve_field_names(group_by) if group_by else []

        for spec in specs:
            if spec.name in group_fields:
                raise InvalidParameterError(
                    f"Output name {spec.name!r} is also a group_by field. "
                    "Rename the output."
                )
            for field in group_fields:
                pattern = group_by_rename_pattern(field)
                if pattern is not None and pattern.fullmatch(spec.name):
                    raise InvalidParameterError(
                        f"Output name {spec.name!r} can clash with group_by field "
                        f"{field!r}: ArcGIS Enterprise returns qualified group-by "
                        "fields on joined layers as '<letter>_<name>', and the "
                        "clash drops values. Rename the output."
                    )

        if having is not None:
            if not group_fields:
                raise InvalidParameterError("having needs group_by: it filters groups.")
            if any(spec.is_percentile for spec in specs):
                raise InvalidParameterError(
                    "having can't be combined with percentile statistics."
                )
        return group_fields
