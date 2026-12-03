"""QueryOperation: feature queries against a layer, with pagination support."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import anyio
from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError
from archibald.models import QueryResult
from archibald.models._literals import DistanceUnit, SpatialRel
from archibald.operations.query._filter import QueryFilter
from archibald.serializers._date_literals import validate_date_literals
from archibald.serializers._geometry import convert_sr
from archibald.serializers._query import (
    ESRI_SPATIAL_RELS,
    feature_params,
    filter_params,
)

if TYPE_CHECKING:
    from archibald.services import BaseLayer


class QueryOperation:
    """Execute queries on a BaseLayer with automatic pagination.

    Holds a reference to its owning layer to access the client, layer path,
    and metadata. Instantiated once at BaseLayer.__init__ time.
    """

    def __init__(self, layer: BaseLayer) -> None:
        self._layer = layer
        self._endpoint = f"{layer._layer_path}/query"

    async def execute(
        self,
        where: str = "1=1",
        out_fields: list[str] | str | None = None,
        return_geometry: bool = True,
        out_sr: int | str | None = None,
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
        **kwargs,
    ) -> QueryResult:
        """Execute a query, handling pagination and field validation.

        Args:
            where: WHERE clause (default "1=1" returns all).
            out_fields: Field names to return (None → "*" for all). Can be a list
                or comma-separated string.
            return_geometry: Include feature geometries in response.
            out_sr: Output spatial reference WKID for geometries, as an int or
                numeric string. Defaults to the layer's CRS, or to 4326 when
                that CRS is WKT-only or undeclared. Ignored when
                return_geometry is False.
            geometry: Geometry filter: a shapely geometry, an ESRI JSON dict, or
                a str of ESRI JSON or simple syntax (``x,y`` for a point,
                ``xmin,ymin,xmax,ymax`` for an envelope), which is parsed and
                validated like a dict. geometryType is inferred from it.
            in_sr: WKID or WKT of geometry. Required for a shapely geometry.
                For a dict, pass in_sr or embed a spatialReference, not both;
                with neither, the server assumes the layer's SR.
            spatial_rel: Relationship each feature must have with geometry
                (query geometry REL feature). Defaults to the server's
                intersects. ``"relation"`` requires a ``relationParam``
                kwarg holding a 9-character DE-9IM pattern (e.g.
                ``"T********"``). AGOL hosted layers honor ``"relation"`` and
                ``"disjoint"`` only with ``returnCountOnly``, and Enterprise
                layers that don't advertise ``"disjoint"`` reject it.
            distance: Buffer geometry by this distance (> 0) before
                filtering. Requires units.
            units: Unit of distance. Requires distance; there is no default,
                since Enterprise ignores a distance sent without units.
            **kwargs: Additional query parameters (e.g., orderByFields, resultType).
                If orderByFields is not provided, defaults to "OBJECTID ASC".
                resultOffset and resultRecordCount define a window; automatic
                pagination fills that window rather than the whole result set.

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If out_fields contains unknown field names.
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If out_sr is not a WKID while return_geometry is
                True.
            InvalidParameterError: If the geometry filter is invalid; see
                ``QueryFilter``, ``_validate_extra`` and ``_validate_filter``.
        """
        query_filter = QueryFilter(
            where=where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            distance=distance,
            units=units,
        )
        resolved_fields = await self._resolve_out_fields(out_fields)

        self._validate_extra(query_filter, kwargs)
        await self._validate_filter(query_filter)

        crs = await self._resolve_out_sr(out_sr) if return_geometry else None

        params = await self._build_params(
            query_filter,
            out_fields=resolved_fields,
            return_geometry=return_geometry,
            out_sr=crs,
            extra=kwargs,
        )

        # First request
        first_response = await self._layer._client.post(
            endpoint=self._endpoint,
            data=params,
        )
        first_data = first_response.json()
        features = first_data.get("features", [])
        features.extend(await self._fetch_remaining_pages(params, first_data))

        fields_result = await self._layer.fields()
        fields_result = fields_result.filter(names=resolved_fields.split(","))

        return QueryResult(
            features=features,
            fields=fields_result,
            geojson=return_geometry,
            crs=crs,
        )

    def _validate_extra(self, query_filter: QueryFilter, extra: dict) -> None:
        """Validate the caller's legacy ESRI kwargs against the filter.

        Args:
            query_filter: Validated filter.
            extra: The caller's extra query params.

        Raises:
            InvalidParameterError: If a named param duplicates its ESRI kwarg;
                a relationParam kwarg is given without ``"relation"`` (as
                spatial_rel or the spatialRel kwarg); a geometryType kwarg
                disagrees with the geometry; ``"relation"`` lacks a
                relationParam kwarg; or relationParam isn't a 9-character
                DE-9IM pattern.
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

    async def _validate_filter(self, query_filter: QueryFilter) -> None:
        """Validate the filter against the layer's metadata.

        Args:
            query_filter: Filter validated without metadata.

        Raises:
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal; the filter
                has a geometry but the layer has none (tables silently ignore
                a geometry filter); or spatial_rel can never match between
                the query geometry's shape class (a polygon when buffered)
                and the layer's.
        """
        validate_date_literals(query_filter.where, await self._layer.fields())

        if query_filter.geometry_type is None:
            return

        layer_geometry_type = await self._layer.geometry_type()
        if layer_geometry_type is None:
            raise InvalidParameterError(
                f"Layer {self._layer._layer_path} has no geometry, so it can't be "
                "filtered by one."
            )

        if query_filter.spatial_rel is not None:
            self._validate_spatial_rel(
                query_filter.spatial_rel,
                "esriGeometryPolygon"
                if query_filter.distance is not None
                else query_filter.geometry_type,
                layer_geometry_type,
            )

    def _validate_spatial_rel(
        self, spatial_rel: SpatialRel, query_type: str, layer_type: str
    ) -> None:
        """Reject a spatial_rel that can never match between the two shape classes.

        Each ESRI geometry type reduces to a shape class: point, multipoint,
        line or polygon (an envelope is a polygon). The rules follow ESRI's
        documented applicability and reject only combinations that can never
        match on any server; servers return empty rather than erroring for
        them. A layer type with no shape class (e.g. multipatch) is not
        checked.

        Args:
            spatial_rel: Validated simple-name spatial relationship.
            query_type: ``esriGeometry*`` type of the query geometry, after
                any buffering.
            layer_type: ``esriGeometry*`` type of the layer.

        Raises:
            InvalidParameterError: If spatial_rel can't hold between the query
                geometry's shape class and the layer's.
        """
        shape_classes = {
            "esriGeometryEnvelope": "polygon",
            "esriGeometryMultipoint": "multipoint",
            "esriGeometryPoint": "point",
            "esriGeometryPolygon": "polygon",
            "esriGeometryPolyline": "line",
        }
        dims = {"point": 0, "multipoint": 0, "line": 1, "polygon": 2}
        query_class = shape_classes[query_type]
        layer_class = shape_classes.get(layer_type)
        if layer_class is None:
            return
        q, lyr = dims[query_class], dims[layer_class]
        classes = {query_class, layer_class}
        allowed = {
            "touches": q > 0 or lyr > 0,
            "overlaps": query_class == layer_class != "point",
            "crosses": classes
            in (
                {"line"},
                {"line", "polygon"},
                {"multipoint", "line"},
                {"multipoint", "polygon"},
            ),
            "within": q <= lyr,
            "contains": q >= lyr,
        }.get(spatial_rel, True)
        if not allowed:
            raise InvalidParameterError(
                f"spatial_rel={spatial_rel!r} can never match a {query_class} "
                f"query geometry against a {layer_class} layer."
            )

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

        Always includes orderByFields=OBJECTID ASC unless the caller provides
        their own orderByFields in extra. resultOffset and resultRecordCount
        are cast to int when supplied and omitted otherwise.

        Args:
            query_filter: Validated filter.
            out_fields: Normalized field string or "*".
            return_geometry: Include geometries.
            out_sr: Output spatial reference (EPSG code) for geometries.
            extra: Additional params (e.g., orderByFields, resultType,
                resultOffset, resultRecordCount). Named filter and output
                params override them.

        Returns:
            Dict of query parameters for the ESRI REST API.
        """
        params = {
            **extra,
            **filter_params(query_filter),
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

    async def _fetch_remaining_pages(
        self, initial_params: dict, first_data: dict
    ) -> list[dict]:
        """Fetch the rest of the requested window in parallel, if any remains.

        Returns nothing unless the first response set exceededTransferLimit
        and, when resultRecordCount was given, the first page fell short of
        it. The window runs from resultOffset (default 0) to resultOffset +
        resultRecordCount, or to the end of the matching records when no
        resultRecordCount was given. Pages are sized by the first page
        (capped at the layer's maxRecordCount), and the last page is trimmed
        to the window's end.

        Args:
            initial_params: Query parameters from the first request.
            first_data: Response JSON from the first request.

        Returns:
            List of all remaining feature objects from subsequent pages.
        """
        exceeded = first_data.get("exceededTransferLimit", False) or (
            first_data.get("properties", {}).get("exceededTransferLimit", False)
        )
        start = initial_params.get("resultOffset", 0)
        limit = initial_params.get("resultRecordCount")
        first_page_size = len(first_data.get("features", []))
        if not exceeded or (limit is not None and first_page_size >= limit):
            return []

        max_record_count = await self._layer.max_record_count()
        not_for_count = {
            # paging and ordering
            "orderByFields",
            "resultOffset",
            "resultRecordCount",
            "resultType",
            "resultPaginationToken",
            "returnExceededLimitFeatures",
            # geometry output shaping
            "returnGeometry",
            "outSR",
            "maxAllowableOffset",
            "geometryPrecision",
            "returnZ",
            "returnM",
            "multipatchOption",
            "quantizationParameters",
            "returnCentroid",
            "returnTrueCurves",
            "returnEnvelope",
            # competing response modes
            "returnIdsOnly",
            "returnExtentOnly",
            "returnUniqueIdsOnly",
            "outStatistics",
            "groupByFieldsForStatistics",
            "havingClause",
        }
        count_params = {
            k: v for k, v in initial_params.items() if k not in not_for_count
        }
        total_count_response = await self._layer._client.post(
            endpoint=self._endpoint,
            data={**count_params, "returnCountOnly": "true", "f": "json"},
        )
        total_count = total_count_response.json().get("count", 0)

        page_size = min(first_page_size, max_record_count) or max_record_count
        end = total_count if limit is None else min(total_count, start + limit)
        offsets = list(range(start + first_page_size, end, page_size))

        if not offsets:
            return []

        # Fan out page requests in parallel
        page_results: list[list[dict]] = [[] for _ in offsets]

        async def fetch_page(idx: int, offset: int) -> None:
            response = await self._layer._client.post(
                endpoint=self._endpoint,
                data={
                    **initial_params,
                    "resultOffset": offset,
                    "resultRecordCount": min(page_size, end - offset),
                },
            )
            page_results[idx] = response.json().get("features", [])

        async with anyio.create_task_group() as tg:
            for idx, offset in enumerate(offsets):
                tg.start_soon(fetch_page, idx, offset)

        # Flatten page results in order
        all_remaining = []
        for page in page_results:
            all_remaining.extend(page)

        return all_remaining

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
