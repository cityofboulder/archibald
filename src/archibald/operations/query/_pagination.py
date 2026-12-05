"""Pagination for /query requests: parallel for features, sequential for aggregates."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from archibald.exceptions import TruncatedResponseError
from archibald.models.fields_result import FieldsResult

if TYPE_CHECKING:
    from archibald.operations.query.base import BaseQueryOperation


def ids_params(params: dict) -> dict:
    """Turn feature query params into an ids request over the same rows.

    Keeps the filter, orderByFields and every other row-selecting param, and
    drops params that page or shape the output; most of those arrive only
    through legacy extras. The window is dropped because ids requests honor
    it, so the caller slices the id list instead.

    Args:
        params: Feature query parameters.

    Returns:
        The params with returnIdsOnly set and the format forced to JSON.
    """
    not_for_ids = {
        # paging
        "resultOffset",
        "resultRecordCount",
        "resultType",
        "resultPaginationToken",
        "returnExceededLimitFeatures",
        # output shaping
        "outFields",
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
    }
    kept = {k: v for k, v in params.items() if k not in not_for_ids}
    return {**kept, "returnIdsOnly": "true", "f": "json"}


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
        TruncatedResponseError: If the first page is truncated and the
            layer can't page aggregated queries.
    """
    data = await op._post(params)
    fields = FieldsResult(fields=data.get("fields", []))
    features = list(data.get("features", []))
    if (
        _exceeded_transfer_limit(data)
        and not (await op._layer.query_capabilities()).pagination_on_aggregated_queries
    ):
        raise TruncatedResponseError(
            f"Layer {op._layer._layer_path} can't page aggregated queries, so "
            "the results would be truncated. Narrow the where clause or "
            "spatial filter."
        )
    while _exceeded_transfer_limit(data) and data.get("features"):
        data = await op._post({**params, "resultOffset": len(features)})
        features.extend(data.get("features", []))
    return fields, features


async def fetch_ids(op: BaseQueryOperation, params: dict) -> list[int]:
    """Fetch the object ids an ids request matches, refusing a partial list.

    FeatureServer docs cap ids responses at 1 million (MapServer docs say
    there is no cap), and what a server does past the cap is undocumented.
    A response that sets exceededTransferLimit raises rather than returning
    a partial list; one that truncates without the flag can't be detected.

    Args:
        op: The operation whose layer is queried.
        params: Ids query parameters, with returnIdsOnly set.

    Returns:
        The object ids in server order; empty if none match.

    Raises:
        TruncatedResponseError: If the response sets exceededTransferLimit.
    """
    data = await op._post(params)
    ids = data.get("objectIds") or []
    if _exceeded_transfer_limit(data):
        raise TruncatedResponseError(
            f"Layer {op._layer._layer_path} returned only {len(ids)} of the "
            "matching object ids. Narrow the where clause or spatial filter."
        )
    return ids


async def fetch_pages(op: BaseQueryOperation, params: dict) -> list[dict]:
    """Fetch every feature in the requested window from one snapshot of ids.

    The window runs from resultOffset (default 0) to resultOffset +
    resultRecordCount, or to the end of the matching rows when no
    resultRecordCount was given. A first page that holds the whole window is
    returned as is. Otherwise the first page is discarded, the matching ids
    are fetched in params' order, and the window's ids are fetched in
    parallel chunks. Each row in the snapshot is returned at most once, so
    edits made while paging can't skip or repeat rows; a row deleted after
    the snapshot is simply missing.

    Args:
        op: The operation whose layer is queried.
        params: Feature query parameters for the first page, with
            orderByFields set.

    Returns:
        All features in the window, in orderByFields order.

    Raises:
        TruncatedResponseError: If the server flags the ids response as
            truncated (see ``fetch_ids``), or a single row's response (see
            ``_fetch_chunk``).
    """
    first_data = await op._post(params)
    features = first_data.get("features", [])
    limit = params.get("resultRecordCount")
    if not _exceeded_transfer_limit(first_data) or (
        limit is not None and len(features) >= limit
    ):
        return features

    ids = await fetch_ids(op, ids_params(params))
    start = params.get("resultOffset", 0)
    window = ids[start:] if limit is None else ids[start : start + limit]
    max_record_count = await op._layer.max_record_count()
    chunk_size = min(len(features), max_record_count) or max_record_count
    chunks = [window[i : i + chunk_size] for i in range(0, len(window), chunk_size)]
    chunk_params = {
        k: v
        for k, v in params.items()
        if k not in ("resultOffset", "resultRecordCount")
    }
    return await _fetch_chunks(op, chunk_params, chunks)


async def _fetch_chunk(
    op: BaseQueryOperation, params: dict, chunk: list[int]
) -> list[dict]:
    """Fetch one id chunk, halving it while the server truncates the response.

    A chunk is never larger than maxRecordCount, so exceededTransferLimit on
    it means the server cut the response for transfer size. Each half is
    fetched in turn, so the features stay in the order of the ids.

    Args:
        op: The operation whose layer is queried.
        params: Feature query parameters shared by every chunk, without a
            window.
        chunk: Object ids for the request.

    Returns:
        The chunk's features, in the order of its ids.

    Raises:
        TruncatedResponseError: If the response for a single id is still
            truncated.
    """
    data = await op._post({**params, "objectIds": ",".join(map(str, chunk))})
    if not _exceeded_transfer_limit(data):
        return data.get("features", [])
    if len(chunk) == 1:
        raise TruncatedResponseError(
            f"Layer {op._layer._layer_path} truncated the response for object "
            f"id {chunk[0]}. Reduce the output size (return_geometry=False, "
            "maxAllowableOffset, geometryPrecision or fewer out_fields)."
        )
    mid = len(chunk) // 2
    return [
        *await _fetch_chunk(op, params, chunk[:mid]),
        *await _fetch_chunk(op, params, chunk[mid:]),
    ]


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


async def _fetch_chunks(
    op: BaseQueryOperation, params: dict, chunks: list[list[int]]
) -> list[dict]:
    """Fetch id chunks concurrently and concatenate their features in chunk order.

    Each chunk is sent with params' orderByFields, which servers honor over
    objectIds, so its features come back in the order of its ids.

    Args:
        op: The operation whose layer is queried.
        params: Feature query parameters shared by every chunk, without a
            window.
        chunks: Object ids for each request.

    Returns:
        The chunks' features, in the order of chunks.

    Raises:
        Exception: The first chunk's error, with its original type and a note
            naming the chunk. The remaining chunks are cancelled.
    """
    results: list[list[dict]] = [[] for _ in chunks]
    error: Exception | None = None

    async def fetch(idx: int, chunk: list[int], scope: anyio.CancelScope) -> None:
        nonlocal error
        try:
            features = await _fetch_chunk(op, params, chunk)
        except Exception as exc:
            if error is None:
                exc.add_note(
                    f"While fetching chunk {idx + 1} of {len(chunks)} "
                    f"(object ids {chunk[0]}-{chunk[-1]}) from {op._endpoint}"
                )
                error = exc
                scope.cancel()
            return
        results[idx] = features

    async with anyio.create_task_group() as tg:
        for idx, chunk in enumerate(chunks):
            tg.start_soon(fetch, idx, chunk, tg.cancel_scope)

    if error is not None:
        raise error
    return [feature for chunk in results for feature in chunk]
