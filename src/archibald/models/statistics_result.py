"""StatisticsResult: rows and field definitions from a statistics query."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from archibald.models.fields_result import FieldsResult
from archibald.serializers._coercions import decode_frame


@dataclass
class StatisticsResult:
    """Statistics computed over the features a filter matches.

    One row when ungrouped, or one per group. When nothing matches, an
    ungrouped result of basic statistics has one row (``count`` 0, the rest
    None); a grouped result, or one with a percentile, has none. ``fields``
    lists the group-by
    fields, then the outputs in the order requested.
    """

    rows: list[dict]
    fields: FieldsResult
    apply_coded_values: bool = False

    def to_frame(self, *, parse_dtypes: bool = False) -> pd.DataFrame:
        """Return the rows as a pandas DataFrame.

        Args:
            parse_dtypes: If True, convert columns to pandas types from the
                ESRI field types, as ``QueryResult.to_frame()`` does.
                Defaults to False.

        Returns:
            DataFrame with one row per result row and columns in
            ``fields.names`` order, the same on every server.
        """
        if not self.rows:
            return pd.DataFrame(columns=self.fields.names)

        df = pd.DataFrame(self.rows, columns=self.fields.names)

        return decode_frame(
            df,
            self.fields,
            parse_dtypes=parse_dtypes,
            apply_coded_values=self.apply_coded_values,
        )
