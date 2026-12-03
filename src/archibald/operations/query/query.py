"""QueryOperation: feature queries against a layer, with pagination support."""

from __future__ import annotations

import re

from archibald.exceptions import InvalidParameterError
from archibald.models import QueryResult
from archibald.operations.query._filter import QueryFilter
from archibald.operations.query._pagination import fetch_pages
from archibald.operations.query.base import BaseQueryOperation
from archibald.serializers._geometry import convert_sr
from archibald.serializers._query import ESRI_SPATIAL_RELS, feature_params


class QueryOperation(BaseQueryOperation):
    """Execute feature queries on a BaseLayer with automatic pagination.

    Instantiated once at BaseLayer.__init__ time.
    """

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self,
        query_filter: QueryFilter,
        *,
        out_fields: list[str] | str | None = None,
        return_geometry: bool = True,
        out_sr: int | str | None = None,
        extra: dict | None = None,
    ) -> QueryResult:
        """Execute a feature query, handling pagination and field validation.

        Args:
            query_filter: Rows to match, validated without layer metadata.
            out_fields: Field names to return (None → "*" for all). Can be a list
                or comma-separated string.
            return_geometry: Include feature geometries in response.
            out_sr: Output spatial reference WKID for geometries, as an int or
                numeric string. Defaults to the layer's CRS, or to 4326 when
                that CRS is WKT-only or undeclared. Ignored when
                return_geometry is False.
            extra: Additional query parameters (e.g., orderByFields, resultType).
                If orderByFields is not provided, defaults to "<OID field> ASC".
                resultOffset and resultRecordCount define a window; automatic
                pagination fills that window rather than the whole result set.

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If out_fields contains unknown field names.
            InvalidParameterError: If extra conflicts with the filter; see
                ``_validate_extra``.
            InvalidParameterError: If out_sr is not a WKID while return_geometry is
                True.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
        """
        extra = {} if extra is None else extra
        resolved_fields = await self._resolve_out_fields(out_fields)
        self._validate_extra(query_filter, extra)
        crs = await self._resolve_out_sr(out_sr) if return_geometry else None

        params = await self._build_params(
            query_filter,
            out_fields=resolved_fields,
            return_geometry=return_geometry,
            out_sr=crs,
            extra=extra,
        )

        features = await fetch_pages(self, params)

        fields_result = await self._layer.fields()
        fields_result = fields_result.filter(names=resolved_fields.split(","))

        return QueryResult(
            features=features,
            fields=fields_result,
            geojson=return_geometry,
            crs=crs,
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _build_params(
        self,
        query_filter: QueryFilter,
        *,
        out_fields: str,
        return_geometry: bool,
        out_sr: int | None = None,
        extra: dict,
    ) -> dict:
        """Build the query parameter dict.

        Orders by "<OID field> ASC" unless the caller provides their own
        orderByFields in extra. resultOffset and resultRecordCount are cast to
        int when supplied and omitted otherwise.

        Args:
            query_filter: Filter validated without metadata; validated against
                the layer's metadata here.
            out_fields: Resolved comma-separated field string.
            return_geometry: Include geometries.
            out_sr: Output spatial reference (EPSG code) for geometries.
            extra: Additional params (e.g., orderByFields, resultType,
                resultOffset, resultRecordCount). Named filter and output
                params override them.

        Returns:
            Dict of query parameters for the ESRI REST API.

        Raises:
            InvalidParameterError: If the filter fails ``_validate_filter``.
        """
        params = {
            **extra,
            **await self._resolve_filter(query_filter),
            **feature_params(out_fields, return_geometry, out_sr),
        }

        for key in ("resultOffset", "resultRecordCount"):
            if key in params:
                params[key] = int(params[key])

        # Always order by OBJECTID for deterministic pagination,
        # unless caller specified their own ordering.
        if "orderByFields" not in params:
            objectid_field = await self._layer.objectid_field()
            params["orderByFields"] = f"{objectid_field} ASC"

        return params

    async def _resolve_out_fields(self, out_fields: list[str] | str | None) -> str:
        """Normalize out_fields to a comma-separated string of the layer's fields.

        Args:
            out_fields: None or "*" (all fields), a list of field names, or a
                comma-separated string.

        Returns:
            Comma-separated field string.

        Raises:
            InvalidParameterError: If any field name is not found (case-sensitive).
        """
        fields_result = await self._layer.fields()
        if out_fields is None or out_fields == "*":
            return ",".join(fields_result.names)
        if isinstance(out_fields, str):
            resolved = out_fields.strip()
        else:
            resolved = ",".join(f.strip() for f in out_fields)

        valid_names = set(fields_result.names)
        unknown = set(resolved.split(",")) - valid_names
        if unknown:
            raise InvalidParameterError(
                f"Unknown field names: {', '.join(sorted(unknown))}. "
                f"Valid fields: {', '.join(sorted(valid_names))}"
            )
        return resolved

    async def _resolve_out_sr(self, out_sr: int | str | None) -> int:
        """Resolve the WKID that geometries are returned in.

        Geometry queries return GeoJSON, which can't carry a WKT spatial
        reference: Enterprise rejects a WKT outSR and AGOL mislabels the
        result. So an explicit out_sr must be a WKID, and a layer whose CRS is
        WKT-only or undeclared falls back to 4326, GeoJSON's native CRS.

        Args:
            out_sr: Caller-supplied WKID (int or numeric string), or None for
                the layer's CRS.

        Returns:
            The WKID to send as outSR.

        Raises:
            InvalidParameterError: If out_sr is not a WKID.
        """
        if out_sr is None:
            layer_crs = await self._layer.crs()
            return layer_crs if isinstance(layer_crs, int) else 4326
        esri_sr = convert_sr(out_sr, direction="to_esri")
        if "wkid" not in esri_sr:
            raise InvalidParameterError(
                f"out_sr must be a WKID when return_geometry is True; "
                f"GeoJSON output does not support WKT, got {out_sr!r}."
            )
        return esri_sr["wkid"]

    def _validate_extra(self, query_filter: QueryFilter, extra: dict) -> None:
        """Validate the caller's legacy ESRI kwargs against the filter.

        Args:
            query_filter: Validated filter.
            extra: The caller's extra query params.

        Raises:
            InvalidParameterError: If a named param duplicates its ESRI kwarg.
            InvalidParameterError: If a relationParam kwarg is given without
                ``"relation"`` (as spatial_rel or the spatialRel kwarg).
            InvalidParameterError: If a geometryType kwarg disagrees with the
                geometry.
            InvalidParameterError: If spatial_rel is ``"relation"`` without a
                relationParam kwarg.
            InvalidParameterError: If relationParam isn't a 9-character DE-9IM
                pattern.
        """
        for name, value, esri_key in (
            ("in_sr", query_filter.in_sr, "inSR"),
            ("spatial_rel", query_filter.spatial_rel, "spatialRel"),
            ("distance", query_filter.distance, "distance"),
            ("units", query_filter.units, "units"),
        ):
            if value is not None and esri_key in extra:
                raise InvalidParameterError(
                    f"Pass either {name} or the {esri_key} kwarg, not both."
                )

        if (
            "relationParam" in extra
            and query_filter.spatial_rel != "relation"
            and extra.get("spatialRel") != ESRI_SPATIAL_RELS["relation"]
        ):
            raise InvalidParameterError(
                "relationParam has no effect unless spatial_rel='relation'."
            )

        geometry_type = query_filter.geometry_type
        if geometry_type is not None and (
            extra.get("geometryType", geometry_type) != geometry_type
        ):
            raise InvalidParameterError(
                f"geometryType kwarg {extra['geometryType']!r} disagrees with "
                f"the geometry, which is {geometry_type!r}."
            )

        if query_filter.spatial_rel == "relation":
            if "relationParam" not in extra:
                raise InvalidParameterError(
                    "spatial_rel='relation' requires a relationParam kwarg."
                )
            if not re.fullmatch(r"[TF*012]{9}", str(extra["relationParam"])):
                raise InvalidParameterError(
                    "relationParam must be a 9-character DE-9IM pattern of "
                    "T, F, *, 0, 1 or 2 (e.g. 'T********'), got "
                    f"{extra['relationParam']!r}."
                )
