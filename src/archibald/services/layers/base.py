"""BaseLayer: shared layer resource base class for ESRI REST API layers."""

from __future__ import annotations

import dataclasses
from typing import Any

from shapely.geometry.base import BaseGeometry

from archibald.client import ArchieClient
from archibald.exceptions import InvalidParameterError, LayerCapabilityError
from archibald.models._literals import DistanceUnit, SpatialRel
from archibald.models.attachments_query_result import AttachmentsQueryResult
from archibald.models.extent_result import ExtentResult
from archibald.models.fields_result import FieldsResult
from archibald.models.query_result import QueryResult
from archibald.models.statistics import StatisticSpec, StatisticTuple
from archibald.models.statistics_result import StatisticsResult
from archibald.operations.query import (
    QueryCountOperation,
    QueryDistinctOperation,
    QueryExtentOperation,
    QueryFilter,
    QueryIdsOperation,
    QueryOperation,
    QueryStatisticsOperation,
)
from archibald.operations.query_attachments import QueryAttachmentsOperation
from archibald.serializers._query import ESRI_SPATIAL_RELS
from archibald.services.base import BaseService


class BaseLayer(BaseService):
    """Abstract base for a single layer within an ESRI service.

    Provides layer init, metadata caching, field inspection, and query execution.
    Subclasses must define expected_type and may add editing support.
    """

    def __init__(self, client: ArchieClient, service_path: str, layer_id: int) -> None:
        """Construct a BaseLayer.

        Args:
            client: The ArchieClient instance.
            service_path: Service path validated by BaseService against expected_type.
            layer_id: Layer index within the service (e.g., 0, 1, 2).
        """
        super().__init__(client, service_path)
        self._layer_id = layer_id
        self._layer_path = f"{self._service_path}/{layer_id}"
        self._layer_metadata: dict | None = None
        self._count_op = QueryCountOperation(self)
        self._distinct_op = QueryDistinctOperation(self)
        self._extent_op = QueryExtentOperation(self)
        self._ids_op = QueryIdsOperation(self)
        self._query_op = QueryOperation(self)
        self._query_attachments_op = QueryAttachmentsOperation(self)
        self._statistics_op = QueryStatisticsOperation(self)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def attachment_fields(self) -> FieldsResult:
        """Attachment table field definitions from layer metadata.

        Returns:
            FieldsResult built from the layer metadata's attachmentFields key,
            describing the columns available on each attachment.
        """
        field_list = (await self._get_layer_metadata()).get("attachmentFields", [])
        return FieldsResult(fields=field_list)

    async def attachment_properties(self) -> list[dict]:
        """Attachment property crosswalk from layer metadata.

        Returns:
            The layer metadata's attachmentProperties list. Each entry maps a
            camelCase queryAttachments response property (``name``) to its ESRI
            attachment-table field (``fieldName``) and carries an ``isEnabled``
            flag. Empty list when the layer omits the key.
        """
        return (await self._get_layer_metadata()).get("attachmentProperties", [])

    async def count(
        self,
        where: str = "1=1",
        *,
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
    ) -> int:
        """Count the features on this layer that match a filter.

        Unlike ``query()``, ArcGIS Online hosted layers honor
        ``spatial_rel="relation"`` and ``"disjoint"`` here.

        Args:
            where: See ``query()``.
            geometry: See ``query()``.
            in_sr: See ``query()``.
            spatial_rel: See ``query()``.
            relation_param: See ``query()``.
            distance: See ``query()``.
            units: See ``query()``.

        Returns:
            The number of matching features.

        Raises:
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        return await self._count_op.execute(query_filter)

    async def distinct(
        self,
        fields: list[str] | str,
        *,
        apply_coded_values: bool = False,
        where: str = "1=1",
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
    ) -> QueryResult:
        """List the distinct value combinations of fields among matching features.

        Results never include geometry. Most ArcGIS Enterprise layers can't
        page distinct results, so a result larger than the layer's
        maxRecordCount raises rather than coming back truncated.

        Args:
            fields: Field names whose distinct combinations to return, as a
                list or a comma-separated string. ``"*"`` is not allowed.
            apply_coded_values: See ``query()``.
            where: See ``query()``.
            geometry: See ``query()``.
            in_sr: See ``query()``.
            spatial_rel: See ``query()``.
            relation_param: See ``query()``.
            distance: See ``query()``.
            units: See ``query()``.

        Returns:
            QueryResult with one attribute-only row per distinct combination,
            ordered by fields.

        Raises:
            InvalidParameterError: If fields is ``"*"``.
            InvalidParameterError: If fields contains unknown field names.
            InvalidParameterError: If fields includes the object ID field.
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer does not support distinct queries.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
            LayerCapabilityError: If the results are truncated and the layer
                can't page aggregated queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        await self._check_distinct_capabilities()

        result = await self._distinct_op.execute(query_filter, fields=fields)

        if apply_coded_values:
            result = dataclasses.replace(result, apply_coded_values=True)
        return result

    async def extent(
        self,
        where: str = "1=1",
        *,
        out_sr: int | str | None = None,
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
    ) -> ExtentResult:
        """Get the extent of the features on this layer that match a filter.

        The result's ``count`` counts only features with geometry, so it can
        be less than ``count()``.

        Args:
            where: See ``query()``.
            out_sr: WKID or WKT of the returned extent. Defaults to the
                layer's spatial reference.
            geometry: See ``query()``.
            in_sr: See ``query()``.
            spatial_rel: See ``query()``.
            relation_param: See ``query()``.
            distance: See ``query()``.
            units: See ``query()``.

        Returns:
            The extent and count of the matching features with geometry;
            empty (bounds None, count 0) when none match.

        Raises:
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If out_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer has no geometry (a table).
            LayerCapabilityError: If the layer does not support returning a
                query extent.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        await self._check_extent_capabilities()
        return await self._extent_op.execute(query_filter, out_sr=out_sr)

    async def fields(self) -> FieldsResult:
        """Field definitions from layer metadata.

        Returns:
            FieldsResult providing access to field names and definitions.
        """
        field_list = (await self._get_layer_metadata()).get("fields", [])
        return FieldsResult(fields=field_list)

    async def geometry_type(self) -> str | None:
        """ESRI geometry type of this layer's features.

        Returns:
            The ``esriGeometry*`` name (e.g. ``"esriGeometryPolygon"``), or
            None for a table.
        """
        metadata = await self._get_layer_metadata()
        return metadata.get("geometryType")

    async def globalid_field(self) -> str | None:
        """Name of the GlobalID field for this layer, if present.

        Returns:
            The name of the GlobalID field, a UUID string used for unique
            identification across systems. None if not defined.
        """
        metadata = await self._get_layer_metadata()
        return metadata.get("globalIdField")

    async def ids(
        self,
        where: str = "1=1",
        *,
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
    ) -> list[int]:
        """List the object IDs of the features on this layer that match a filter.

        The full list comes back in one request; servers don't page it.
        ArcGIS Online hosted layers reject ``spatial_rel="relation"`` and
        ``"disjoint"`` here; use ``count()`` for those.

        Args:
            where: See ``query()``.
            geometry: See ``query()``.
            in_sr: See ``query()``.
            spatial_rel: See ``query()``.
            relation_param: See ``query()``.
            distance: See ``query()``.
            units: See ``query()``.

        Returns:
            The matching object IDs in ascending order; empty if none match.

        Raises:
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        return await self._ids_op.execute(query_filter)

    async def objectid_field(self) -> str:
        """Name of the OBJECTID field for this layer.

        Uses the metadata's ``objectIdField`` key, else the field typed
        ``esriFieldTypeOID`` (MapServer layers omit the key).

        Returns:
            The name of the OBJECTID field, used for pagination and often as a
            unique identifier for features.

        Raises:
            LayerCapabilityError: If the layer has no OBJECTID field.
        """
        metadata = await self._get_layer_metadata()
        if metadata.get("objectIdField"):
            return metadata["objectIdField"]
        for field in metadata.get("fields") or []:
            if field.get("type") == "esriFieldTypeOID":
                return field["name"]
        raise LayerCapabilityError(f"Layer {self._layer_path} has no OBJECTID field.")

    async def query(
        self,
        where: str = "1=1",
        out_fields: list[str] | str | None = None,
        return_geometry: bool = True,
        out_sr: int | str | None = None,
        apply_coded_values: bool = False,
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
        **kwargs,
    ) -> QueryResult:
        """Execute a query on this layer.

        Args:
            where: WHERE clause (default "1=1" returns all features).
            out_fields: Field names to return. Can be None (→ all), a list, or
                a comma-separated string.
            return_geometry: Include feature geometries in the response.
            out_sr: Output spatial reference WKID for geometries, as an int or
                numeric string. Defaults to the layer's CRS, or to 4326 when
                that CRS is WKT-only or undeclared. Ignored when
                return_geometry is False.
            apply_coded_values: When True, ``to_frame()`` and
                ``to_geodataframe()`` methods in the QueryResult will replace coded
                domain values with their human-readable names automatically.
            geometry: Geometry filter: a shapely geometry, an ESRI JSON dict, or
                a str of ESRI JSON or simple syntax (``x,y`` for a point,
                ``xmin,ymin,xmax,ymax`` for an envelope), which is parsed and
                validated like a dict. geometryType is inferred from it.
            in_sr: WKID or WKT of geometry. Required for a shapely geometry.
                For a dict, pass in_sr or embed a spatialReference, not both;
                with neither, the server assumes the layer's SR.
            spatial_rel: Relationship each feature must have with geometry
                (query geometry REL feature). Defaults to the server's
                intersects. ``"relation"`` requires relation_param. ArcGIS
                Online hosted layers reject ``"relation"`` and
                ``"disjoint"`` here and honor them only in ``count()``.
                Enterprise layers that don't advertise ``"disjoint"`` reject
                it.
            relation_param: 9-character DE-9IM pattern of T, F, *, 0, 1 or 2
                (e.g. ``"T********"``). Required when spatial_rel is
                ``"relation"``, and only then.
            distance: Buffer geometry by this distance (> 0) before
                filtering. Requires units.
            units: Unit of distance. Requires distance; there is no default,
                since Enterprise ignores a distance sent without units.
            **kwargs: Additional query parameters (e.g., orderByFields, resultType).
                resultOffset and resultRecordCount define a window; automatic
                pagination fills that window rather than the whole result set.

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If out_fields contains unknown field names.
            InvalidParameterError: If out_sr is not a WKID while return_geometry
                is True.
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If a named param duplicates its ESRI kwarg.
            InvalidParameterError: If a geometryType kwarg disagrees with the
                geometry.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            InvalidParameterError: If a relationParam kwarg is given without a
                spatialRel kwarg of esriSpatialRelRelation.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )

        result = await self._query_op.execute(
            query_filter,
            out_fields=out_fields,
            return_geometry=return_geometry,
            out_sr=out_sr,
            extra=kwargs,
        )

        if apply_coded_values:
            result = dataclasses.replace(result, apply_coded_values=True)
        return result

    async def query_attachments(
        self,
        *,
        object_ids: list[int] | str | None = None,
        global_ids: list[str] | str | None = None,
        definition_expression: str | None = None,
        attachments_definition_expression: str | None = None,
        attachment_types: list[str] | str | None = None,
        size: tuple[int, ...] | list[int] | str | None = None,
        keywords: list[str] | str | None = None,
        return_url: bool | None = None,
        return_metadata: bool | None = None,
        order_by_fields: str | None = None,
        result_offset: int | None = None,
        result_record_count: int | None = None,
        return_count_only: bool = False,
        **kwargs,
    ) -> AttachmentsQueryResult:
        """Query attachments on this layer.

        Works on both feature service and map service layers. Each ESRI
        queryAttachments parameter is exposed as a named argument. ``return_count_only``
        is only supported on feature service layers.

        At least one feature selector — ``object_ids``, ``global_ids``, or
        ``definition_expression`` — must be supplied. ``object_ids`` and
        ``global_ids`` are mutually exclusive: ESRI silently ignores
        ``object_ids`` when ``global_ids`` is given, so supplying both raises
        rather than dropping one.

        Args:
            object_ids: Parent feature OBJECTIDs to query. Mutually exclusive with
                global_ids; ignored by the server when global_ids is also supplied.
            global_ids: Parent feature GlobalIDs to query. Mutually exclusive with
                object_ids.
            definition_expression: SQL expression filtering parent features.
            attachments_definition_expression: SQL expression filtering attachments.
            attachment_types: Attachment file types to return (e.g. ["jpeg", "pdf"]).
            size: Attachment file size filter in bytes. A single minimum
                (``(1000,)`` or ``"1000"``) returns attachments at least that
                large; a ``(min, max)`` pair or ``"min,max"`` string returns a
                range. A max-only range (``",1000"``) is rejected since the server
                ignores it.
            keywords: Filter attachments by keyword. A single string or a list of
                strings (comma-joined).
            return_url: Include attachment download URLs.
            return_metadata: Include EXIF metadata when available.
            order_by_fields: Fields to sort attachments by.
            result_offset: Number of attachments to skip (pagination).
            result_record_count: Maximum number of attachments to return.
            return_count_only: Return only per-feature attachment counts.
            **kwargs: Additional raw API parameters passed through unchanged.

        Returns:
            AttachmentsQueryResult with attachment groups and field metadata.

        Raises:
            LayerCapabilityError: If the layer does not support queryAttachments, or
                if return_count_only is requested but unsupported (e.g. map layers).
            InvalidParameterError: If no feature selector is supplied, if both
                object_ids and global_ids are supplied, if size is malformed, if
                keywords or return_metadata is requested while the layer disables
                the corresponding property, or if order_by_fields is supplied while
                the layer does not support it.
        """
        if not await self.supports_query_attachments():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support querying attachments."
            )
        if return_count_only and not await self.supports_query_attachments_count_only():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support querying attachment "
                "counts only."
            )

        return await self._query_attachments_op.execute(
            object_ids=object_ids,
            global_ids=global_ids,
            definition_expression=definition_expression,
            attachments_definition_expression=attachments_definition_expression,
            attachment_types=attachment_types,
            size=size,
            keywords=keywords,
            return_url=return_url,
            return_metadata=return_metadata,
            order_by_fields=order_by_fields,
            result_offset=result_offset,
            result_record_count=result_record_count,
            return_count_only=return_count_only,
            **kwargs,
        )

    async def statistics(
        self,
        stats: dict[str, StatisticTuple],
        *,
        group_by: list[str] | str | None = None,
        having: str | None = None,
        where: str = "1=1",
        geometry: BaseGeometry | str | dict | None = None,
        in_sr: int | str | None = None,
        spatial_rel: SpatialRel | None = None,
        relation_param: str | None = None,
        distance: float | None = None,
        units: DistanceUnit | None = None,
        apply_coded_values: bool = False,
    ) -> StatisticsResult:
        """Compute statistics over matching features, optionally per group.

        ``stats`` follows pandas named aggregation:
        ``{"n": ("OBJECTID", "count"), "avg_value": ("VALUE", "avg")}``.
        Percentiles add a value in [0, 1] and optionally ``"asc"`` (default)
        or ``"desc"``: ``{"p90": ("VALUE", "percentile_continuous", 0.9)}``.
        ``percentile_continuous`` interpolates between values (numeric fields
        only); ``percentile_discrete`` returns a value from the data. Most
        ArcGIS Enterprise layers can't page grouped results, so more
        groups than the layer's maxRecordCount raises rather than coming back
        truncated.

        Args:
            stats: Output name → (field, statistic), or for a percentile
                (field, statistic, value) with an optional order. Output
                names become the result's columns.
            group_by: Field names to group by, as a list or a comma-separated
                string. ``"*"`` is not allowed. Groups come back ordered by
                these fields.
            having: HAVING clause over the groups, written against the
                source fields (``"COUNT(OBJECTID) > 10"``), not output names.
                Needs group_by; not allowed with percentiles.
            where: See ``query()``.
            geometry: See ``query()``.
            in_sr: See ``query()``.
            spatial_rel: See ``query()``.
            relation_param: See ``query()``.
            distance: See ``query()``.
            units: See ``query()``.
            apply_coded_values: See ``query()``. Applies to group-by fields.

        Returns:
            StatisticsResult with one row per group (one row when ungrouped).

        Raises:
            InvalidParameterError: If stats fails ``_resolve_stat_specs``.
            InvalidParameterError: If stats or group_by names unknown fields.
            InvalidParameterError: If ``avg``, ``stddev``, ``sum``, ``var``
                or ``percentile_continuous`` is on a non-numeric field.
            InvalidParameterError: If group_by is ``"*"``.
            InvalidParameterError: If an output name equals a group-by field.
            InvalidParameterError: If an output name matches the name ArcGIS
                Enterprise gives a qualified group-by field on joined layers.
            InvalidParameterError: If having is given without group_by.
            InvalidParameterError: If having is given with a percentile.
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If spatial_rel or units is unknown.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If a geometry is given on a layer without
                geometry (a table).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class and the layer's.
            InvalidParameterError: If spatial_rel is ``"relation"`` without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel=``"relation"``.
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
            LayerCapabilityError: If the layer does not support query operations.
            LayerCapabilityError: If the layer does not support statistics.
            LayerCapabilityError: If having is given and the layer does not
                support HAVING clauses.
            LayerCapabilityError: If stats has a percentile and the layer
                does not support percentile statistics.
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
            LayerCapabilityError: If the results are truncated and the layer
                can't page aggregated queries.
        """
        query_filter = await self._resolve_query_filter(
            where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        specs = self._resolve_stat_specs(stats)
        await self._check_statistics_capabilities(specs, having)

        result = await self._statistics_op.execute(
            query_filter, specs=specs, group_by=group_by, having=having
        )

        if apply_coded_values:
            result = dataclasses.replace(result, apply_coded_values=True)
        return result

    async def supported_spatial_relationships(self) -> set[str] | None:
        """Spatial relationships this layer advertises for geometry queries.

        Layers on servers older than 10.9.1, and tables, omit the key, so
        None means "not advertised", not "none supported".

        Returns:
            The advertised ``esriSpatialRel*`` names, or None when the layer
            does not advertise them.
        """
        metadata = await self._get_layer_metadata()
        rels = metadata.get("supportedSpatialRelationships")
        return None if rels is None else set(rels)

    async def supports_attachments(self) -> bool:
        """Whether this layer supports file attachments.

        Returns:
            True if the layer metadata advertises hasAttachments=True.
        """
        metadata = await self._get_layer_metadata()
        return bool(metadata.get("hasAttachments", False))

    async def supports_distinct(self) -> bool:
        """Whether this layer supports distinct-value queries.

        Returns:
            True if the layer advertises supportsDistinct in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsDistinct", False))

    async def supports_having_clause(self) -> bool:
        """Whether this layer supports HAVING clauses on statistics queries.

        Returns:
            True if the layer advertises supportsHavingClause in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsHavingClause", False))

    async def supports_pagination_on_aggregated_queries(self) -> bool:
        """Whether this layer can page distinct and statistics queries.

        Returns:
            True if the layer advertises supportsPaginationOnAggregatedQueries in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsPaginationOnAggregatedQueries", False))

    async def supports_percentile_statistics(self) -> bool:
        """Whether this layer supports percentile statistics.

        Returns:
            True if the layer advertises supportsPercentileStatistics in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsPercentileStatistics", False))

    async def supports_query(self) -> bool:
        """Whether this layer supports query operations.

        Returns:
            True if the layer's capabilities include querying, False otherwise.
        """
        metadata = await self._get_layer_metadata()
        return "query" in metadata.get("capabilities", "").lower()

    async def supports_query_attachments(self) -> bool:
        """Whether this layer supports the queryAttachments operation.

        Returns:
            True if the layer advertises supportsQueryAttachments in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsQueryAttachments", False))

    async def supports_query_attachments_count_only(self) -> bool:
        """Whether this layer supports queryAttachments with returnCountOnly.

        Map service layers do not support returnCountOnly and omit this key.

        Returns:
            True if the layer advertises supportsQueryAttachmentsCountOnly in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsQueryAttachmentsCountOnly", False))

    async def supports_query_attachments_order_by_fields(self) -> bool:
        """Whether this layer supports queryAttachments with orderByFields.

        Returns:
            True if the layer advertises supportsQueryAttachmentsOrderByFields in
            its advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsQueryAttachmentsOrderByFields", False))

    async def supports_query_with_distance(self) -> bool:
        """Whether this layer supports buffering a query geometry by a distance.

        Returns:
            True if the layer advertises supportsQueryWithDistance in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsQueryWithDistance", False))

    async def supports_returning_query_extent(self) -> bool:
        """Whether this layer can return the extent of a query's matches.

        Returns:
            True if the layer advertises supportsReturningQueryExtent in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsReturningQueryExtent", False))

    async def supports_statistics(self) -> bool:
        """Whether this layer supports statistics queries.

        Returns:
            True if the layer advertises supportsStatistics in its
            advancedQueryCapabilities.
        """
        metadata = await self._get_layer_metadata()
        adv = metadata.get("advancedQueryCapabilities", {})
        return bool(adv.get("supportsStatistics", False))

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _check_distinct_capabilities(self) -> None:
        """Check that the layer can return distinct values.

        Raises:
            LayerCapabilityError: If the layer does not support distinct
                queries.
        """
        if not await self.supports_distinct():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support distinct queries."
            )

    async def _check_extent_capabilities(self) -> None:
        """Check that the layer can return a query extent.

        Raises:
            LayerCapabilityError: If the layer has no geometry (a table).
            LayerCapabilityError: If the layer does not support returning a
                query extent.
        """
        if await self.geometry_type() is None:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} has no geometry, so it has no extent."
            )
        if not await self.supports_returning_query_extent():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support returning a query extent."
            )

    async def _check_filter_capabilities(self, query_filter: QueryFilter) -> None:
        """Check that the layer supports the filter's spatial_rel and distance.

        Args:
            query_filter: Filter validated without metadata.

        Raises:
            LayerCapabilityError: If the layer advertises its supported spatial
                relationships and spatial_rel is not among them.
            LayerCapabilityError: If distance is given and the layer does not
                support buffered queries.
        """
        spatial_rel = query_filter.spatial_rel
        if spatial_rel is not None:
            supported = await self.supported_spatial_relationships()
            if (
                supported is not None
                and ESRI_SPATIAL_RELS[spatial_rel] not in supported
            ):
                raise LayerCapabilityError(
                    f"Layer {self._layer_path} does not support spatial_rel="
                    f"{spatial_rel!r}. Supported: {', '.join(sorted(supported))}."
                )
        if (
            query_filter.distance is not None
            and not await self.supports_query_with_distance()
        ):
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support querying with a distance."
            )

    async def _check_statistics_capabilities(
        self, specs: list[StatisticSpec], having: str | None
    ) -> None:
        """Check that the layer can compute the statistics, with having if given.

        Args:
            specs: Statistic specs, validated without layer metadata.
            having: HAVING clause, or None.

        Raises:
            LayerCapabilityError: If the layer does not support statistics.
            LayerCapabilityError: If having is given and the layer does not
                support HAVING clauses.
            LayerCapabilityError: If specs has a percentile and the layer
                does not support percentile statistics.
        """
        if not await self.supports_statistics():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support statistics queries."
            )
        if having is not None and not await self.supports_having_clause():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support HAVING clauses."
            )
        if (
            any(spec.is_percentile for spec in specs)
            and not await self.supports_percentile_statistics()
        ):
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support percentile statistics."
            )

    async def _get_layer_metadata(self) -> dict:
        """Fetch and cache layer-level metadata JSON.

        Subsequent calls return the cached result without I/O.
        """
        if self._layer_metadata is None:
            response = await self._client.get(endpoint=self._layer_path)
            self._layer_metadata = response.json()
        return self._layer_metadata  # type: ignore[return-value]

    async def _resolve_query_filter(
        self,
        where: str,
        *,
        geometry: BaseGeometry | str | dict | None,
        in_sr: int | str | None,
        spatial_rel: SpatialRel | None,
        relation_param: str | None,
        distance: float | None,
        units: DistanceUnit | None,
    ) -> QueryFilter:
        """Build a query filter after checking the layer can run it.

        Covers the metadata-free filter checks and the layer capabilities;
        checks against the layer's fields and geometry type run later, in the
        operation.

        Args:
            where: WHERE clause.
            geometry: Geometry filter.
            in_sr: WKID or WKT of geometry.
            spatial_rel: Simple-name spatial relationship.
            relation_param: DE-9IM pattern for spatial_rel="relation".
            distance: Buffer distance.
            units: Simple-name unit of distance.

        Returns:
            The validated QueryFilter.

        Raises:
            LayerCapabilityError: If the layer does not support query operations.
            InvalidParameterError: If the filter fails ``QueryFilter``'s
                metadata-free checks.
            LayerCapabilityError: If the filter fails
                ``_check_filter_capabilities``.
        """
        if not await self.supports_query():
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support query operations."
            )
        query_filter = QueryFilter(
            where=where,
            geometry=geometry,
            in_sr=in_sr,
            spatial_rel=spatial_rel,
            relation_param=relation_param,
            distance=distance,
            units=units,
        )
        await self._check_filter_capabilities(query_filter)
        return query_filter

    def _resolve_stat_specs(
        self, stats: dict[str, StatisticTuple]
    ) -> list[StatisticSpec]:
        """Build statistic specs from stats, validated without layer metadata.

        Args:
            stats: Output name → statistic tuple.

        Returns:
            One spec per output, in stats order.

        Raises:
            InvalidParameterError: If stats is not a non-empty dict.
            InvalidParameterError: If a stats value is not a tuple of 2 to 4
                items.
            InvalidParameterError: If a spec fails ``StatisticSpec``'s checks.
        """
        if not isinstance(stats, dict) or not stats:
            raise InvalidParameterError(
                "stats must be a non-empty dict of output name → (field, statistic)."
            )
        specs = []
        for name, spec in stats.items():
            if not isinstance(spec, tuple) or not 2 <= len(spec) <= 4:
                raise InvalidParameterError(
                    f"stats[{name!r}] must be (field, statistic), or (field, "
                    f"statistic, value[, order]) for a percentile; got {spec!r}."
                )
            args: tuple[Any, ...] = spec
            specs.append(StatisticSpec(name, *args))
        return specs
