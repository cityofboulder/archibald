"""Shims that keep deprecated 1.x call styles working until 2.0."""

from __future__ import annotations

import functools
import warnings
from collections.abc import Callable, Coroutine
from typing import Any, ParamSpec, TypeVar, cast

P = ParamSpec("P")
R = TypeVar("R")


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
