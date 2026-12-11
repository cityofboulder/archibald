"""BaseLayer: shared layer resource base class for ESRI REST API layers."""

from __future__ import annotations

import dataclasses
from typing import Any, Self

from shapely.geometry.base import BaseGeometry
from typing_extensions import deprecated

from archibald.client import ArchieClient
from archibald.exceptions import (
    InvalidParameterError,
    InvalidServiceURL,
    LayerCapabilityError,
)
from archibald.models._literals import DistanceUnit, SpatialRel
from archibald.models.attachments_query_result import AttachmentsQueryResult
from archibald.models.capabilities import AttachmentCapabilities, QueryCapabilities
from archibald.models.extent_result import ExtentResult
from archibald.models.fields_result import FieldsResult
from archibald.models.item_info import ItemInfo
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
from archibald.portal._item_reference import ItemReference
from archibald.serializers._query import ESRI_SPATIAL_RELS
from archibald.services.base import BaseService
from archibald._deprecations import (
    QUERY_KWARG_REPLACEMENTS,
    deprecate_positional,
    resolve_legacy_units,
    warn_replaced_kwargs,
)


class BaseLayer(BaseService):
    """Abstract base for a single layer within an ESRI service.

    Provides layer init, metadata caching, field inspection, and query execution.
    Subclasses must define _service_types and may add editing support.
    """

    def __init__(self, client: ArchieClient, service_path: str, layer_id: int) -> None:
        """Construct a BaseLayer.

        Args:
            client: The ArchieClient instance.
            service_path: Service path validated by BaseService against
                _service_types.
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
    # Construction
    # ------------------------------------------------------------------

    @classmethod
    async def from_item(
        cls,
        client: ArchieClient,
        item: str | ItemInfo,
        *,
        layer_id: int | None = None,
    ) -> Self:
        """Construct a layer of the service a portal item points at.

        An item whose URL ends in a layer id is that layer. Otherwise the
        layer is never assumed, even on a single-layer service: pass
        *layer_id*, or an item page URL with ``sublayer``. The item's URL
        must name this class's service type; the item's ``type`` is
        ignored. The item's host gets the token only if the client already
        trusts it.

        Args:
            client: The ArchieClient instance.
            item: An item id (looked up on the auth's portal), an item page
                URL (looked up on that portal), or an ``ItemInfo``.
            layer_id: The layer's id, for an item that points at a service.

        Returns:
            The layer.

        Raises:
            InvalidParameterError: If *layer_id* and an item page URL's
                ``sublayer`` are both given; if either is given for an item
                that already points at a layer; if neither is given for an
                item that points at a service; if *item* is an invalid item
                id or a URL that isn't an item page.
            InvalidServiceURL: If the item has no URL, or its URL doesn't end
                in one of the class's service types.
            ConfigurationError: If *item* is an item id and the client's auth
                has no portal URL.
            ServiceError: If the item doesn't exist or isn't accessible.
            AuthorizationError: If the item is private and the request has
                no token.
        """
        reference = ItemReference.parse(item)
        if layer_id is not None and reference.sublayer is not None:
            raise InvalidParameterError(
                "Pass layer_id or an item page URL with sublayer, not both."
            )
        requested_id = layer_id if layer_id is not None else reference.sublayer
        info, service_url, url_layer_id = await cls._resolve_item(client, reference)
        if url_layer_id is not None:
            if requested_id is not None:
                source = "layer_id" if layer_id is not None else "sublayer"
                raise InvalidParameterError(
                    f"Item {info.id} already points at layer {url_layer_id} of "
                    f"{service_url}, so drop {source}; use {cls.__name__}"
                    ".from_url() for another layer of the service."
                )
            return cls(client, service_url, url_layer_id)
        if requested_id is None:
            raise InvalidParameterError(
                f"Item {info.id} points at the service {service_url}; pass "
                "layer_id, or an item page URL with sublayer."
            )
        return cls(client, service_url, requested_id)

    @classmethod
    def from_url(cls, client: ArchieClient, url: str) -> Self:
        """Construct the layer from its absolute REST URL.

        Any query string or fragment is ignored, including a token: requests
        authenticate through the client.

        Args:
            client: The ArchieClient instance.
            url: The layer's URL, e.g.
                "https://host/arcgis/rest/services/MyService/FeatureServer/0".

        Returns:
            The layer, with the URL's service part as its path and its last
            segment as its layer id.

        Raises:
            InvalidServiceURL: If the URL isn't absolute, is a portal item
                page, doesn't end in a layer id, or its service part doesn't
                end in one of the class's service types.
        """
        cleaned = cls._clean_url(url)
        service_path, layer_id = cls._split_layer_id(cleaned)
        if layer_id is None:
            raise InvalidServiceURL(
                "Expected a URL ending in "
                f"{cls._describe_service_types('/<layer id>')}, got: {cleaned}"
            )
        return cls(client, service_path, layer_id)

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # Query operations
    # ------------------------------------------------------------------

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
            InvalidParameterError: If the filter (where, geometry, in_sr,
                spatial_rel, relation_param, distance, units) is invalid; see
                ``query()``.
            LayerCapabilityError: If the layer can't run the filter; see
                ``query()``.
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
            InvalidParameterError: If fields names a field more than once.
            InvalidParameterError: If fields includes the object ID field.
            InvalidParameterError: If the filter (where, geometry, in_sr,
                spatial_rel, relation_param, distance, units) is invalid; see
                ``query()``.
            LayerCapabilityError: If the layer can't run the filter; see
                ``query()``.
            LayerCapabilityError: If the layer does not support distinct queries.
            TruncatedResponseError: If the results are truncated and the
                layer can't page aggregated queries.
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

        On ArcGIS Enterprise, the result's ``count`` counts only features
        with geometry, so it can be less than ``count()``; ArcGIS Online
        counts every match. On ArcGIS Online, ``where="1=1"`` can return a
        cached layer extent that is looser than the features' bounds.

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
            The extent and count of the matching features; empty (bounds
            None, count 0) when none with geometry match.

        Raises:
            InvalidParameterError: If out_sr is not a WKID or WKT string.
            InvalidParameterError: If the filter (where, geometry, in_sr,
                spatial_rel, relation_param, distance, units) is invalid; see
                ``query()``.
            LayerCapabilityError: If the layer can't run the filter; see
                ``query()``.
            LayerCapabilityError: If the layer has no geometry (a table).
            LayerCapabilityError: If the layer does not support returning a
                query extent.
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
        FeatureServer docs cap the list at 1 million ids (MapServer docs say
        there is no cap); a response the server flags as truncated raises
        rather than returning a partial list.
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
            InvalidParameterError: If the filter (where, geometry, in_sr,
                spatial_rel, relation_param, distance, units) is invalid; see
                ``query()``.
            LayerCapabilityError: If the layer can't run the filter; see
                ``query()``.
            TruncatedResponseError: If the server flags the response as
                truncated.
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

    @deprecate_positional(
        "out_fields", "return_geometry", "out_sr", "apply_coded_values"
    )
    async def query(
        self,
        where: str = "1=1",
        *,
        out_fields: list[str] | str | None = None,
        return_geometry: bool = True,
        out_sr: int | str | None = None,
        order_by: list[str] | str | None = None,
        result_offset: int | None = None,
        result_record_count: int | None = None,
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

        Results reflect a single point in time, even while the layer is
        edited during paging. Paging fetches the matching object ids first;
        FeatureServer docs cap those at 1 million (see ``ids()``).

        Args:
            where: WHERE clause (default "1=1" returns all features).
            out_fields: Field names to return. Can be None (→ all), a list, or
                a comma-separated string.
            return_geometry: Include feature geometries in the response.
            out_sr: Output spatial reference WKID for geometries, as an int or
                numeric string. Defaults to the layer's CRS, or to 4326 when
                that CRS is WKT-only or undeclared. Ignored when
                return_geometry is False.
            order_by: Sort order: ``"FIELD"`` or ``"FIELD ASC|DESC"`` entries,
                as a list or comma-separated string. Defaults to the
                OBJECTID field ascending.
            result_offset: Number of matching rows to skip (>= 0).
            result_record_count: Number of rows to return (>= 1). With
                result_offset, defines a window that automatic pagination
                fills, even past the layer's maxRecordCount.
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
                since Enterprise ignores a distance sent without units. ESRI
                names (e.g. ``"esriSRUnit_Meter"``) are deprecated but still
                accepted.
            **kwargs: Additional query parameters (e.g., resultType).
                Deprecated; 2.0 removes them in favor of named params. Those
                that already have one (outFields, returnGeometry, outSR, inSR,
                spatialRel, relationParam, geometryType, orderByFields,
                resultOffset, resultRecordCount) warn.

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If out_fields contains unknown field names.
            InvalidParameterError: If out_fields names a field more than once.
            InvalidParameterError: If order_by is malformed or names unknown
                fields.
            InvalidParameterError: If order_by names a field more than once.
            InvalidParameterError: If result_offset or result_record_count is
                not an int in range.
            InvalidParameterError: If a kwarg selects a different response
                mode (e.g. returnCountOnly); the message names the method to use.
            InvalidParameterError: If a resultPaginationToken kwarg is given.
            InvalidParameterError: If out_sr is not a WKID while return_geometry
                is True.
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If spatial_rel is an ESRI name rather than
                its simple name.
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
            TruncatedResponseError: If the server flags the object ids for
                paging, or a single row's response, as truncated.
            TypeError: If more than five positional arguments are given.
            TypeError: If a legacy positional argument is also given by
                keyword.

        Warns:
            DeprecationWarning: If out_fields, return_geometry, out_sr or
                apply_coded_values is passed positionally; 2.0 makes them
                keyword-only.
            DeprecationWarning: If a raw kwarg that has a named replacement
                is given; the message names each replacement.
            DeprecationWarning: If units is an ESRI name; it is mapped to its
                simple name.
        """
        warn_replaced_kwargs("query", kwargs, QUERY_KWARG_REPLACEMENTS, stacklevel=3)
        units = resolve_legacy_units("query", units, stacklevel=3)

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
            order_by=order_by,
            result_offset=result_offset,
            result_record_count=result_record_count,
            extra=kwargs,
        )

        if apply_coded_values:
            result = dataclasses.replace(result, apply_coded_values=True)
        return result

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
        only); ``percentile_discrete`` returns a value from the data.
        ``mean`` is an alias for ``avg``, and ``median`` for
        ``percentile_discrete`` at 0.5; neither takes a value. Most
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
            InvalidParameterError: If stats is not a non-empty dict, or a value
                is not a tuple of 2 to 4 items.
            InvalidParameterError: If a statistic is unknown, or an ESRI name
                rather than its simple name.
            InvalidParameterError: If a percentile has no value, its value is
                not a number in [0, 1], or its order is not ``"asc"`` or
                ``"desc"``.
            InvalidParameterError: If a non-percentile statistic has a value.
            InvalidParameterError: If stats or group_by names unknown fields.
            InvalidParameterError: If group_by names a field more than once.
            InvalidParameterError: If ``avg``, ``stddev``, ``sum``, ``var``
                or ``percentile_continuous`` is on a non-numeric field.
            InvalidParameterError: If group_by is ``"*"``.
            InvalidParameterError: If an output name equals a group-by field.
            InvalidParameterError: If an output name matches the name ArcGIS
                Enterprise gives a qualified group-by field on joined layers.
            InvalidParameterError: If having is given without group_by.
            InvalidParameterError: If having is given with a percentile.
            InvalidParameterError: If the filter (where, geometry, in_sr,
                spatial_rel, relation_param, distance, units) is invalid; see
                ``query()``.
            LayerCapabilityError: If the layer can't run the filter; see
                ``query()``.
            LayerCapabilityError: If the layer does not support statistics.
            LayerCapabilityError: If having is given and the layer does not
                support HAVING clauses.
            LayerCapabilityError: If stats has a percentile and the layer
                does not support percentile statistics.
            TruncatedResponseError: If the results are truncated and the
                layer can't page aggregated queries.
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

    # ------------------------------------------------------------------
    # Attachment operations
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
        capabilities = await self.attachment_capabilities()
        if not capabilities.query:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support querying attachments."
            )
        if return_count_only and not capabilities.query_count_only:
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

    # ------------------------------------------------------------------
    # Capability checks
    # ------------------------------------------------------------------

    async def attachment_capabilities(self) -> AttachmentCapabilities:
        """What this layer supports for attachments, parsed from its metadata.

        Returns:
            The layer's attachment capabilities, built from cached metadata.
        """
        return AttachmentCapabilities.from_metadata(await self._get_layer_metadata())

    async def query_capabilities(self) -> QueryCapabilities:
        """What this layer supports for queries, parsed from its metadata.

        Returns:
            The layer's query capabilities, built from cached metadata.
        """
        return QueryCapabilities.from_metadata(await self._get_layer_metadata())

    @deprecated(
        "supports_attachments() is deprecated and will be removed in 2.0; use "
        "attachment_capabilities().enabled."
    )
    async def supports_attachments(self) -> bool:
        """Whether this layer supports file attachments.

        Deprecated: use ``attachment_capabilities().enabled``.

        Returns:
            True if the layer metadata advertises hasAttachments=True.
        """
        return (await self.attachment_capabilities()).enabled

    @deprecated(
        "supports_query() is deprecated and will be removed in 2.0; use "
        "query_capabilities().query."
    )
    async def supports_query(self) -> bool:
        """Whether this layer supports query operations.

        Deprecated: use ``query_capabilities().query``.

        Returns:
            True if the layer's capabilities include querying, False otherwise.
        """
        return (await self.query_capabilities()).query

    @deprecated(
        "supports_query_attachments() is deprecated and will be removed in 2.0; use "
        "attachment_capabilities().query."
    )
    async def supports_query_attachments(self) -> bool:
        """Whether this layer supports the queryAttachments operation.

        Deprecated: use ``attachment_capabilities().query``.

        Returns:
            True if the layer advertises supportsQueryAttachments in its
            advancedQueryCapabilities.
        """
        return (await self.attachment_capabilities()).query

    @deprecated(
        "supports_query_attachments_count_only() is deprecated and will be "
        "removed in 2.0; use attachment_capabilities().query_count_only."
    )
    async def supports_query_attachments_count_only(self) -> bool:
        """Whether this layer supports queryAttachments with returnCountOnly.

        Deprecated: use ``attachment_capabilities().query_count_only``.

        Map service layers do not support returnCountOnly and omit this key.

        Returns:
            True if the layer advertises supportsQueryAttachmentsCountOnly in its
            advancedQueryCapabilities.
        """
        return (await self.attachment_capabilities()).query_count_only

    @deprecated(
        "supports_query_attachments_order_by_fields() is deprecated and will be "
        "removed in 2.0; use attachment_capabilities().query_order_by_fields."
    )
    async def supports_query_attachments_order_by_fields(self) -> bool:
        """Whether this layer supports queryAttachments with orderByFields.

        Deprecated: use ``attachment_capabilities().query_order_by_fields``.

        Returns:
            True if the layer advertises supportsQueryAttachmentsOrderByFields in
            its advancedQueryCapabilities.
        """
        return (await self.attachment_capabilities()).query_order_by_fields

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _check_distinct_capabilities(self) -> None:
        """Check that the layer can return distinct values.

        Raises:
            LayerCapabilityError: If the layer does not support distinct
                queries.
        """
        if not (await self.query_capabilities()).distinct:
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
        if not (await self.query_capabilities()).returning_query_extent:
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
        capabilities = await self.query_capabilities()
        spatial_rel = query_filter.spatial_rel
        if spatial_rel is not None:
            supported = capabilities.spatial_relationships
            if (
                supported is not None
                and ESRI_SPATIAL_RELS[spatial_rel] not in supported
            ):
                raise LayerCapabilityError(
                    f"Layer {self._layer_path} does not support spatial_rel="
                    f"{spatial_rel!r}. Supported: {', '.join(sorted(supported))}."
                )
        if query_filter.distance is not None and not capabilities.query_with_distance:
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
        capabilities = await self.query_capabilities()
        if not capabilities.statistics:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support statistics queries."
            )
        if having is not None and not capabilities.having_clause:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support HAVING clauses."
            )
        if (
            any(spec.is_percentile for spec in specs)
            and not capabilities.percentile_statistics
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
        if not (await self.query_capabilities()).query:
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
