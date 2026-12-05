"""QueryOperation: feature queries against a layer, with pagination support."""

from __future__ import annotations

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
        order_by: list[str] | str | None = None,
        result_offset: int | None = None,
        result_record_count: int | None = None,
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
            order_by: ``"FIELD"`` or ``"FIELD ASC|DESC"`` entries, as a list or
                comma-separated string. None orders by "<OID field> ASC".
            result_offset: Number of matching rows to skip (>= 0).
            result_record_count: Number of rows to return (>= 1). With
                result_offset, defines a window that automatic pagination
                fills rather than the whole result set.
            extra: Additional query parameters (e.g., resultType).

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If extra selects a different response mode
                or conflicts with the filter or a named param; see
                ``_validate_extra``.
            InvalidParameterError: If result_offset or result_record_count is
                not an int in range.
            InvalidParameterError: If order_by is malformed or names unknown
                fields.
            InvalidParameterError: If out_fields contains unknown field names.
            InvalidParameterError: If out_sr is not a WKID while return_geometry is
                True.
            InvalidParameterError: If the filter fails the layer-metadata
                checks; see ``_validate_filter``.
            TruncatedResponseError: If the server flags the ids snapshot or a
                single row's response as truncated; see ``fetch_pages``.
        """
        extra = {} if extra is None else extra
        self._validate_extra(
            query_filter,
            extra,
            order_by=order_by,
            result_offset=result_offset,
            result_record_count=result_record_count,
        )
        window = self._resolve_window(result_offset, result_record_count)
        resolved_order_by = await self._resolve_order_by(order_by)
        resolved_fields = await self._resolve_out_fields(out_fields)
        crs = await self._resolve_out_sr(out_sr) if return_geometry else None

        params = await self._build_params(
            query_filter,
            out_fields=resolved_fields,
            return_geometry=return_geometry,
            out_sr=crs,
            order_by=resolved_order_by,
            window=window,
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
        order_by: str | None = None,
        window: dict,
        extra: dict,
    ) -> dict:
        """Build the query parameter dict.

        Orders by "<OID field> ASC" unless order_by or an orderByFields kwarg
        is given. Raw resultOffset and resultRecordCount kwargs are cast to
        int.

        Args:
            query_filter: Filter validated without metadata; validated against
                the layer's metadata here.
            out_fields: Resolved comma-separated field string.
            return_geometry: Include geometries.
            out_sr: Output spatial reference (EPSG code) for geometries.
            order_by: Resolved orderByFields string, or None.
            window: Resolved resultOffset/resultRecordCount params.
            extra: Additional params (e.g., orderByFields, resultType,
                resultOffset, resultRecordCount). Named params override them.

        Returns:
            Dict of query parameters for the ESRI REST API.

        Raises:
            InvalidParameterError: If the filter fails ``_validate_filter``.
        """
        params = {
            **extra,
            **await self._resolve_filter(query_filter),
            **feature_params(out_fields, return_geometry, out_sr),
            **window,
        }

        for key in ("resultOffset", "resultRecordCount"):
            if key in params:
                params[key] = int(params[key])

        if order_by is not None:
            params["orderByFields"] = order_by
        elif "orderByFields" not in params:
            objectid_field = await self._layer.objectid_field()
            params["orderByFields"] = f"{objectid_field} ASC"

        return params

    async def _resolve_order_by(self, order_by: list[str] | str | None) -> str | None:
        """Parse order_by and check its field names against the layer.

        Args:
            order_by: ``"FIELD"`` or ``"FIELD ASC|DESC"`` entries, as a list or
                comma-separated string, or None.

        Returns:
            The orderByFields string with directions upper-cased, or None.

        Raises:
            InvalidParameterError: If order_by is empty, or an entry is not a
                str of a field name and an optional ASC or DESC.
            InvalidParameterError: If any field name is not found (case-sensitive).
            InvalidParameterError: If any field name is given more than once.
        """
        if order_by is None:
            return None
        entries = order_by.split(",") if isinstance(order_by, str) else order_by
        if not entries:
            raise InvalidParameterError("order_by must name at least one field.")

        parsed = []
        for entry in entries:
            tokens = entry.split() if isinstance(entry, str) else []
            if not 1 <= len(tokens) <= 2 or (
                len(tokens) == 2 and tokens[1].upper() not in ("ASC", "DESC")
            ):
                raise InvalidParameterError(
                    "order_by entries must be 'FIELD' or 'FIELD ASC|DESC', "
                    f"got {entry!r}."
                )
            parsed.append([tokens[0], *(t.upper() for t in tokens[1:])])

        await self._resolve_field_names([tokens[0] for tokens in parsed])
        return ",".join(" ".join(tokens) for tokens in parsed)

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

    def _resolve_window(
        self, result_offset: int | None, result_record_count: int | None
    ) -> dict:
        """Validate the result window and map it to its ESRI params.

        Args:
            result_offset: Rows to skip, or None.
            result_record_count: Rows to return, or None.

        Returns:
            resultOffset and resultRecordCount, for the values given.

        Raises:
            InvalidParameterError: If result_offset is not an int >= 0, or
                result_record_count is not an int >= 1.
        """
        window = {}
        for name, esri_key, value, minimum in (
            ("result_offset", "resultOffset", result_offset, 0),
            ("result_record_count", "resultRecordCount", result_record_count, 1),
        ):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise InvalidParameterError(
                    f"{name} must be an int >= {minimum}, got {value!r}."
                )
            window[esri_key] = value
        return window

    def _validate_extra(
        self,
        query_filter: QueryFilter,
        extra: dict,
        *,
        order_by: list[str] | str | None = None,
        result_offset: int | None = None,
        result_record_count: int | None = None,
    ) -> None:
        """Validate the caller's legacy ESRI kwargs against the named params.

        Args:
            query_filter: Validated filter.
            extra: The caller's extra query params.
            order_by: The caller's order_by.
            result_offset: The caller's result_offset.
            result_record_count: The caller's result_record_count.

        Raises:
            InvalidParameterError: If a kwarg selects a different response
                mode; the message names the method to use.
            InvalidParameterError: If a resultPaginationToken kwarg is given.
            InvalidParameterError: If a named param duplicates its ESRI kwarg.
            InvalidParameterError: If a relationParam kwarg is given without
                a spatialRel kwarg of esriSpatialRelRelation.
            InvalidParameterError: If a geometryType kwarg disagrees with the
                geometry.
        """
        response_modes = {
            "returnCountOnly": "count",
            "returnIdsOnly": "ids",
            "returnUniqueIdsOnly": "ids",
            "returnExtentOnly": "extent",
            "outStatistics": "statistics",
            "groupByFieldsForStatistics": "statistics",
            "having": "statistics",
            "havingClause": "statistics",
            "returnDistinctValues": "distinct",
        }
        for esri_key, method in response_modes.items():
            if esri_key in extra:
                raise InvalidParameterError(
                    f"{esri_key} selects a different response mode; "
                    f"use layer.{method}() instead of query()."
                )

        if "resultPaginationToken" in extra:
            raise InvalidParameterError(
                "resultPaginationToken isn't supported; query() already pages "
                "through every matching row consistently."
            )

        for name, value, esri_key in (
            ("in_sr", query_filter.in_sr, "inSR"),
            ("spatial_rel", query_filter.spatial_rel, "spatialRel"),
            ("relation_param", query_filter.relation_param, "relationParam"),
            ("distance", query_filter.distance, "distance"),
            ("units", query_filter.units, "units"),
            ("order_by", order_by, "orderByFields"),
            ("result_offset", result_offset, "resultOffset"),
            ("result_record_count", result_record_count, "resultRecordCount"),
        ):
            if value is not None and esri_key in extra:
                raise InvalidParameterError(
                    f"Pass either {name} or the {esri_key} kwarg, not both."
                )

        if (
            "relationParam" in extra
            and extra.get("spatialRel") != ESRI_SPATIAL_RELS["relation"]
        ):
            raise InvalidParameterError(
                "relationParam has no effect unless spatial_rel='relation'; "
                "pass it as relation_param."
            )

        geometry_type = query_filter.geometry_type
        if geometry_type is not None and (
            extra.get("geometryType", geometry_type) != geometry_type
        ):
            raise InvalidParameterError(
                f"geometryType kwarg {extra['geometryType']!r} disagrees with "
                f"the geometry, which is {geometry_type!r}."
            )
