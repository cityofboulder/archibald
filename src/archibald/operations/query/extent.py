"""QueryExtentOperation: bounding box and count of the rows a filter matches."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from archibald.models.extent_result import ExtentResult
from archibald.operations.query.base import BaseQueryOperation
from archibald.serializers._geometry import convert_sr, sr_param

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter


class QueryExtentOperation(BaseQueryOperation):
    """Get the extent of matching rows on a BaseLayer with returnExtentOnly.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self, query_filter: QueryFilter, *, out_sr: int | str | None = None
    ) -> ExtentResult:
        """Get the extent and count of the features the filter matches.

        Sends returnCountOnly with returnExtentOnly so both come back in one
        request. ArcGIS Enterprise counts only features with geometry; ArcGIS
        Online counts every match, and for ``where="1=1"`` can return a cached
        layer extent looser than the features' bounds. With no match,
        servers return ``"NaN"`` bounds or a null extent, and some omit the
        spatial reference, which then falls back to out_sr or the layer's CRS.

        Args:
            query_filter: Rows to match, validated without layer metadata.
            out_sr: WKID or WKT of the returned extent. Defaults to the
                layer's spatial reference.

        Returns:
            The extent; empty (bounds None, count 0) when nothing with
            geometry matches.

        Raises:
            InvalidParameterError: If out_sr is not a WKID or WKT string.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
        """
        mode_params = {"returnExtentOnly": "true", "returnCountOnly": "true"}
        if out_sr is not None:
            mode_params["outSR"] = sr_param(out_sr)
        params = {**await self._resolve_filter(query_filter), **mode_params}

        response = await self._post(params)
        extent = response.get("extent") or {}
        values = [
            math.nan if extent.get(key) is None else float(extent[key])
            for key in ("xmin", "ymin", "xmax", "ymax")
        ]
        bounds = [None] * 4 if any(math.isnan(v) for v in values) else values

        crs = convert_sr(extent.get("spatialReference"), direction="from_esri")
        if crs is None and out_sr is not None:
            crs = convert_sr(
                convert_sr(out_sr, direction="to_esri"), direction="from_esri"
            )
        if crs is None:
            crs = await self._layer.crs()

        return ExtentResult(*bounds, crs=crs, count=response.get("count", 0))
