"""Pagination for /query requests: parallel for features, sequential for aggregates."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from archibald.exceptions import LayerCapabilityError
from archibald.models.fields_result import FieldsResult

if TYPE_CHECKING:
    from archibald.operations.query.base import BaseQueryOperation


def count_params(params: dict) -> dict:
    """Turn feature query params into a count request over the same rows.

    Drops params that only page, order or shape the output, or that select
    a competing response mode; they arrive only through legacy extras.

    Args:
        params: Feature query parameters.

    Returns:
        The params with returnCountOnly set and the format forced to JSON.
    """
    not_for_count = {
        # paging and ordering
        "orderByFields",
        "resultOffset",
        "resultRecordCount",
        "resultType",
        "resultPaginationToken",
        "returnExceededLimitFeatures",
        # geometry output shaping
        "returnGeometry",
        "outSR",
        "maxAllowableOffset",
        "geometryPrecision",
        "returnZ",
        "returnM",
        "multipatchOption",
        "quantizationParameters",
        "returnCentroid",
        "returnTrueCurves",
        "returnEnvelope",
        # competing response modes
        "returnIdsOnly",
        "returnExtentOnly",
        "returnUniqueIdsOnly",
        "outStatistics",
        "groupByFieldsForStatistics",
        "havingClause",
    }
    kept = {k: v for k, v in params.items() if k not in not_for_count}
    return {**kept, "returnCountOnly": "true", "f": "json"}


async def fetch_aggregate_pages(
    op: BaseQueryOperation, params: dict
) -> tuple[FieldsResult, list[dict]]:
    """Fetch every row of an aggregated query, paging one page at a time.

    The number of aggregated rows isn't known up front, so pages follow
    exceededTransferLimit sequentially, each starting where the last ended.
    A page that comes back empty ends paging even if the flag is still set.

    Args:
        op: The operation whose layer is queried.
        params: Aggregated query parameters, with a deterministic
            orderByFields and no resultOffset.

    Returns:
        The first page's field definitions (empty when the response has
        none) and all rows, in server order.

    Raises:
        LayerCapabilityError: If the first page is truncated and the layer
            can't page aggregated queries.
    """
    data = await op._post(params)
    fields = FieldsResult(fields=data.get("fields", []))
    features = list(data.get("features", []))
    if (
        _exceeded_transfer_limit(data)
        and not await op._layer.supports_pagination_on_aggregated_queries()
    ):
        raise LayerCapabilityError(
            f"Layer {op._layer._layer_path} can't page aggregated queries, so "
            "the results would be truncated. Narrow the where clause."
        )
    while _exceeded_transfer_limit(data) and data.get("features"):
        data = await op._post({**params, "resultOffset": len(features)})
        features.extend(data.get("features", []))
    return fields, features


async def fetch_pages(op: BaseQueryOperation, params: dict) -> list[dict]:
    """Fetch every feature in the requested window, paging in parallel.

    The window runs from resultOffset (default 0) to resultOffset +
    resultRecordCount, or to the end of the matching rows when no
    resultRecordCount was given. Only when the first page reports
    exceededTransferLimit and falls short of the window is the rest fetched.

    Args:
        op: The operation whose layer is queried.
        params: Feature query parameters for the first page.

    Returns:
        All features in the window, in server order.
    """
    first_data = await op._post(params)
    features = first_data.get("features", [])
    limit = params.get("resultRecordCount")
    if not _exceeded_transfer_limit(first_data) or (
        limit is not None and len(features) >= limit
    ):
        return features

    max_record_count = await op._layer.max_record_count()
    total_count = (await op._post(count_params(params))).get("count", 0)
    pages = _remaining_pages(
        start=params.get("resultOffset", 0),
        limit=limit,
        fetched=len(features),
        total_count=total_count,
        max_record_count=max_record_count,
    )
    return features + await _fetch_parallel(op, params, pages)


def _exceeded_transfer_limit(data: dict) -> bool:
    """Whether a response says more rows matched than it returned.

    JSON responses set the flag at the top level; GeoJSON responses set it
    under ``properties``.

    Args:
        data: Response JSON.

    Returns:
        True if either location sets exceededTransferLimit.
    """
    return bool(
        data.get("exceededTransferLimit")
        or data.get("properties", {}).get("exceededTransferLimit")
    )


async def _fetch_parallel(
    op: BaseQueryOperation, params: dict, pages: list[tuple[int, int]]
) -> list[dict]:
    """Fetch pages concurrently and concatenate their features in page order.

    Args:
        op: The operation whose layer is queried.
        params: Feature query parameters shared by every page.
        pages: (resultOffset, resultRecordCount) for each page.

    Returns:
        The pages' features, in the order of pages.
    """
    results: list[list[dict]] = [[] for _ in pages]

    async def fetch(idx: int, offset: int, count: int) -> None:
        data = await op._post(
            {**params, "resultOffset": offset, "resultRecordCount": count}
        )
        results[idx] = data.get("features", [])

    async with anyio.create_task_group() as tg:
        for idx, (offset, count) in enumerate(pages):
            tg.start_soon(fetch, idx, offset, count)

    return [feature for page in results for feature in page]


def _remaining_pages(
    *,
    start: int,
    limit: int | None,
    fetched: int,
    total_count: int,
    max_record_count: int,
) -> list[tuple[int, int]]:
    """Plan the pages that fill the rest of the window after the first page.

    Pages are sized by the first page (capped at maxRecordCount), and the
    last page is trimmed to the window's end.

    Args:
        start: The window's first row (resultOffset).
        limit: The window's size (resultRecordCount), or None for all rows.
        fetched: Rows the first page returned.
        total_count: Rows matching the filter.
        max_record_count: The layer's maxRecordCount.

    Returns:
        (resultOffset, resultRecordCount) for each remaining page.
    """
    page_size = min(fetched, max_record_count) or max_record_count
    end = total_count if limit is None else min(total_count, start + limit)
    return [
        (offset, min(page_size, end - offset))
        for offset in range(start + fetched, end, page_size)
    ]
