"""QueryResult: aggregated response from a query operation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd
import geopandas as gpd

from archibald.exceptions import MissingGeometryError
from archibald.models.fields_result import FieldsResult
from archibald.serializers._coercions import decode_frame


@dataclass
class QueryResult:
    """Aggregated features and metadata from a query operation.

    Provides access to raw features and field definitions, plus conversion
    methods to DataFrame and GeoDataFrame. The ``fields`` attribute carries
    both field names and ESRI type metadata for the fields returned by the
    query (filtered to only those that were requested).
    """

    features: list[dict]
    fields: FieldsResult
    geojson: bool
    crs: int | None = None
    apply_coded_values: bool = False

    def to_frame(self, *, parse_dtypes: bool = False) -> pd.DataFrame:
        """Return attributes only as a pandas DataFrame.

        Args:
            parse_dtypes: If True, convert columns to their appropriate pandas
                types based on the ESRI field type metadata. Integer fields
                become nullable integer types; Date fields become UTC
                datetimes, DateOnly naive midnight datetimes, TimeOnly
                ``datetime.time`` objects and TimestampOffset ``Timestamp``
                objects with their own UTC offset. Defaults to False.

        Returns:
            DataFrame with one row per feature, columns from attributes.
        """
        if not self.features:
            return self._construct_empty(type="dataframe")

        key = "properties" if self.geojson else "attributes"
        records = [f.get(key, {}) for f in self.features]
        df = pd.DataFrame(records)

        return decode_frame(
            df,
            self.fields,
            parse_dtypes=parse_dtypes,
            apply_coded_values=self.apply_coded_values,
        )

    def to_geodataframe(self, *, parse_dtypes: bool = False) -> gpd.GeoDataFrame:
        """Return attributes + geometry as a geopandas GeoDataFrame.

        Args:
            parse_dtypes: If True, convert attribute columns to their
                appropriate pandas types based on the ESRI field type
                metadata, as ``to_frame()`` does. The geometry column is
                always preserved unchanged. Defaults to False.

        Returns:
            GeoDataFrame with one row per feature.

        Raises:
            MissingGeometryError: If the query returned no geometries.
        """
        if not self.geojson:
            raise MissingGeometryError(
                "Cannot convert to GeoDataFrame: no geometry present. Use "
                "to_frame(), or call query() with return_geometry=True."
            )

        if not self.crs:
            raise MissingGeometryError(
                "Cannot convert to GeoDataFrame: no spatial reference (crs) provided. "
                "Re-run query with return_geometry=True and out_sr specified."
            )

        if not self.features:
            return self._construct_empty(type="geodataframe")  # type: ignore

        gdf = gpd.GeoDataFrame.from_features(self.features, crs=self.crs)

        return decode_frame(  # type: ignore
            gdf,
            self.fields,
            parse_dtypes=parse_dtypes,
            apply_coded_values=self.apply_coded_values,
        )

    def _construct_empty(
        self, type: Literal["dataframe", "geodataframe"]
    ) -> pd.DataFrame | gpd.GeoDataFrame:
        """Construct an empty DataFrame or GeoDataFrame with appropriate columns."""
        if type == "dataframe":
            return pd.DataFrame(columns=self.fields.names)
        return gpd.GeoDataFrame(
            {col: pd.Series([], dtype=object) for col in self.fields.names},
            geometry=gpd.GeoSeries([], crs=self.crs),
        )
