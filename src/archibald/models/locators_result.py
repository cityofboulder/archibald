"""LocatorsResult: the locators a portal lists."""

from __future__ import annotations

from dataclasses import dataclass, fields

import pandas as pd

from archibald.models.locator_info import LocatorInfo


@dataclass(frozen=True)
class LocatorsResult:
    """The locators a portal lists for its users to geocode with.

    Attributes:
        items: The locators, in the portal's order; empty when it lists none.
    """

    items: tuple[LocatorInfo, ...]

    def to_frame(self) -> pd.DataFrame:
        """Return the locators as a pandas DataFrame.

        Returns:
            DataFrame with one row per locator, in the portal's order, and
            one column per ``LocatorInfo`` attribute, even when there are no
            locators.
        """
        return pd.DataFrame(
            [vars(item) for item in self.items],
            columns=[field.name for field in fields(LocatorInfo)],
        )
