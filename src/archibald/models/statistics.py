"""Statistic specs: what a statistics query computes, per output column."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import StatisticType, validate_literal_values
from archibald.serializers._query import ESRI_PERCENTILE_TYPES

PercentileOrder = Literal["asc", "desc"]

StatisticTuple = (
    tuple[str, StatisticType]
    | tuple[str, StatisticType, float]
    | tuple[str, StatisticType, float, PercentileOrder]
)
"""One ``statistics()`` output: ``(field, statistic)``, or for a percentile
``(field, statistic, value)`` with an optional ``"asc"``/``"desc"`` order."""


@dataclass(frozen=True)
class StatisticSpec:
    """One output of a statistics query, validated without layer metadata.

    Built from a ``StatisticTuple`` as ``StatisticSpec(name, *spec)``.
    Checks against the layer (field existence and type) happen in the
    operation.

    Attributes:
        name: Output column name.
        field: Source field name.
        statistic: Simple-name statistic. An alias resolves here: ``mean``
            becomes ``avg``, and ``median`` becomes ``percentile_discrete``
            with value 0.5.
        value: Percentile in [0, 1]; None for other statistics.
        order: Sort order the percentile is taken in.
    """

    name: str
    field: str
    statistic: StatisticType
    value: float | None = None
    order: PercentileOrder = "asc"

    def __post_init__(self) -> None:
        """Validate the spec without layer metadata.

        Raises:
            InvalidParameterError: If statistic is an ESRI name rather than
                its simple name.
            InvalidParameterError: If statistic is unknown.
            InvalidParameterError: If ``mean`` or ``median`` has a value.
            InvalidParameterError: If a percentile has no value, or its value
                is not a number in [0, 1].
            InvalidParameterError: If order is not ``"asc"`` or ``"desc"``.
            InvalidParameterError: If a non-percentile statistic has a value.
        """
        simple = next(
            (
                k
                for k, v in ESRI_PERCENTILE_TYPES.items()
                if isinstance(self.statistic, str) and v == self.statistic.lower()
            ),
            None,
        )
        if simple is not None:
            raise InvalidParameterError(
                f"stats[{self.name!r}] takes simple names; did you mean "
                f"{simple!r} instead of {self.statistic!r}?"
            )
        validate_literal_values([self.statistic], StatisticType, "statistic")

        aliases = {"mean": ("avg", None), "median": ("percentile_discrete", 0.5)}
        if self.statistic in aliases:
            if self.value is not None:
                raise InvalidParameterError(
                    f"stats[{self.name!r}]: {self.statistic!r} takes no value."
                )
            statistic, value = aliases[self.statistic]
            object.__setattr__(self, "statistic", statistic)
            object.__setattr__(self, "value", value)

        if not self.is_percentile:
            if self.value is not None:
                raise InvalidParameterError(
                    f"stats[{self.name!r}]: {self.statistic!r} takes no value; "
                    "only percentiles do."
                )
            return

        value = self.value
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= 1
        ):
            raise InvalidParameterError(
                f"stats[{self.name!r}]: {self.statistic!r} needs a value in "
                f"[0, 1], got {value!r}."
            )
        validate_literal_values([self.order], PercentileOrder, "order")

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def is_percentile(self) -> bool:
        """Whether this is a percentile statistic."""
        return self.statistic in ESRI_PERCENTILE_TYPES
