"""SearchResult: the items a portal search found."""

from __future__ import annotations

from dataclasses import dataclass, fields

import pandas as pd

from archibald.models.item_info import ItemInfo


@dataclass(frozen=True)
class SearchResult:
    """The items a portal search returned, and how many matched in all.

    Attributes:
        items: The items, best match first, up to the search's ``limit``.
        total: How many items matched. Portals stop counting at 10,000, so
            10,000 means "at least 10,000".
    """

    items: tuple[ItemInfo, ...]
    total: int

    def to_frame(self) -> pd.DataFrame:
        """Return the items as a pandas DataFrame.

        Returns:
            DataFrame with one row per item, best match first, and one column
            per ``ItemInfo`` attribute, even when there are no items.
        """
        return pd.DataFrame(
            [vars(item) for item in self.items],
            columns=[field.name for field in fields(ItemInfo)],
        )
