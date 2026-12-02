"""QueryOperation: feature queries against a layer, with pagination support."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import anyio
from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError
from archibald.models import QueryResult
from archibald.models._literals import (
    DistanceUnit,
    SpatialRel,
    validate_literal_values,
)
from archibald.serializers._date_literals import (
    ESRI_DATE_TYPE_KEYWORDS,
    matches_literal_format,
)
from archibald.serializers._geometry import (
    convert_sr,
    esri_geometry_type,
    geometry_to_esri,
    sr_param,
)

if TYPE_CHECKING:
    from archibald.services import BaseLayer

ESRI_DISTANCE_UNITS: dict[str, str] = {
    "feet": "esriSRUnit_Foot",
    "kilometers": "esriSRUnit_Kilometer",
    "meters": "esriSRUnit_Meter",
    "miles": "esriSRUnit_StatuteMile",
    "nautical_miles": "esriSRUnit_NauticalMile",
    "us_nautical_miles": "esriSRUnit_USNauticalMile",
}

ESRI_SPATIAL_RELS: dict[str, str] = {
    "contains": "esriSpatialRelContains",
    "crosses": "esriSpatialRelCrosses",
    "disjoint": "esriSpatialRelDisjoint",
    "envelope_intersects": "esriSpatialRelEnvelopeIntersects",
    "index_intersects": "esriSpatialRelIndexIntersects",
    "intersects": "esriSpatialRelIntersects",
    "overlaps": "esriSpatialRelOverlaps",
    "relation": "esriSpatialRelRelation",
    "touches": "esriSpatialRelTouches",
    "within": "esriSpatialRelWithin",
}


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
                ``_normalize_geometry_params`` and ``_validate_geometry_params``.
        """
        # Normalize out_fields and geometry params
        normalized_fields = await self._normalize_out_fields(out_fields)
        geometry = self._normalize_geometry_params(geometry)

        # Validate
        await self._validate_fields(normalized_fields)
        await self._validate_date_literals(where)
        await self._validate_geometry_params(
            geometry, in_sr, spatial_rel, kwargs, distance=distance, units=units
        )

        crs = await self._resolve_out_sr(out_sr) if return_geometry else None

        # Build initial params
        params = await self._build_params(
            where=where,
            out_fields=normalized_fields,
            return_geometry=return_geometry,
            out_sr=crs,
            geometry=geometry,  # type: ignore[arg-type]
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            distance=distance,
            units=units,
            **kwargs,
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
        fields_result = fields_result.filter(names=normalized_fields.split(","))

        return QueryResult(
            features=features,
            fields=fields_result,
            geojson=return_geometry,
            crs=crs,
        )

    def _normalize_geometry_params(
        self, geometry: BaseGeometry | str | dict | None
    ) -> BaseGeometry | str | dict | None:
        """Parse a str geometry into a dict, so it is validated and sent like one.

        A str is read as ESRI JSON, or else as ESRI's simple syntax: ``x,y``
        becomes a point and ``xmin,ymin,xmax,ymax`` an envelope. Parsing is
        best-effort and never raises; ``_validate_geometry_params`` rejects
        what doesn't parse.

        Args:
            geometry: Shapely geometry, ESRI JSON dict or str, or None.

        Returns:
            geometry, with a str parsed into its JSON value or simple-syntax
            dict when it can be, and unchanged otherwise.
        """
        if not isinstance(geometry, str):
            return geometry
        try:
            return json.loads(geometry)
        except json.JSONDecodeError:
            pass
        try:
            coords = [float(c) for c in geometry.split(",")]
        except ValueError:
            coords = []
        if len(coords) == 2:
            return dict(zip(("x", "y"), coords))
        if len(coords) == 4:
            return dict(zip(("xmin", "ymin", "xmax", "ymax"), coords))
        return geometry

    async def _validate_geometry_params(
        self,
        geometry: BaseGeometry | str | dict | None,
        in_sr: int | str | None,
        spatial_rel: SpatialRel | None,
        kwargs: dict,
        *,
        distance: float | None = None,
        units: DistanceUnit | None = None,
    ) -> None:
        """Validate the geometry filter params against each other and the layer.

        Args:
            geometry: Normalized geometry: shapely, an ESRI JSON dict, None,
                or a str that didn't parse.
            in_sr: WKID or WKT of geometry.
            spatial_rel: Simple-name spatial relationship.
            kwargs: The caller's extra query params, checked for conflicts.
            distance: Buffer distance.
            units: Simple-name unit of distance.

        Raises:
            InvalidParameterError: If a named param duplicates its ESRI kwarg;
                spatial_rel or units is an ESRI name rather than its simple
                name; in_sr, spatial_rel, distance or units is given without a
                geometry; distance and units aren't given together; distance
                is not a number > 0; units is unknown; in_sr is not
                a WKID or WKT string; the layer has
                no geometry (tables silently ignore a geometry filter); a str
                is neither ESRI JSON nor simple syntax; geometry is not
                shapely, a dict or a str; a shapely geometry lacks in_sr, is
                empty or is an unsupported type; a dict is not a valid ESRI
                JSON geometry, or has both an
                embedded spatialReference and in_sr; a geometryType kwarg
                disagrees with the geometry; spatial_rel is unknown;
                ``"relation"`` lacks a ``relationParam`` kwarg or its
                relationParam isn't a 9-character DE-9IM pattern; a
                relationParam kwarg is given without ``"relation"``
                (as spatial_rel or the spatialRel kwarg); or spatial_rel
                can never match between the query geometry's shape class
                (a polygon when buffered) and the layer's.
        """
        for name, value, esri_key in (
            ("in_sr", in_sr, "inSR"),
            ("spatial_rel", spatial_rel, "spatialRel"),
            ("distance", distance, "distance"),
            ("units", units, "units"),
        ):
            if value is not None and esri_key in kwargs:
                raise InvalidParameterError(
                    f"Pass either {name} or the {esri_key} kwarg, not both."
                )

        for name, value, esri_names in (
            ("spatial_rel", spatial_rel, ESRI_SPATIAL_RELS),
            ("units", units, ESRI_DISTANCE_UNITS),
        ):
            simple = next((k for k, v in esri_names.items() if v == value), None)
            if simple is not None:
                raise InvalidParameterError(
                    f"{name} takes simple names; did you mean {name}={simple!r} "
                    f"instead of {value!r}?"
                )

        if (
            "relationParam" in kwargs
            and spatial_rel != "relation"
            and kwargs.get("spatialRel") != ESRI_SPATIAL_RELS["relation"]
        ):
            raise InvalidParameterError(
                "relationParam has no effect unless spatial_rel='relation'."
            )

        if geometry is None:
            if any(p is not None for p in (in_sr, spatial_rel, distance, units)):
                raise InvalidParameterError(
                    "in_sr, spatial_rel, distance and units require a geometry."
                )
            return

        if (distance is None) != (units is None):
            raise InvalidParameterError("distance and units must be given together.")
        if distance is not None:
            if isinstance(distance, bool) or not isinstance(distance, (int, float)):
                raise InvalidParameterError(
                    f"distance must be a number, got {type(distance).__name__}."
                )
            if not distance > 0:
                raise InvalidParameterError(f"distance must be > 0, got {distance}.")
            validate_literal_values(units, DistanceUnit, "units")

        if in_sr is not None:
            convert_sr(in_sr, direction="to_esri")

        layer_geometry_type = await self._layer.geometry_type()
        if layer_geometry_type is None:
            raise InvalidParameterError(
                f"Layer {self._layer._layer_path} has no geometry, so it can't be "
                "filtered by one."
            )

        if isinstance(geometry, str):
            raise InvalidParameterError(
                "A str geometry must be ESRI JSON or simple syntax ('x,y' or "
                f"'xmin,ymin,xmax,ymax'), got {geometry!r}."
            )
        if not isinstance(geometry, (BaseGeometry, dict)):
            raise InvalidParameterError(
                "geometry must be a shapely geometry or an ESRI JSON dict or "
                f"str, got {type(geometry).__name__}."
            )
        geometry_type = esri_geometry_type(geometry)
        if isinstance(geometry, BaseGeometry):
            if in_sr is None:
                raise InvalidParameterError(
                    "A shapely geometry carries no spatial reference; pass in_sr."
                )
            if geometry.is_empty:
                raise InvalidParameterError("Query geometry must not be empty.")
        elif in_sr is not None and "spatialReference" in geometry:
            raise InvalidParameterError(
                "Pass either in_sr or a spatialReference embedded in the "
                "geometry, not both."
            )

        if kwargs.get("geometryType", geometry_type) != geometry_type:
            raise InvalidParameterError(
                f"geometryType kwarg {kwargs['geometryType']!r} disagrees with "
                f"the geometry, which is {geometry_type!r}."
            )

        if spatial_rel is not None:
            validate_literal_values(spatial_rel, SpatialRel, "spatial_rel")
            if spatial_rel == "relation":
                if "relationParam" not in kwargs:
                    raise InvalidParameterError(
                        "spatial_rel='relation' requires a relationParam kwarg."
                    )
                if not re.fullmatch(r"[TF*012]{9}", str(kwargs["relationParam"])):
                    raise InvalidParameterError(
                        "relationParam must be a 9-character DE-9IM pattern of "
                        "T, F, *, 0, 1 or 2 (e.g. 'T********'), got "
                        f"{kwargs['relationParam']!r}."
                    )
            self._validate_spatial_rel(
                spatial_rel,
                "esriGeometryPolygon" if distance is not None else geometry_type,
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

    async def _normalize_out_fields(self, out_fields: list[str] | str | None) -> str:
        """Normalize out_fields to a string.

        Args:
            out_fields: None, "*", list of field names, or comma-separated string.

        Returns:
            Comma-separated field string.
        """
        if out_fields is None or out_fields == "*":
            return ",".join((await self._layer.fields()).names)
        if isinstance(out_fields, str):
            return out_fields.strip()
        return ",".join(f.strip() for f in out_fields)

    async def _validate_fields(self, out_fields: str) -> None:
        """Validate that requested field names exist on the layer.

        Raises:
            InvalidParameterError: If any field name is not found (case-sensitive).
        """
        fields_result = await self._layer.fields()
        valid_names = set(fields_result.names)

        requested = set(out_fields.split(","))
        unknown = requested - valid_names

        if unknown:
            raise InvalidParameterError(
                f"Unknown field names: {', '.join(sorted(unknown))}. "
                f"Valid fields: {', '.join(sorted(valid_names))}"
            )

    async def _validate_date_literals(self, where: str) -> None:
        """Validate DATE/TIMESTAMP/TIME literal formatting for date-typed fields in a WHERE clause.

        Scans `where` for comparisons, BETWEEN/NOT BETWEEN, and IN/NOT IN
        clauses against any field typed esriFieldTypeDate, esriFieldTypeDateOnly,
        esriFieldTypeTimeOnly, or esriFieldTypeTimestampOffset, and checks that
        each literal uses a keyword and value format valid for that field's type.

        This is a regex-based scan, not a full SQL parser: field names embedded
        inside unrelated string literals can false-positive, nested IN(...)
        sub-expressions aren't supported, and function-style literals like
        CURRENT_TIMESTAMP are not recognized.

        Raises:
            InvalidParameterError: A date/time-typed field is compared to a bare
                string literal, uses a keyword not valid for its type, or the
                literal's value does not match the expected format.
        """
        fields = await self._layer.fields()

        validators = {
            "esriFieldTypeDate": self._validate_esri_date_fields,
            "esriFieldTypeDateOnly": self._validate_esri_date_only_fields,
            "esriFieldTypeTimeOnly": self._validate_esri_time_only_fields,
            "esriFieldTypeTimestampOffset": self._validate_esri_timestamp_offset_fields,
        }
        for esri_type, validate in validators.items():
            names = fields.filter(types=esri_type).names
            if names:
                validate(where, names)

    def _validate_esri_date_fields(self, where: str, field_names: list[str]) -> None:
        """Validate literals against fields of type esriFieldTypeDate."""
        self._scan_where_for_literals(where, field_names, "esriFieldTypeDate")

    def _validate_esri_date_only_fields(
        self, where: str, field_names: list[str]
    ) -> None:
        """Validate literals against fields of type esriFieldTypeDateOnly."""
        self._scan_where_for_literals(where, field_names, "esriFieldTypeDateOnly")

    def _validate_esri_time_only_fields(
        self, where: str, field_names: list[str]
    ) -> None:
        """Validate literals against fields of type esriFieldTypeTimeOnly."""
        self._scan_where_for_literals(where, field_names, "esriFieldTypeTimeOnly")

    def _validate_esri_timestamp_offset_fields(
        self, where: str, field_names: list[str]
    ) -> None:
        """Validate literals against fields of type esriFieldTypeTimestampOffset."""
        self._scan_where_for_literals(
            where, field_names, "esriFieldTypeTimestampOffset"
        )

    def _scan_where_for_literals(
        self, where: str, field_names: list[str], esri_type: str
    ) -> None:
        """Find every comparison/BETWEEN/IN literal against `field_names` in `where` and validate it.

        Raises:
            InvalidParameterError: Any matched literal is invalid for `esri_type`.
        """
        field_alt = "|".join(
            re.escape(n) for n in sorted(field_names, key=len, reverse=True)
        )
        literal = r"(?:(?P<kw>[A-Za-z]+)\s+)?'(?P<val>[^']*)'"

        simple_re = re.compile(
            rf"\b(?P<field>{field_alt})\b\s*(?:=|<>|!=|>=|<=|>|<)\s*{literal}"
        )
        between_re = re.compile(
            rf"\b(?P<field>{field_alt})\b\s+(?i:NOT\s+)?(?i:BETWEEN)\s+"
            rf"(?:(?P<kw1>[A-Za-z]+)\s+)?'(?P<val1>[^']*)'\s+(?i:AND)\s+"
            rf"(?:(?P<kw2>[A-Za-z]+)\s+)?'(?P<val2>[^']*)'"
        )
        in_re = re.compile(
            rf"\b(?P<field>{field_alt})\b\s+(?i:NOT\s+)?(?i:IN)\s*\(\s*(?P<list>[^)]*)\)"
        )
        literal_re = re.compile(literal)

        for match in simple_re.finditer(where):
            self._validate_literal(match["field"], esri_type, match["kw"], match["val"])

        for match in between_re.finditer(where):
            self._validate_literal(
                match["field"], esri_type, match["kw1"], match["val1"]
            )
            self._validate_literal(
                match["field"], esri_type, match["kw2"], match["val2"]
            )

        for match in in_re.finditer(where):
            for lit in literal_re.finditer(match["list"]):
                self._validate_literal(match["field"], esri_type, lit["kw"], lit["val"])

    def _validate_literal(
        self, field: str, esri_type: str, kw: str | None, val: str
    ) -> None:
        """Raise InvalidParameterError if one extracted (keyword, value) literal is invalid.

        Raises:
            InvalidParameterError: `kw` is missing, not valid for `esri_type`,
                or `val` does not match the format required by `kw`.
        """
        allowed = ESRI_DATE_TYPE_KEYWORDS[esri_type]
        examples = [example for _, _, example in allowed.values()]

        if kw is None:
            raise InvalidParameterError(
                f"Field '{field}' is date/time-typed ({esri_type}) and cannot be "
                f"compared to a bare string literal '{val}'. Wrap it in one of: "
                f"{', '.join(examples)}."
            )

        kw_upper = kw.upper()
        if kw_upper not in allowed:
            raise InvalidParameterError(
                f"Field '{field}' ({esri_type}) does not support the '{kw}' keyword. "
                f"Use one of: {', '.join(examples)}."
            )

        if not matches_literal_format(val, esri_type, kw_upper):
            example = allowed[kw_upper][-1]
            raise InvalidParameterError(
                f"Field '{field}' ({esri_type}) has a malformed {kw_upper} literal "
                f"'{val}'. Expected format: {example}."
            )

    async def _build_params(
        self,
        where: str,
        out_fields: str,
        return_geometry: bool,
        out_sr: int | None = None,
        geometry: BaseGeometry | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
        **kwargs,
    ) -> dict:
        """Build the query parameter dict.

        Always includes orderByFields=OBJECTID ASC unless the caller provides
        their own orderByFields in kwargs. resultOffset and resultRecordCount
        are cast to int when supplied and omitted otherwise.

        Args:
            where: WHERE clause.
            out_fields: Normalized field string or "*".
            return_geometry: Include geometries.
            out_sr: Output spatial reference (EPSG code) for geometries.
            geometry: Validated geometry filter: shapely or an ESRI JSON dict.
                Shapely is converted to ESRI JSON with in_sr embedded as its
                spatialReference, so the two agree (an embedded SR overrides
                inSR on the servers tested).
            in_sr: WKID or WKT of geometry.
            spatial_rel: Validated simple-name spatial relationship.
            distance: Validated buffer distance.
            units: Validated simple-name unit of distance.
            **kwargs: Additional params (e.g., orderByFields, resultType,
                resultOffset, resultRecordCount).

        Returns:
            Dict of query parameters for the ESRI REST API.
        """
        params = kwargs.copy()

        params.update(
            {
                "where": where,
                "outFields": out_fields,
                "returnGeometry": "true" if return_geometry else "false",
            }
        )

        if out_sr is not None:
            params["outSR"] = str(out_sr)

        if geometry is not None:
            esri_geometry = (
                geometry_to_esri(geometry, sr=in_sr)
                if isinstance(geometry, BaseGeometry)
                else geometry
            )
            params["geometry"] = json.dumps(esri_geometry)
            params["geometryType"] = esri_geometry_type(geometry)
            if in_sr is not None:
                params["inSR"] = sr_param(in_sr)

        if spatial_rel is not None:
            params["spatialRel"] = ESRI_SPATIAL_RELS[spatial_rel]

        if distance is not None and units is not None:
            params["distance"] = distance
            params["units"] = ESRI_DISTANCE_UNITS[units]

        for key in ("resultOffset", "resultRecordCount"):
            if key in params:
                params[key] = int(params[key])

        # Always order by OBJECTID for deterministic pagination,
        # unless caller specified their own ordering.
        if "orderByFields" not in params:
            objectid_field = await self._layer.objectid_field()
            params["orderByFields"] = f"{objectid_field} ASC"

        # Enforce geojson format after merging kwargs so a caller-supplied
        # f= value cannot suppress geometry encoding.
        if return_geometry:
            params["f"] = "geojson"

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
