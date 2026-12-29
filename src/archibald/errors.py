from __future__ import annotations

import functools
import warnings
from collections.abc import Awaitable, Sequence
from typing import TYPE_CHECKING, Any, Callable, TypeVar

import anyio
import httpx

from archibald.exceptions import (
    AddressNotFoundError,
    ArcGISError,
    AuthorizationError,
    NotFoundError,
    ServiceError,
    TokenExpiredError,
    TokenMissingError,
)

if TYPE_CHECKING:
    from archibald.models.edit_result_item import EditResultItem

T = TypeVar("T")
R = TypeVar("R")


def parse_esri_error(response: httpx.Response) -> ArcGISError | None:
    """Parse an ESRI error envelope from a 200 response body.

    Returns the appropriate ArcGISError subclass if an error envelope is
    present, or None if the response body contains no error key. A locator
    reports a reverse geocode that finds nothing as a 400, told apart from
    other 400s only by its details; it becomes AddressNotFoundError.
    """
    body = response.json()
    error = body.get("error")
    if error is None:
        return None

    code = error.get("code", -1)
    message = error.get("message", "Unknown error")
    details = error.get("details", [])
    code_map: dict[int, type[ArcGISError]] = {
        403: AuthorizationError,
        404: NotFoundError,
        498: TokenExpiredError,
        499: TokenMissingError,
    }
    exc_class = code_map.get(code, ServiceError)
    if code == 400 and "unable to find address" in str(details).lower():
        exc_class = AddressNotFoundError

    return exc_class(code=code, message=message, details=details, raw_response=body)


def is_outcome_unknown(exc: Exception) -> bool:
    """Whether a failed request may still have been applied by the server.

    True when the request may have reached the server before failing: a
    transport error other than a failure to connect or acquire a connection, a
    5xx HTTP status, a response that could not be parsed, or a TimeoutError
    from waiting on a server-side job (e.g. ``anyio.fail_after`` while
    polling). False for local errors and for failures that happen before the
    request is sent or that the server definitively rejected (4xx).

    Args:
        exc: Exception raised while sending the request or reading its response.

    Returns:
        True if the outcome of the request is unknown.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return False
    return isinstance(exc, (httpx.TransportError, ValueError, KeyError, TimeoutError))


def failed_items(
    exc: Exception,
    object_ids: list[int],
    *,
    outcome_unknown: bool,
    status_url: str | None = None,
) -> list[EditResultItem]:
    """Build one failed EditResultItem per ID from a single request failure.

    .. deprecated::
        Internal to applyEdits and attachments; will be removed in 2.0. Use
        ``failure_error`` for the error dict.

    Args:
        exc: Exception raised by the request.
        object_ids: ID to report on each item, one item per ID.
        outcome_unknown: Whether the server may have applied the request
            anyway; ignored for ESRI error envelopes.
        status_url: Async job status URL to report on each item, if any.

    Returns:
        List of ``success=False`` items in ``object_ids`` order, each carrying
        the error dict from ``failure_error``.
    """
    from archibald.models.edit_result_item import EditResultItem

    warnings.warn(
        "failed_items is deprecated and will be removed in 2.0.",
        DeprecationWarning,
        stacklevel=2,
    )
    return [
        EditResultItem._from_exception(
            exc, object_id=oid, outcome_unknown=outcome_unknown, status_url=status_url
        )
        for oid in object_ids
    ]


def failure_error(
    exc: BaseException,
    *,
    outcome_unknown: bool,
    status_url: str | None = None,
) -> dict:
    """Build the error dict reported for a request that failed.

    An ArcGISError carrying an ESRI error envelope (``raw_response`` with an
    ``"error"`` key) means the server rejected the request, so its error dict
    is returned. Anything else, including an ArcGISError whose
    ``raw_response`` is missing or is not an envelope (e.g. an async job's
    status body), gets a dict mirroring ESRI's ``code``/``description`` shape
    plus ``exception`` (the exception class name) and ``outcome_unknown``.
    ``status_url``, when given, is added in both cases; the envelope itself is
    never modified.

    Args:
        exc: Exception raised by the request.
        outcome_unknown: Whether the server may have applied the request
            anyway; ignored for ESRI error envelopes.
        status_url: Async job status URL to report, if any.

    Returns:
        The error dict.
    """
    envelope = exc.raw_response if isinstance(exc, ArcGISError) else None
    if envelope is not None and "error" in envelope:
        error = envelope["error"]
        if status_url is not None:
            error = {**error, "status_url": status_url}
        return error
    error = {
        "code": getattr(exc, "code", -1),
        "description": str(exc) or type(exc).__name__,
        "exception": type(exc).__name__,
        "outcome_unknown": outcome_unknown,
    }
    if status_url is not None:
        error["status_url"] = status_url
    return error


async def fetch_all_or_raise(
    fetch: Callable[[T], Awaitable[R]],
    items: Sequence[T],
    *,
    describe: Callable[[int, T], str],
) -> list[R]:
    """Fetch every item concurrently; the first failure cancels the rest.

    Raises the failure itself rather than the ExceptionGroup a task group
    would, so callers can catch it by type. Nothing here limits how many run
    at once; the client's request limiter does.

    For reads only: cancelling an edit can leave its outcome unknown, so
    applyEdits and attachments report failures per item instead.

    Args:
        fetch: Fetches one item.
        items: What to fetch.
        describe: Names an item, given its position and the item, for the
            note on a failure: "While fetching <description>".

    Returns:
        The results, in the order of *items*.

    Raises:
        Exception: The first failing fetch's error, with its original type
            and a note naming the item.
    """
    results: dict[int, R] = {}
    error: Exception | None = None

    async def run(idx: int, item: T, scope: anyio.CancelScope) -> None:
        nonlocal error
        try:
            results[idx] = await fetch(item)
        except Exception as exc:
            if error is None:
                exc.add_note(f"While fetching {describe(idx, item)}")
                error = exc
                scope.cancel()

    async with anyio.create_task_group() as tg:
        for idx, item in enumerate(items):
            tg.start_soon(run, idx, item, tg.cancel_scope)

    if error is not None:
        raise error
    return [results[idx] for idx in range(len(items))]


def handle_esri_errors(func: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator that raises typed exceptions for ESRI error envelopes.

    Expects the wrapped coroutine to return an httpx.Response. If the
    response body contains an ESRI error envelope, the appropriate
    ArcGISError subclass is raised. Responses without an error envelope
    are returned unchanged.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        """Invoke the wrapped coroutine and raise on any ESRI error envelope."""
        response: httpx.Response = await func(*args, **kwargs)
        exc = parse_esri_error(response)
        if exc is not None:
            raise exc
        return response

    return wrapper
