"""Shims that keep deprecated 1.x call styles working until 2.0."""

from __future__ import annotations

import functools
import inspect
import warnings
from collections.abc import Callable, Coroutine
from typing import Any, ParamSpec, TypeVar, cast

from archibald.models._literals import DistanceUnit
from archibald.serializers._query import ESRI_DISTANCE_UNITS

P = ParamSpec("P")
R = TypeVar("R")

QUERY_KWARG_REPLACEMENTS = {
    "outFields": "use out_fields",
    "returnGeometry": "use return_geometry",
    "outSR": "use out_sr",
    "inSR": "use in_sr",
    "spatialRel": "use spatial_rel with simple names, e.g. 'intersects'",
    "relationParam": "use relation_param with spatial_rel='relation'",
    "geometryType": "drop it; it's inferred from geometry",
    "orderByFields": "use order_by",
    "resultOffset": "use result_offset",
    "resultRecordCount": "use result_record_count",
}


def deprecate_legacy_client_args(func: Callable[P, R]) -> Callable[P, R]:
    """Accept ArchieClient's 1.x positional order, with a warning.

    In 1.x, ``base_url`` came first; now ``auth`` does and the rest are
    keyword-only. A ``str`` first positional marks a legacy call: every
    positional arg maps onto its 1.x name, in order, and one
    ``DeprecationWarning`` names them. Other calls pass through unchanged.

    Args:
        func: ``ArchieClient.__init__``.

    Returns:
        A wrapper that keeps the method's signature.
    """
    names = (
        "base_url",
        "auth",
        "timeout",
        "max_concurrent_requests",
        "max_concurrent_jobs",
        "job_timeout",
        "use_server_async",
        "max_batch_bytes",
    )
    call: Callable[..., R] = func

    @functools.wraps(func)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> R:
        if not args or not isinstance(args[0], str):
            return call(self, *args, **kwargs)

        if len(args) > len(names):
            raise TypeError(
                f"{func.__qualname__}() takes from 1 to "
                f"{len(names) + 1} positional arguments but "
                f"{len(args) + 1} were given"
            )

        mapped = dict(zip(names, args))
        for name in mapped:
            if name in kwargs:
                raise TypeError(
                    f"{func.__qualname__}() got multiple values for argument '{name}'"
                )

        warnings.warn(
            f"Passing {', '.join(mapped)} to ArchieClient() positionally is "
            "deprecated and will be removed in 2.0; pass auth first and base_url "
            "by keyword.",
            DeprecationWarning,
            stacklevel=2,
        )
        return call(self, **mapped, **kwargs)

    return cast(Callable[P, R], wrapper)


