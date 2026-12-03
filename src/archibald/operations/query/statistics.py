"""QueryStatisticsOperation: statistics over the rows a filter matches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import StatisticType, validate_literal_values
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
        stats: dict[str, tuple[str, StatisticType]],
        group_by: list[str] | str | None,
        having: str | None,
    ) -> StatisticsResult:
        """Compute statistics over the matching rows, optionally per group.

        Group-by fields that ArcGIS Enterprise renames on joined layers come
        back under their requested names.

        Args:
            query_filter: Rows to match, validated without layer metadata.
            stats: Output name → (field, statistic).
            group_by: Field names to group by, as a list or a comma-separated
                string, or None.
            having: HAVING clause over the groups, or None.

        Returns:
            StatisticsResult with one row per group (one row when ungrouped).

        Raises:
            InvalidParameterError: If stats, group_by or having fails
                ``_resolve_stats``.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
            LayerCapabilityError: If the results are truncated and the layer
                can't page aggregated queries.
        """
        stats, group_fields = await self._resolve_stats(stats, group_by, having)
        params = {
            **await self._resolve_filter(query_filter),
            **statistics_params(stats, group_fields, having),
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
                response_fields, await self._layer.fields(), stats, group_fields
            ),
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _resolve_stats(
        self,
        stats: dict[str, tuple[str, StatisticType]],
        group_by: list[str] | str | None,
        having: str | None,
    ) -> tuple[dict[str, tuple[str, StatisticType]], list[str]]:
        """Validate stats, group_by and having, and normalize group_by to a list.

        Args:
            stats: Output name → (field, statistic).
            group_by: Field names, as a list or a comma-separated string, or
                None.
            having: HAVING clause, or None.

        Returns:
            The stats and the group-by field names (empty when ungrouped).

        Raises:
            InvalidParameterError: If stats is not a non-empty dict.
            InvalidParameterError: If a stats value is not a (field,
                statistic) tuple.
            InvalidParameterError: If a statistic is unknown.
            InvalidParameterError: If stats or group_by names unknown fields.
            InvalidParameterError: If ``avg``, ``stddev``, ``sum`` or ``var``
                is on a non-numeric field.
            InvalidParameterError: If group_by is ``"*"``.
            InvalidParameterError: If an output name equals a group-by field.
            InvalidParameterError: If an output name matches the name ArcGIS
                Enterprise gives a qualified group-by field on joined layers.
            InvalidParameterError: If having is given without group_by.
        """
        if not isinstance(stats, dict) or not stats:
            raise InvalidParameterError(
                "stats must be a non-empty dict of output name → (field, statistic)."
            )
        for name, spec in stats.items():
            if not isinstance(spec, tuple) or len(spec) != 2:
                raise InvalidParameterError(
                    f"stats[{name!r}] must be a (field, statistic) tuple, got {spec!r}."
                )
        validate_literal_values(
            [statistic for _, statistic in stats.values()], StatisticType, "statistic"
        )
        await self._resolve_out_fields([field for field, _ in stats.values()])

        numeric_only = {"avg", "stddev", "sum", "var"}
        numeric_types = {
            "esriFieldTypeBigInteger",
            "esriFieldTypeDouble",
            "esriFieldTypeInteger",
            "esriFieldTypeOID",
            "esriFieldTypeSingle",
            "esriFieldTypeSmallInteger",
        }
        field_types = (await self._layer.fields()).field_type_map
        for name, (field, statistic) in stats.items():
            if statistic in numeric_only and field_types[field] not in numeric_types:
                raise InvalidParameterError(
                    f"stats[{name!r}]: {statistic!r} needs a numeric field, but "
                    f"{field!r} is {field_types[field]}. Use 'count', 'min' or "
                    "'max' on non-numeric fields."
                )

        if group_by == "*":
            raise InvalidParameterError(
                "group_by can't be '*'. Name a narrower set of fields."
            )
        group_fields = (
            (await self._resolve_out_fields(group_by)).split(",") if group_by else []
        )

        for name in stats:
            if name in group_fields:
                raise InvalidParameterError(
                    f"Output name {name!r} is also a group_by field. Rename the output."
                )
            for field in group_fields:
                pattern = group_by_rename_pattern(field)
                if pattern is not None and pattern.fullmatch(name):
                    raise InvalidParameterError(
                        f"Output name {name!r} can clash with group_by field "
                        f"{field!r}: ArcGIS Enterprise returns qualified group-by "
                        "fields on joined layers as '<letter>_<name>', and the "
                        "clash drops values. Rename the output."
                    )

        if having is not None and not group_fields:
            raise InvalidParameterError("having needs group_by: it filters groups.")
        return stats, group_fields
