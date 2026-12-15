"""Shims that keep deprecated 1.x call styles working until 2.0."""

from __future__ import annotations

import abc
import functools
import inspect
import os
import warnings
from collections.abc import Callable, Coroutine
from contextvars import ContextVar, Token
from typing import Any, ParamSpec, TypeVar, cast

from archibald.models._literals import DistanceUnit
from archibald.serializers._query import ESRI_DISTANCE_UNITS

P = ParamSpec("P")
R = TypeVar("R")
AsyncF = TypeVar("AsyncF", bound=Callable[..., Coroutine[Any, Any, Any]])

# Frames a deprecation warning skips: archibald's own, and ABCMeta.__new__,
# which runs __init_subclass__ for subclasses of an ABC (BaseService).
# skip_file_prefixes never matches a prefix as long as the whole filename, so
# abc is named without its extension, and, frozen, by "<frozen " ("<frozen abc>").
_SKIPPED_FILES = (
    os.path.dirname(os.path.abspath(__file__)) + os.sep,
    "<frozen ",
    os.path.splitext(abc.ABCMeta.__new__.__code__.co_filename)[0],
)
_in_deprecated_call: ContextVar[bool] = ContextVar("_in_deprecated_call", default=False)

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


def warn_deprecated(message: str) -> None:
    """Emit a DeprecationWarning at the first line outside archibald.

    Python shows a DeprecationWarning by default only when it is attributed
    to the caller's own code, so archibald's frames are skipped whatever the
    call depth (a constructor reached through ``from_url()``, say), and so is
    ``ABCMeta``'s, which a subclass statement goes through.

    Args:
        message: The warning text.
    """
    warnings.warn(message, DeprecationWarning, skip_file_prefixes=_SKIPPED_FILES)


def deprecated_class_entry(func: Callable[P, R]) -> Callable[P, R]:
    """Warn that a deprecated class is in use, once per outermost call.

    For the constructors and factory classmethods of the 1.x classes. The
    message is the owning class's ``_deprecation_message`` (the class of
    ``self``, or ``cls``). Deprecated classes built inside the call, such as
    the service ``FeatureLayer.from_url()`` builds, don't warn again.

    Args:
        func: The method, sync or async; ``self`` or ``cls`` first.

    Returns:
        A wrapper that keeps the method's signature.
    """

    def enter(owner: Any) -> Token[bool] | None:
        if _in_deprecated_call.get():
            return None
        cls = owner if isinstance(owner, type) else type(owner)
        warn_deprecated(cls._deprecation_message)
        return _in_deprecated_call.set(True)

    def leave(token: Token[bool] | None) -> None:
        if token is not None:
            _in_deprecated_call.reset(token)

    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            token = enter(args[0])
            try:
                return await func(*args, **kwargs)
            finally:
                leave(token)

        return cast(Callable[P, R], async_wrapper)

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> R:
        token = enter(args[0])
        try:
            return func(*args, **kwargs)
        finally:
            leave(token)

    return cast(Callable[P, R], wrapper)


def warn_if_user_subclass(cls: type) -> None:
    """Warn that *cls* subclasses a deprecated class, unless archibald defines it.

    For ``__init_subclass__`` of the 1.x classes, with the parent's
    ``_deprecation_message``.

    Args:
        cls: The new subclass.
    """
    if cls.__module__ != "archibald" and not cls.__module__.startswith("archibald."):
        warn_deprecated(cls._deprecation_message)  # type: ignore[attr-defined]


def deprecate_legacy_layer_args(func: Callable[P, R]) -> Callable[P, R]:
    """Accept the 1.x ``(client, service_path, layer_id)`` layer constructor.

    For ``FeatureLayer.__init__`` / ``MapLayer.__init__``, which now take
    ``(service, layer_id)``. A call is legacy if it passes ``client`` or
    ``service_path`` by keyword, or a ``str`` second positional (the new
    second argument is an int). A legacy call builds the class's
    ``_service_class`` from ``client`` and ``service_path``; other calls pass
    through unchanged. The class's own deprecation warning covers both.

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

        service = self._service_class(
            bound.arguments["client"], bound.arguments["service_path"]
        )
        return call(self, service, bound.arguments["layer_id"])

    return cast(Callable[P, R], wrapper)


def deprecate_positional(*names: str) -> Callable[[AsyncF], AsyncF]:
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

    def decorator(func: AsyncF) -> AsyncF:
        call: Callable[..., Coroutine[Any, Any, Any]] = func

        @functools.wraps(func)
        async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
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

        return cast(AsyncF, wrapper)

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