def deprecate_legacy_layer_args(func: Callable[P, R]) -> Callable[P, R]:
    """Accept the 1.x ``(client, service_path, layer_id)`` layer constructor, with a warning.

    For ``FeatureLayer.__init__`` / ``MapLayer.__init__``, which now take
    ``(service, layer_id)``. A call is legacy if it passes ``client`` or
    ``service_path`` by keyword, or a ``str`` second positional (the new
    second argument is an int). A legacy call builds the class's
    ``_service_class`` from ``client`` and ``service_path`` and warns once;
    other calls pass through unchanged.

    Args:
        func: The compat layer class's ``__init__``.

    Returns:
        A wrapper that keeps the method's signature.

    Raises:
        TypeError: From the wrapper, if a legacy call's arguments don't bind
            to ``(client, service_path, layer_id)``.
    """
    legacy = inspect.Signature(
        [
            inspect.Parameter(name, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            for name in ("client", "service_path", "layer_id")
        ]
    )
    call: Callable[..., R] = func

    @functools.wraps(func)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> R:
        is_legacy = (
            "client" in kwargs
            or "service_path" in kwargs
            or (len(args) >= 2 and isinstance(args[1], str))
        )
        if not is_legacy:
            return call(self, *args, **kwargs)

        try:
            bound = legacy.bind(*args, **kwargs)
        except TypeError as exc:
            raise TypeError(f"{func.__qualname__}(): {exc}") from None

        name = type(self).__name__
        warnings.warn(
            f"Passing client and service_path to {name}() is deprecated and will "
            f"be removed in 2.0; use Layer(Service(client, service_path), layer_id).",
            DeprecationWarning,
            stacklevel=2,
        )
        service = self._service_class(
            bound.arguments["client"], bound.arguments["service_path"]
        )
        return call(self, service, bound.arguments["layer_id"])

    return cast(Callable[P, R], wrapper)


def deprecate_positional(
    *names: str,
) -> Callable[
    [Callable[P, Coroutine[Any, Any, R]]], Callable[P, Coroutine[Any, Any, R]]
]:
    """Accept legacy positional args for keyword-only params, with a warning.

    For an async method whose first parameter after ``self`` stays
    positional. Extra positional args map onto ``names`` in order and are
    passed by keyword; any such arg raises one ``DeprecationWarning`` naming
    them all.

    Args:
        *names: The keyword-only params that were positional in 1.x, in their
            old order.

    Returns:
        A decorator that keeps the method's signature.
    """

    def decorator(
        func: Callable[P, Coroutine[Any, Any, R]],
    ) -> Callable[P, Coroutine[Any, Any, R]]:
        call: Callable[..., Coroutine[Any, Any, R]] = func

        @functools.wraps(func)
        async def wrapper(self: Any, *args: Any, **kwargs: Any) -> R:
            leading, legacy = args[:1], args[1:]
            if len(legacy) > len(names):
                raise TypeError(
                    f"{func.__name__}() takes from 1 to {len(names) + 2} positional "
                    f"arguments but {len(args) + 1} were given"
                )

            mapped = dict(zip(names, legacy))
            for name in mapped:
                if name in kwargs:
                    raise TypeError(
                        f"{func.__name__}() got multiple values for argument '{name}'"
                    )

            if mapped:
                warnings.warn(
                    f"Passing {', '.join(mapped)} to {func.__name__}() positionally "
                    "is deprecated and will be removed in 2.0; pass "
                    f"{'it' if len(mapped) == 1 else 'them'} by keyword.",
                    DeprecationWarning,
                    stacklevel=2,
                )
            return await call(self, *leading, **mapped, **kwargs)

        return cast(Callable[P, Coroutine[Any, Any, R]], wrapper)

    return decorator


def deprecate_renamed_kwargs(
    name: str, **renames: str
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Accept renamed kwargs under their 1.x names, with a warning.

    For a sync callable. Each old name in ``renames`` is passed on under its
    new name, and one ``DeprecationWarning`` names every old one used.

    Args:
        name: Name of the public callable, for messages.
        **renames: Old kwarg names mapped to their new names.

    Returns:
        A decorator that keeps the callable's signature.

    Raises:
        TypeError: From the wrapper, if a call gives both an old name and its
            new one.
    """

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        call: Callable[..., R] = func

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> R:
            legacy = {old: kwargs.pop(old) for old in renames if old in kwargs}
            for old, value in legacy.items():
                new = renames[old]
                if new in kwargs:
                    raise TypeError(
                        f"{name}() got values for both '{old}' and its "
                        f"replacement '{new}'"
                    )
                kwargs[new] = value

            warn_replaced_kwargs(
                name,
                legacy,
                {old: f"use {new}" for old, new in renames.items()},
                stacklevel=2,
            )
            return call(*args, **kwargs)

        return cast(Callable[P, R], wrapper)

    return decorator


def resolve_legacy_units(
    method: str, units: DistanceUnit | None, *, stacklevel: int
) -> DistanceUnit | None:
    """Map an ESRI distance unit name to its simple name, with a warning.

    Args:
        method: Name of the public method, for the message.
        units: The caller's units.
        stacklevel: Stack level of the caller to blame, counted from the
            function calling this one.

    Returns:
        The simple unit name, or units unchanged if it isn't an ESRI name.
    """
    simple = next((k for k, v in ESRI_DISTANCE_UNITS.items() if v == units), None)
    if simple is None:
        return units
    warnings.warn(
        f"Passing units={units!r} to {method}() is deprecated and will be "
        f"removed in 2.0; pass units={simple!r}.",
        DeprecationWarning,
        stacklevel=stacklevel + 1,
    )
    return cast(DistanceUnit, simple)


def warn_replaced_kwargs(
    name: str, kwargs: dict, replacements: dict[str, str], *, stacklevel: int
) -> None:
    """Warn once about every kwarg that has a named replacement.

    Args:
        name: Name of the public callable, for the message.
        kwargs: The caller's kwargs.
        replacements: Deprecated kwarg names mapped to advice on what to
            use instead (e.g. ``"use order_by"``).
        stacklevel: Stack level of the caller to blame, counted from the
            function calling this one.
    """
    replaced = [f"{key} ({replacements[key]})" for key in kwargs if key in replacements]
    if replaced:
        warnings.warn(
            f"These {name}() kwargs are deprecated and will be removed in "
            f"2.0: {', '.join(replaced)}.",
            DeprecationWarning,
            stacklevel=stacklevel + 1,
        )
