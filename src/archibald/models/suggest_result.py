"""SuggestResult: the suggestions a locator gave for some text."""

from __future__ import annotations

from dataclasses import dataclass, fields

import pandas as pd

from archibald.models.suggestion import Suggestion


@dataclass(frozen=True)
class SuggestResult:
    """The suggestions a locator returned.

    Attributes:
        suggestions: The suggestions, in the locator's order; empty when
            nothing matches.
    """

    suggestions: tuple[Suggestion, ...]

    def to_frame(self) -> pd.DataFrame:
        """Return the suggestions as a pandas DataFrame.

        Returns:
            DataFrame with one row per suggestion, in the locator's order, and
            one column per ``Suggestion`` attribute, even when there are no
            suggestions.
        """
        return pd.DataFrame(
            [vars(suggestion) for suggestion in self.suggestions],
            columns=[field.name for field in fields(Suggestion)],
        )
