"""Layer: one layer or table of an ESRI FeatureServer or MapServer service."""

from __future__ import annotations

import dataclasses
import warnings
from datetime import tzinfo
from pathlib import Path
from typing import Any, BinaryIO, Iterable, Self

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry.base import BaseGeometry
from archibald.client import Client
from archibald.errors import fetch_all_or_raise
from archibald.exceptions import (
    InvalidParameterError,
    InvalidServiceURL,
    LayerCapabilityError,
)
from archibald.models._literals import DistanceUnit, SpatialRel
from archibald.models.apply_edits_result import ApplyEditsResult
from archibald.models.attachments_query_result import AttachmentsQueryResult
from archibald.models.attachments_result import AttachmentsResult
from archibald.models.capabilities import (
    AttachmentCapabilities,
    EditCapabilities,
    QueryCapabilities,
)
from archibald.models.edit_fields_info import EditFieldsInfo
from archibald.models.extent_result import ExtentResult
from archibald.models.fields_result import FieldsResult
from archibald.models.item_info import ItemInfo
from archibald.models.query_result import QueryResult
from archibald.models.statistics import StatisticSpec, StatisticTuple
from archibald.models.statistics_result import StatisticsResult
from archibald.operations.apply_edits import ApplyEditsOperation
from archibald.operations.attachments import (
    AddAttachmentsOperation,
    DeleteAttachmentsOperation,
    UpdateAttachmentsOperation,
)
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
from archibald.serializers._coercions import recode_domains
from archibald.serializers._keys import (
    canonicalize_hashes,
    canonicalize_keys,
    key_where_clause,
)
from archibald.serializers._query import ESRI_SPATIAL_RELS
from archibald.serializers._time_zones import layer_zone
from archibald.services.service import Service


class Layer:
    """One layer or table of an ESRI FeatureServer or MapServer service.

    A layer has a service rather than being one: build it with
    ``Layer(service, layer_id)``, ``Layer.from_url`` or ``Layer.from_item``.
    Tables are layers too (``geometry_type()`` is None). What a layer
    supports, including editing, comes from its metadata: a method the layer
    can't run raises ``LayerCapabilityError`` before sending a request.
    """

    _service_class: type[Service] = Service

    def __init__(self, service: Service, layer_id: int) -> None:
        """Construct a layer of a service. Sends no request.

        Args:
            service: The service the layer belongs to. Layers built from one
                service share its cached metadata.
            layer_id: Layer id within the service (e.g., 0, 1, 2). Not
                checked against the service.

        Raises:
            InvalidServiceURL: If the service isn't a FeatureServer or
                MapServer (e.g. a GeocodeService).
        """
        accepted = self._service_class._service_types
        if service.kind not in accepted:
            raise InvalidServiceURL(
                "Expected a service ending in "
                f"{self._service_class._describe_service_types()}, "
                f"got: {service._service_path}"
            )
        self._service = service
        self._layer_id = layer_id
        self._layer_path = f"{service._service_path}/{layer_id}"
        self._layer_metadata: dict | None = None
        self._count_op = QueryCountOperation(self)
        self._distinct_op = QueryDistinctOperation(self)
        self._extent_op = QueryExtentOperation(self)
        self._ids_op = QueryIdsOperation(self)
        self._query_op = QueryOperation(self)
        self._query_attachments_op = QueryAttachmentsOperation(self)
        self._statistics_op = QueryStatisticsOperation(self)
        self._apply_edits_op = ApplyEditsOperation(self)
        self._add_attachments_op = AddAttachmentsOperation(self)
        self._update_attachments_op = UpdateAttachmentsOperation(self)
        self._delete_attachments_op = DeleteAttachmentsOperation(self)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def layer_id(self) -> int:
        """The layer's id within its service."""
        return self._layer_id

    @property
    def service(self) -> Service:
        """The service this layer belongs to."""
        return self._service

    @property
    def _client(self) -> Client:
        """The service's client, which every request goes through."""
        return self._service._client

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    @classmethod
    async def from_item(
        cls,
        client: Client,
        item: str | ItemInfo,
        *,
        layer_id: int | None = None,
        layer_name: str | None = None,
    ) -> Self:
        """Construct a layer of the service a portal item points at.

        An item whose URL ends in a layer id is that layer. Otherwise the
        layer is never assumed, even on a single-layer service: pass
        *layer_id*, *layer_name*, or an item page URL with ``sublayer``. The
        item's URL must name this class's service type; the item's ``type``
        is ignored. The item's host gets the token only if the client
        already trusts it.

        Args:
            client: The client to send requests with.
            item: An item id (looked up on the auth's portal), an item page
                URL (looked up on that portal), or an ``ItemInfo``.
            layer_id: The layer's id, for an item that points at a service.
            layer_name: The layer's or table's name on the server, for an
                item that points at a service; case-sensitive. The item's
                title works too when the service has exactly one layer.
                Costs one request for the service's layers.

        Returns:
            The layer.

        Raises:
            InvalidParameterError: If more than one of *layer_id*,
                *layer_name* and an item page URL's ``sublayer`` is given; if
                any is given for an item that already points at a layer; if
                none is given for an item that points at a service; if
                *layer_name* matches no layer or several; if *item* is an
                invalid item id or a URL that isn't an item page.
            InvalidServiceURL: If the item has no URL, or its URL doesn't end
                in one of the class's service types.
            ConfigurationError: If *item* is an item id and the client's auth
                has no portal URL.
            ServiceError: If the item doesn't exist or isn't accessible.
            AuthorizationError: If the item is private and the request has
                no token.
        """
        # The item's id, portal and sublayer, read from the argument (no request)
        reference = ItemReference.parse(item)

        # Which of layer_id, layer_name or sublayer the caller gave, and its value
        requested = cls._resolve_requested_layer(
            layer_id, layer_name, reference.sublayer
        )

        # The item, and its URL split into the service URL and any trailing layer id
        info, service_url, item_layer_id = await cls._service_class._resolve_item(
            client, reference
        )

        # The layer to open: an id (from the item's URL or the caller) or a name
        target = cls._resolve_target_layer(info, service_url, item_layer_id, requested)
        service = cls._service_class(client, service_url)

        # The id of the layer with that name (or the item's title), from the listing
        if isinstance(target, str):
            target = await cls._resolve_layer_name(service, target, info.title)
        return cls(service, target)

    @classmethod
    def from_url(cls, client: Client, url: str) -> Self:
        """Construct the layer from its absolute REST URL.

        Any query string or fragment is ignored, including a token: requests
        authenticate through the client.

        Args:
            client: The client to send requests with.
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
        service_class = cls._service_class
        cleaned = service_class._clean_url(url)
        service_path, layer_id = service_class._split_layer_id(cleaned)
        if layer_id is None:
            raise InvalidServiceURL(
                "Expected a URL ending in "
                f"{service_class._describe_service_types('/<layer id>')}, "
                f"got: {cleaned}"
            )
        return cls(service_class(client, service_path), layer_id)

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    async def crs(self) -> int | str | None:
        """The service's spatial reference system; see ``Service.crs()``."""
        return await self._service.crs()

    async def description(self) -> str:
        """The service's description, not the layer's; see ``Service.description()``."""
        return await self._service.description()

    async def edit_fields_info(self) -> EditFieldsInfo | None:
        """The layer's editor-tracking fields, from layer metadata.

        Returns:
            The creation and edit date fields, the creator and editor fields,
            and the zone the date fields are stored in; None when editor
            tracking is off.
        """
        return EditFieldsInfo.from_metadata(await self._get_layer_metadata())

    async def fields(self) -> FieldsResult:
        """Field definitions from layer metadata.

        Returns:
            FieldsResult providing access to field names and definitions.
        """
        field_list = (await self._get_layer_metadata()).get("fields") or []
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

    async def layer_type(self) -> str:
        """ESRI layer type from layer metadata.

        Returns:
            e.g. ``"Feature Layer"``, ``"Table"``, ``"Group Layer"`` or
            ``"Raster Layer"``; empty when the metadata has no ``type``.
        """
        return (await self._get_layer_metadata()).get("type", "")

    async def max_record_count(self) -> int:
        """The service's maximum records per request; see ``Service.max_record_count()``."""
        return await self._service.max_record_count()

    async def name(self) -> str:
        """The layer's name on the server, from layer metadata.

        Returns:
            The name; empty when the metadata has no ``name``.
        """
        return (await self._get_layer_metadata()).get("name", "")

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

    async def time_zone(self, field: str | None = None) -> tzinfo | None:
        """The zone a field's dates are stored in, from layer metadata.

        Editor-tracking date fields can have their own zone; see
        ``edit_fields_info()``. Every other field uses the layer's
        ``dateFieldsTimeReference``.

        Args:
            field: A field name (case-sensitive), or None for the layer's zone.

        Returns:
            A ``zoneinfo.ZoneInfo``, or a fixed ``datetime.timezone`` for a
            daylight-saving-free offset that isn't whole hours. UTC when the
            layer declares no zone. None when the layer says its dates are in
            an unknown zone, or names a zone this library doesn't know.

        Raises:
            InvalidParameterError: If the layer has no field named *field*.
        """
        metadata = await self._get_layer_metadata()
        if field is not None:
            (await self.fields())._resolve_names([field])
            info = EditFieldsInfo.from_metadata(metadata)
            if info and field in (info.creation_date_field, info.edit_date_field):
                return info.time_zone
        return layer_zone(metadata, metadata.get("dateFieldsTimeReference"))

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
                since Enterprise ignores a distance sent without units.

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
            TruncatedResponseError: If the server flags the object ids for
                paging, or a single row's response, as truncated.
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
            order_by=order_by,
            result_offset=result_offset,
            result_record_count=result_record_count,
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
        truncated. Date ``min``, ``max``, ``percentile_discrete`` and
        group-by values come back as UTC instants, even on layers that store
        dates in another zone; see ``time_zone()``.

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
    # Edit operations
    # ------------------------------------------------------------------

    async def append(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        *,
        rollback_on_failure: bool = True,
        apply_coded_values: bool = False,
        use_server_async: bool | None = None,
        max_batch_bytes: int | None = None,
        poll_timeout: float | None = None,
    ) -> ApplyEditsResult:
        """Add all rows in df as new features.

        Convenience wrapper around apply_edits(adds=df). Raises LayerCapabilityError
        if the layer does not support applyEdits.

        Args:
            df: Rows to add. OBJECTIDs are excluded from the payload.
            apply_coded_values: When True, translate human-readable domain names
                back to their raw codes before serialization.
            rollback_on_failure: Passed to apply_edits; see there.
            use_server_async: Passed to apply_edits; see there.
            max_batch_bytes: Passed to apply_edits; see there.
            poll_timeout: Passed to apply_edits; see there.

        Returns:
            ApplyEditsResult with add results for each row.
        """
        return await self.apply_edits(
            adds=df,
            rollback_on_failure=rollback_on_failure,
            apply_coded_values=apply_coded_values,
            use_server_async=use_server_async,
            max_batch_bytes=max_batch_bytes,
            poll_timeout=poll_timeout,
        )

    async def apply_edits(
        self,
        adds: pd.DataFrame | gpd.GeoDataFrame | None = None,
        updates: pd.DataFrame | gpd.GeoDataFrame | None = None,
        deletes: pd.DataFrame | pd.Series | list[int] | None = None,
        *,
        rollback_on_failure: bool = True,
        apply_coded_values: bool = False,
        use_server_async: bool | None = None,
        max_batch_bytes: int | None = None,
        poll_timeout: float | None = None,
    ) -> ApplyEditsResult:
        """Add, update, and/or delete features in a single batched operation.

        Requires the layer's Editing capability, which MapServer layers never
        have. Validates it, then delegates all serialization, batching, and
        posting to ApplyEditsOperation.

        A GeoDataFrame's geometry is sent with its CRS, and the server projects
        it to the layer's. Without a CRS, the server reads the coordinates as
        being in the layer's.

        Rollback applies per POST batch, not across batches: when a large edit
        spans several batches, a failure in one batch does not roll back
        batches that already succeeded.

        Args:
            adds: Rows to add as new features. OBJECTIDs are excluded.
            updates: Rows to update (must include the OBJECTID column).
            deletes: OBJECTIDs to delete — list[int], DataFrame with an OBJECTID
                column, or a Series of integer OBJECTIDs.
            rollback_on_failure: When True (ESRI's default), a batch is applied
                only if every edit in it succeeds. When False, the edits that
                succeed are applied and failures are reported per item. Layers
                that do not advertise supportsRollbackOnFailureParameter always
                roll back; requesting False on one emits a warning.
            apply_coded_values: When True, translate human-readable domain names
                in the DataFrame back to their raw codes before serialization.
            use_server_async: Whether batches use server-side async processing.
                True sends every batch async; False always sends synchronously,
                so each failed batch has a definite outcome unless the request
                itself times out. None falls back to the client's
                use_server_async, and if that is also None, uses async only
                when the edit spans more than one batch and the layer supports
                it. True on a layer without async support emits a warning and
                sends synchronously.
            max_batch_bytes: Soft upper bound, in bytes, for each POST body.
                Smaller batches commit faster and put fewer edits at stake when
                one fails. Defaults to the client's max_batch_bytes.
            poll_timeout: Maximum seconds to wait for each async batch to
                complete. Defaults to the client's job_timeout. Ignored when
                batches are sent synchronously.

        Returns:
            ApplyEditsResult with all add, update, and delete results merged.
            A batch that fails as a whole is returned as ``success=False``
            items rather than raised; see ApplyEditsOperation.execute.

        Raises:
            LayerCapabilityError: If the layer does not support edit operations.
            InvalidParameterError: If max_batch_bytes is not positive or
                exceeds MAX_BATCH_BYTES.

        Warns:
            UserWarning: If rollback_on_failure=False but the layer does not
                support disabling rollback, or if use_server_async resolves to
                True but the layer does not support async applyEdits.
            UserWarning: For each column outside the layer's editable fields,
                which is not sent.
            UserWarning: If adds or updates is a GeoDataFrame and the layer is
                a table; the geometry is not sent.
            UserWarning: For each column with values that can't be converted
                to the field's type (sent as null), fractional parts in an
                integer field or strings over the field's length (truncated),
                or timezone-naive datetimes (sent as UTC).
            FutureWarning: For each Date column with strings that aren't
                ISO 8601 and were parsed by guessing their format.
        """
        await self._check_edit_capabilities()
        (
            rollback_on_failure,
            use_server_async,
        ) = await self._resolve_rollback_and_server_async(
            rollback_on_failure, use_server_async
        )
        return await self._apply_edits_op.execute(
            adds=adds,
            updates=updates,
            deletes=deletes,
            rollback_on_failure=rollback_on_failure,
            apply_coded_values=apply_coded_values,
            use_server_async=use_server_async,
            max_batch_bytes=max_batch_bytes,
            poll_timeout=poll_timeout,
        )

    async def sync(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        key_fields: list[str],
        *,
        hash_field: str | None = None,
        rollback_on_failure: bool = True,
        apply_coded_values: bool = False,
        use_server_async: bool | None = None,
        max_batch_bytes: int | None = None,
        poll_timeout: float | None = None,
    ) -> ApplyEditsResult:
        """Full sync: add new features, update existing features, delete removed features.

        Requires the layer's Editing capability, which MapServer layers never
        have. Reads every feature's OBJECTID and key fields (no geometry),
        then adds the rows that match no feature, updates the rest with their
        OBJECTID set, and deletes the features no row matched, including any
        with a null key. Keys on both sides are converted as the write sends
        them, so keys written differently still match. After sync, the
        layer's keyed contents mirror df.

        Args:
            df: Source DataFrame or GeoDataFrame representing the desired state.
            key_fields: Column names whose combined values uniquely identify a
                feature. Used to match rows in df against existing layer features.
            hash_field: Editable String field holding a hash you compute of
                each row's contents. A matched row whose hash equals its
                feature's is not sent; a null hash on either side always
                updates. None sends every matched row.
            apply_coded_values: When True, translate human-readable domain names
                back to their raw codes once, before matching keys and writing.
            rollback_on_failure: Passed to apply_edits; see there.
            use_server_async: Passed to apply_edits; see there.
            max_batch_bytes: Passed to apply_edits; see there.
            poll_timeout: Passed to apply_edits; see there.

        Returns:
            ApplyEditsResult with add, update, and delete results.

        Raises:
            LayerCapabilityError: If the layer does not support applyEdits or query operations.
            InvalidParameterError: If key_fields is empty, names a column
                missing from df or the layer, or names a field of a type that
                can't be a key (see the user guide's Key fields).
            InvalidParameterError: If a key can't find its feature again:
                null, not convertible to its field's type, an Integer with a
                fractional part, a String longer than its field, a Date
                string that isn't ISO 8601, or shared by two rows.
            InvalidParameterError: If a row matches more than one feature, or
                matches none while a key field can't be written (OBJECTID,
                GlobalID or not editable).
            InvalidParameterError: If hash_field isn't a column of df, is one
                of key_fields, isn't an editable String field of the layer,
                or holds a value longer than the field.
        """
        await self._check_edit_capabilities()
        if apply_coded_values:
            df = recode_domains(df, await self.fields(), direction="to_esri")
        adds_df, updates_df, deletes_df = await self._diff(
            df, key_fields, hash_field=hash_field, find_deletes=True
        )
        return await self.apply_edits(
            adds=adds_df if not adds_df.empty else None,
            updates=updates_df if not updates_df.empty else None,
            deletes=deletes_df if not deletes_df.empty else None,
            rollback_on_failure=rollback_on_failure,
            use_server_async=use_server_async,
            max_batch_bytes=max_batch_bytes,
            poll_timeout=poll_timeout,
        )

    async def upsert(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        key_fields: list[str],
        *,
        hash_field: str | None = None,
        rollback_on_failure: bool = True,
        apply_coded_values: bool = False,
        use_server_async: bool | None = None,
        max_batch_bytes: int | None = None,
        poll_timeout: float | None = None,
    ) -> ApplyEditsResult:
        """Add new features and update existing features matched by key_fields.

        Requires the layer's Editing capability, which MapServer layers never
        have. Reads only the features whose key could match a row (OBJECTID
        and key fields, no geometry), in batches of up to 1,000 values, so a
        small df costs one lookup request. Then adds the rows that match no
        feature and updates the rest with their OBJECTID set. Keys on both
        sides are converted as the write sends them, so keys written
        differently still match. Never deletes.

        Args:
            df: Source DataFrame or GeoDataFrame.
            key_fields: Column names whose combined values uniquely identify a
                feature. Used to match rows in df against existing layer features.
            hash_field: Editable String field holding a hash you compute of
                each row's contents. A matched row whose hash equals its
                feature's is not sent; a null hash on either side always
                updates. None sends every matched row.
            apply_coded_values: When True, translate human-readable domain names
                back to their raw codes once, before matching keys and writing.
            rollback_on_failure: Passed to apply_edits; see there.
            use_server_async: Passed to apply_edits; see there.
            max_batch_bytes: Passed to apply_edits; see there.
            poll_timeout: Passed to apply_edits; see there.

        Returns:
            ApplyEditsResult with add and update results.

        Raises:
            LayerCapabilityError: If the layer does not support applyEdits or query operations.
            InvalidParameterError: If key_fields is empty, names a column
                missing from df or the layer, or names a field of a type that
                can't be a key (see the user guide's Key fields).
            InvalidParameterError: If a key can't find its feature again:
                null, not convertible to its field's type, an Integer with a
                fractional part, a String longer than its field, a Date
                string that isn't ISO 8601, or shared by two rows.
            InvalidParameterError: If a row matches more than one feature, or
                matches none while a key field can't be written (OBJECTID,
                GlobalID or not editable).
            InvalidParameterError: If hash_field isn't a column of df, is one
                of key_fields, isn't an editable String field of the layer,
                or holds a value longer than the field.
        """
        await self._check_edit_capabilities()
        if apply_coded_values:
            df = recode_domains(df, await self.fields(), direction="to_esri")
        adds_df, updates_df, _ = await self._diff(
            df, key_fields, hash_field=hash_field, find_deletes=False
        )
        return await self.apply_edits(
            adds=adds_df if not adds_df.empty else None,
            updates=updates_df if not updates_df.empty else None,
            rollback_on_failure=rollback_on_failure,
            use_server_async=use_server_async,
            max_batch_bytes=max_batch_bytes,
            poll_timeout=poll_timeout,
        )

    # ------------------------------------------------------------------
    # Attachment operations
    # ------------------------------------------------------------------

    async def add_attachments(
        self,
        object_ids: int | Iterable[int],
        files: Path | BinaryIO | bytes | Iterable[Path | BinaryIO | bytes],
        filenames: str | None | Iterable[str | None] = None,
        content_types: str | None | Iterable[str | None] = None,
    ) -> AttachmentsResult:
        """Attach one or more files to one or more features.

        Accepts three calling modes:

        * **Single** — one ``int`` object_id and one file object: attach a
          single file to one feature.
        * **Fan-out** — one ``int`` object_id and an iterable of files: attach
          multiple files to the same feature concurrently.
        * **Multi** — iterables of object_ids and files: attach one file per
          feature, all concurrently. Object IDs may be repeated to attach
          multiple files to the same feature.

        Args:
            object_ids: Feature OBJECTID(s) to attach files to.
            files: File(s) to attach. Each item may be a pathlib.Path, an open
                binary file object, or raw bytes.
            filenames: Filename override(s). In single mode, a plain ``str``
                (or ``None`` to auto-detect). In fan-out / multi mode, an
                iterable of per-item overrides (or ``None`` to auto-detect
                all). Required per-item for any raw bytes entries.
            content_types: MIME type override(s). When omitted or ``None`` for
                an item, the type is guessed from the resolved filename and
                falls back to ``application/octet-stream``.

        Returns:
            AttachmentsResult with one result per input file, in input order.
            ESRI only accepts a fixed set of file formats (see
            https://developers.arcgis.com/documentation/glossary/attachment/).
            Files the server rejects, such as unsupported types, are returned
            as ``success=False`` results (see ``has_failures`` and ``failed``)
            rather than raised, as is any other per-file failure (unreadable
            file, transport error, HTTP error status, malformed response);
            none of them abort the other uploads. Failures that did not come
            from an ESRI error dict carry ``error["exception"]`` and
            ``error["outcome_unknown"]``. When the latter is True the server
            may have attached the file anyway, so retrying could duplicate it.

        Raises:
            LayerCapabilityError: If the layer does not support attachments or
                edit operations.
            InvalidParameterError: If any iterables differ in length, or if a
                bytes file has no resolvable filename.
        """
        await self._check_attachment_edit_capabilities()
        oids, fs, fns, cts, _ = self._normalize_attachment_inputs(
            object_ids, files, filenames, content_types
        )
        return await self._add_attachments_op.execute(oids, fs, fns, cts)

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

    async def delete_attachments(
        self,
        object_ids: int | Iterable[int],
        attachment_ids: int | Iterable[int],
    ) -> AttachmentsResult:
        """Delete one or more attachments from one or more features.

        Pairs are grouped by OBJECTID so that all attachments on the same
        feature are removed in a single request.

        Accepts three calling modes:

        * **Single** — scalar ``object_id`` and ``attachment_id``: delete one
          attachment from one feature.
        * **Fan-out** — scalar ``object_id`` and an iterable of
          ``attachment_ids``: delete multiple attachments from the same feature
          in a single batched request.
        * **Multi** — iterables of object_ids and attachment_ids: delete one
          attachment per pair, concurrently. Object IDs may be repeated when
          deleting multiple attachments from the same feature.

        Args:
            object_ids: Feature OBJECTID(s) whose attachments are being deleted.
            attachment_ids: Attachment ID(s) to delete, one per object_id entry.

        Returns:
            AttachmentsResult with one result per input pair, in input order.
            If a feature's request fails, every pair in it is returned as a
            ``success=False`` result (``object_id`` is the attachment ID)
            rather than raised, and the other features' deletes are
            unaffected. Failures that did not come from an ESRI error dict
            carry ``error["exception"]`` and ``error["outcome_unknown"]``. When
            the latter is True the attachments may have been deleted anyway;
            a retry can then report them as not found.

        Raises:
            LayerCapabilityError: If the layer does not support attachments or
                edit operations.
            InvalidParameterError: If object_ids and attachment_ids differ in length.
        """
        await self._check_attachment_edit_capabilities()
        oids, att_ids = self._normalize_delete_inputs(object_ids, attachment_ids)
        return await self._delete_attachments_op.execute(oids, att_ids)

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
        )

    async def update_attachments(
        self,
        object_ids: int | Iterable[int],
        attachment_ids: int | Iterable[int],
        files: Path | BinaryIO | bytes | Iterable[Path | BinaryIO | bytes],
        filenames: str | None | Iterable[str | None] = None,
        content_types: str | None | Iterable[str | None] = None,
    ) -> AttachmentsResult:
        """Replace the files of one or more existing attachments.

        Accepts three calling modes:

        * **Single** — scalar ``object_id``, ``attachment_id``, and one file:
          replace a single attachment on one feature.
        * **Fan-out** — scalar ``object_id``, an iterable of ``attachment_ids``
          and an iterable of files: replace multiple attachments on the same
          feature concurrently.
        * **Multi** — iterables of object_ids, attachment_ids, and files:
          replace one attachment per entry, all concurrently. Object IDs may be
          repeated when updating multiple attachments on the same feature.

        Args:
            object_ids: Feature OBJECTID(s) owning the attachments.
            attachment_ids: ID(s) of the existing attachments to replace.
            files: Replacement file(s). Each item may be a pathlib.Path, an
                open binary file object, or raw bytes.
            filenames: Filename override(s). In single mode, a plain ``str``
                (or ``None`` to auto-detect). In fan-out / multi mode, an
                iterable of per-item overrides (or ``None`` to auto-detect
                all). Required per-item for any raw bytes entries.
            content_types: MIME type override(s). When omitted or ``None`` for
                an item, the type is guessed from the resolved filename and
                falls back to ``application/octet-stream``.

        Returns:
            AttachmentsResult with one result per input file, in input order.
            ESRI only accepts a fixed set of file formats (see
            https://developers.arcgis.com/documentation/glossary/attachment/).
            Files the server rejects, such as unsupported types, are returned
            as ``success=False`` results (see ``has_failures`` and ``failed``)
            rather than raised, as is any other per-file failure (unreadable
            file, transport error, HTTP error status, malformed response);
            none of them abort the other updates. Failures that did not come
            from an ESRI error dict carry ``error["exception"]`` and
            ``error["outcome_unknown"]``. When the latter is True the server
            may have replaced the file anyway; retrying is safe.

        Raises:
            LayerCapabilityError: If the layer does not support attachments or
                does not support updating.
            InvalidParameterError: If any iterables differ in length, or if a
                bytes file has no resolvable filename.
        """
        await self._check_attachment_update_capabilities()
        oids, fs, fns, cts, att_ids = self._normalize_attachment_inputs(
            object_ids, files, filenames, content_types, attachment_ids
        )
        return await self._update_attachments_op.execute(oids, fs, fns, cts, att_ids)

    # ------------------------------------------------------------------
    # Capability checks
    # ------------------------------------------------------------------

    async def attachment_capabilities(self) -> AttachmentCapabilities:
        """What this layer supports for attachments, parsed from its metadata.

        Returns:
            The layer's attachment capabilities, built from cached metadata.
        """
        return AttachmentCapabilities.from_metadata(await self._get_layer_metadata())

    async def edit_capabilities(self) -> EditCapabilities:
        """What this layer supports for editing, parsed from its metadata.

        Returns:
            The layer's edit capabilities, built from cached metadata.
        """
        return EditCapabilities.from_metadata(await self._get_layer_metadata())

    async def query_capabilities(self) -> QueryCapabilities:
        """What this layer supports for queries, parsed from its metadata.

        Returns:
            The layer's query capabilities, built from cached metadata.
        """
        return QueryCapabilities.from_metadata(await self._get_layer_metadata())

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _check_attachment_edit_capabilities(self) -> None:
        """Check that the layer can add and delete attachments.

        Raises:
            LayerCapabilityError: If the layer does not support attachments or
                edit operations.
        """
        if not (await self.attachment_capabilities()).enabled:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support attachments."
            )
        await self._check_edit_capabilities()

    async def _check_attachment_update_capabilities(self) -> None:
        """Check that the layer can update attachments.

        Raises:
            LayerCapabilityError: If the layer does not support attachments or
                does not support updating.
        """
        if not (await self.attachment_capabilities()).enabled:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support attachments."
            )
        if not (await self.edit_capabilities()).update:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support updating attachments."
            )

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

    async def _check_edit_capabilities(self) -> None:
        """Check that the layer can apply edits.

        Raises:
            LayerCapabilityError: If the layer does not support edit operations.
        """
        if not (await self.edit_capabilities()).apply_edits:
            raise LayerCapabilityError(
                f"Layer {self._layer_path} does not support edit operations."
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

    @staticmethod
    def _check_multiple_matches(
        df_keys: pd.DataFrame, pairs: pd.DataFrame, oid_field: str
    ) -> None:
        """Refuse rows whose key matches more than one feature.

        Such a row can't say which feature to update. The layer's features
        share that key, often because earlier upserts added duplicates, and
        the extras have to be removed before the row can update one.

        Args:
            df_keys: The rows' key values, as given, by position.
            pairs: One row per row-feature match, with the row's position in
                ``row`` and the feature's OBJECTID in ``oid``.
            oid_field: Name of the OBJECTID field, for the message.

        Raises:
            InvalidParameterError: If a row appears in more than one pair,
                listing up to 5 rows' keys with the OBJECTIDs they match.
        """
        shared = pairs[pairs["row"].duplicated(keep=False)]
        if shared.empty:
            return
        oids_by_row = shared.groupby("row")["oid"].agg(list)
        shown = oids_by_row.head(5)
        names = df_keys.columns.tolist()
        keys = df_keys.iloc[shown.index.to_numpy()].itertuples(index=False, name=None)
        examples = [
            ", ".join(f"{name}={value}" for name, value in zip(names, key))
            + f" -> {oids}"
            for key, oids in zip(keys, shown)
        ]
        raise InvalidParameterError(
            f"{len(oids_by_row)} row(s) match more than one feature on key_fields "
            f"{names}, so there's no single feature to update. Remove the "
            f"layer's extra features with these keys, then run again. Rows and "
            f"the {oid_field}s they match:\n  " + "\n  ".join(examples)
        )

    @staticmethod
    def _check_unmatched_keys(df_keys: pd.DataFrame, fields: FieldsResult) -> None:
        """Refuse rows that match no feature when the server won't store their key.

        A row that matches no feature is added as a new feature. The write
        sends only editable fields, and the server assigns OID and GlobalID
        values itself, so a key on any other field is lost: the new feature
        gets the server's value or none. The next run can't find it by the
        row's key and adds the row again. With such a key, every row has to
        match an existing feature.

        Args:
            df_keys: The key values, as given, of the rows that matched no
                feature.
            fields: The layer's field definitions.

        Raises:
            InvalidParameterError: If df_keys has rows and a key field is an
                OID or GlobalID field or isn't editable, listing up to 5
                rows' keys.
        """
        editable = set(fields.filter(editable=True).names)
        types = fields.field_type_map
        server_set = ("esriFieldTypeOID", "esriFieldTypeGlobalID")
        locked = [
            name
            for name in df_keys.columns
            if types[name] in server_set or name not in editable
        ]
        if not locked or df_keys.empty:
            return
        names = df_keys.columns.tolist()
        examples = [
            ", ".join(f"{name}={value}" for name, value in zip(names, key))
            for key in df_keys.head(5).itertuples(index=False, name=None)
        ]
        raise InvalidParameterError(
            f"{len(df_keys)} row(s) match no feature, and key_fields {locked} "
            "can't be written (set by the server, or not editable), so these "
            "rows can't be added with their keys and would be added again on "
            "every run. Check that their keys exist in the layer, or key on "
            "fields you can write. Rows:\n  " + "\n  ".join(examples)
        )

    async def _diff(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        key_fields: list[str],
        *,
        hash_field: str | None,
        find_deletes: bool,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Split df into adds, updates and deletes by matching its keys to the layer's.

        Keys on both sides are converted as the write would send them (see
        ``canonicalize_keys``), so keys written differently still match.
        Features with a null key match no row.

        Args:
            df: Input DataFrame or GeoDataFrame to diff against the layer.
            key_fields: Column names that jointly identify a feature.
            hash_field: Column holding each row's caller-computed hash, also
                read from the layer; a matched row whose hash equals its
                feature's is left out of the updates. None sends every
                matched row.
            find_deletes: Read every feature and return those no row matched
                as deletes, for sync. When False, read only the features
                whose key could match a row, in batches (see _query_keys),
                and return no deletes.

        Returns:
            Tuple of (adds_df, updates_df, deletes_df):
                adds_df: Rows of df that match no feature.
                updates_df: Rows that match a feature, with its OBJECTID set;
                    with hash_field, only those whose hash or their
                    feature's is null or differs.
                deletes_df: With find_deletes, the features no row matched,
                    with the OBJECTID followed by the key fields, as the
                    server returns them; otherwise empty.

        Raises:
            InvalidParameterError: If a key can't match its feature (see _resolve_keys).
            InvalidParameterError: If hash_field can't be stored (see
                _resolve_hash_field).
            InvalidParameterError: If a row matches more than one feature
                (see _check_multiple_matches).
            InvalidParameterError: If a key field isn't editable and a row
                matches no feature (see _check_unmatched_keys).
        """
        keys = await self._resolve_keys(df, key_fields)
        hashes = await self._resolve_hash_field(df, hash_field, key_fields)
        fields = await self.fields()
        oid_field = await self.objectid_field()
        out_fields = [oid_field, *(f for f in key_fields if f != oid_field)]
        read_fields = [*out_fields, hash_field] if hash_field else out_fields
        if find_deletes:
            result = await self.query(out_fields=read_fields, return_geometry=False)
            existing = result.to_frame()
        else:
            existing = await self._query_keys(keys, read_fields)

        layer_keys, _ = canonicalize_keys(pd.DataFrame(existing[key_fields]), fields)
        feature_oids = pd.Series(
            existing[oid_field].to_numpy(),
            index=pd.MultiIndex.from_frame(layer_keys),
            name="oid",
        )
        rows = pd.DataFrame(
            {"row": np.arange(len(keys))}, index=pd.MultiIndex.from_frame(keys)
        )
        pairs = rows.join(feature_oids, how="inner").sort_values("row")
        matched = np.zeros(len(keys), dtype=bool)
        matched[pairs["row"].to_numpy()] = True

        df_keys = pd.DataFrame(df[key_fields])
        self._check_multiple_matches(df_keys, pairs, oid_field)
        self._check_unmatched_keys(df_keys.loc[~matched], fields)

        adds = df.loc[~matched]
        updates = df.loc[matched].copy()
        updates[oid_field] = pairs["oid"].to_numpy()
        if hashes is not None:
            stored = existing.set_index(oid_field)[hash_field].reindex(pairs["oid"])
            incoming = hashes.to_numpy()[matched]
            changed = pd.isna(incoming) | stored.isna().to_numpy()
            changed |= incoming != stored.to_numpy()
            updates = updates.loc[changed]
        if not find_deletes:
            return adds, updates, pd.DataFrame(columns=out_fields)
        deletes = existing.loc[~existing[oid_field].isin(pairs["oid"]), out_fields]
        return adds, updates, deletes

    async def _get_layer_metadata(self) -> dict:
        """Fetch and cache layer-level metadata JSON.

        Subsequent calls return the cached result without I/O.
        """
        if self._layer_metadata is None:
            response = await self._client.get(endpoint=self._layer_path)
            self._layer_metadata = response.json()
        return self._layer_metadata  # type: ignore[return-value]

    @staticmethod
    def _normalize_attachment_inputs(
        object_ids: int | Iterable[int],
        files: Path | BinaryIO | bytes | Iterable[Path | BinaryIO | bytes],
        filenames: str | None | Iterable[str | None] = None,
        content_types: str | None | Iterable[str | None] = None,
        attachment_ids: int | Iterable[int] | None = None,
    ) -> tuple[
        Iterable[int],
        Iterable[Path | BinaryIO | bytes],
        Iterable[str | None] | None,
        Iterable[str | None] | None,
        Iterable[int] | None,
    ]:
        """Normalize attachment inputs across single, fan-out, and multi modes.

        Single mode (scalar object_id + single file): wraps all scalars in lists.
        Fan-out mode (scalar object_id + iterable files): broadcasts object_id.
        Multi mode (iterable object_ids): passes all arguments through unchanged.

        Args:
            object_ids: Scalar or iterable of feature OBJECTIDs.
            files: Single file or iterable of files.
            filenames: Scalar filename (single mode) or iterable (fan-out/multi).
            content_types: Scalar MIME type (single mode) or iterable (fan-out/multi).
            attachment_ids: Scalar or iterable of attachment IDs (update only).

        Returns:
            Tuple of (object_ids, files, filenames, content_types, attachment_ids)
            suitable for passing directly to an attachment operation's execute().
        """
        single_file = isinstance(files, (Path, bytes)) or hasattr(files, "read")
        single_oid = isinstance(object_ids, int)

        if single_oid and single_file:
            return (
                [object_ids],
                [files],
                [filenames],
                [content_types],
                [attachment_ids] if attachment_ids is not None else None,
            )  # type: ignore

        if single_oid:
            return (
                [object_ids] * len(files),  # type: ignore
                files,
                filenames,
                content_types,
                attachment_ids,
            )  # type: ignore

        return object_ids, files, filenames, content_types, attachment_ids  # type: ignore

    @staticmethod
    def _normalize_delete_inputs(
        object_ids: int | Iterable[int],
        attachment_ids: int | Iterable[int],
    ) -> tuple[Iterable[int], Iterable[int]]:
        """Normalize delete inputs across single, fan-out, and multi modes.

        Single mode (both scalars): wraps in lists.
        Fan-out mode (scalar object_id + iterable attachment_ids): broadcasts object_id.
        Multi mode (iterable object_ids): passes both arguments through unchanged.

        Args:
            object_ids: Scalar or iterable of feature OBJECTIDs.
            attachment_ids: Scalar or iterable of attachment IDs.

        Returns:
            Tuple of (object_ids, attachment_ids) suitable for
            DeleteAttachmentsOperation.execute().
        """
        single_oid = isinstance(object_ids, int)
        single_att = isinstance(attachment_ids, int)

        if single_oid and single_att:
            return [object_ids], [attachment_ids]

        if single_oid:
            return [object_ids] * len(attachment_ids), attachment_ids  # type: ignore

        return object_ids, attachment_ids  # type: ignore

    async def _query_keys(
        self, keys: pd.DataFrame, out_fields: list[str]
    ) -> pd.DataFrame:
        """Read the features whose key could match a row of keys, in batches.

        Each batch holds ``1000 // width`` rows, where width counts 1 per key
        field and 2 per Date key field (a Date key is looked up as a range),
        keeping every where clause within the 1,000 values some databases
        accept in one list. Batches run together; a feature returned by two
        batches is kept once.

        Args:
            keys: Converted keys, as returned by _resolve_keys.
            out_fields: The OBJECTID field, then the key fields and any
                hash field.

        Returns:
            The features' out_fields, as the server returns them, one row per
            feature. No rows, and no request, when keys is empty.
        """
        if keys.empty:
            return pd.DataFrame(columns=out_fields)
        fields = await self.fields()
        types = fields.field_type_map
        width = sum(2 if types[f] == "esriFieldTypeDate" else 1 for f in keys.columns)
        size = 1000 // width
        batches = [keys.iloc[i : i + size] for i in range(0, len(keys), size)]

        async def fetch(batch: pd.DataFrame) -> pd.DataFrame:
            """Read the features one batch's where clause returns."""
            result = await self.query(
                key_where_clause(batch, fields),
                out_fields=out_fields,
                return_geometry=False,
            )
            return result.to_frame()

        frames = await fetch_all_or_raise(
            fetch,
            batches,
            describe=lambda i, _: f"key batch {i + 1} of {len(batches)}",
        )
        existing = pd.concat(frames, ignore_index=True).loc[:, out_fields]
        return existing.drop_duplicates(subset=out_fields[0], ignore_index=True)

    async def _resolve_hash_field(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        hash_field: str | None,
        key_fields: list[str],
    ) -> pd.Series | None:
        """Convert df's hashes for comparing, refusing a hash_field that can't be stored.

        Args:
            df: Input DataFrame or GeoDataFrame.
            hash_field: Column holding each row's caller-computed hash, or None.
            key_fields: Column names that jointly identify a feature.

        Returns:
            None when hash_field is None; otherwise the hashes as the write
            sends them (strings, None for nulls) on df's index.

        Raises:
            InvalidParameterError: If hash_field isn't a column of df, is one
                of key_fields, isn't an editable String field of the layer,
                or holds a value longer than the field.
        """
        if hash_field is None:
            return None
        if hash_field not in df.columns:
            raise InvalidParameterError(f"hash_field {hash_field!r} is not in df.")
        if hash_field in key_fields:
            raise InvalidParameterError(
                f"hash_field {hash_field!r} can't also be one of key_fields."
            )
        fields = await self.fields()
        editable = fields.filter(editable=True, types="esriFieldTypeString")
        if hash_field not in editable.names:
            raise InvalidParameterError(
                f"hash_field {hash_field!r} must be an editable String field of "
                "the layer, so the hash is stored with each row."
            )
        field = next(f for f in editable.fields if f["name"] == hash_field)
        hashes, problems = canonicalize_hashes(df.loc[:, hash_field], field)
        if problems:
            raise InvalidParameterError(
                "hash_field can't be stored as given, so these rows would update "
                "on every run:\n  " + "\n  ".join(problems)
            )
        return hashes

    async def _resolve_keys(
        self,
        df: pd.DataFrame | gpd.GeoDataFrame,
        key_fields: list[str],
    ) -> pd.DataFrame:
        """Convert df's keys for matching, refusing keys that can't find their feature.

        Args:
            df: Input DataFrame or GeoDataFrame.
            key_fields: Column names that jointly identify a feature.

        Returns:
            The converted keys (see ``canonicalize_keys``) on df's index.

        Raises:
            InvalidParameterError: If key_fields is empty, names a column
                missing from df or the layer, or names a field that isn't
                SmallInteger, Integer, BigInteger, OID, String, GUID,
                GlobalID, DateOnly or Date.
            InvalidParameterError: If any key can't match, listing every
                problem: a null key, one that can't be converted, an Integer
                with a fractional part, a String longer than its field, a
                Date string that isn't ISO 8601, or one shared by two rows
                once converted.
        """
        if not key_fields:
            raise InvalidParameterError("key_fields must not be empty.")
        fields = await self.fields()
        for source, names in (("df", df.columns), ("the layer", fields.names)):
            missing = [f for f in key_fields if f not in names]
            if missing:
                raise InvalidParameterError(
                    f"key_fields contains fields not in {source}: {missing}."
                )
        supported = (
            "SmallInteger",
            "Integer",
            "BigInteger",
            "OID",
            "String",
            "GUID",
            "GlobalID",
            "DateOnly",
            "Date",
        )
        types = {
            f: fields.field_type_map[f].removeprefix("esriFieldType")
            for f in key_fields
        }
        unsupported = {f: t for f, t in types.items() if t not in supported}
        if unsupported:
            raise InvalidParameterError(
                f"key_fields must be {', '.join(supported[:-1])} or "
                f"{supported[-1]} fields; got {unsupported}."
            )

        converted, problems = canonicalize_keys(pd.DataFrame(df[key_fields]), fields)
        if problems:
            raise InvalidParameterError(
                "key_fields can't match every row to one feature:\n  "
                + "\n  ".join(problems)
            )
        return converted

    @staticmethod
    async def _resolve_layer_name(
        service: Service, layer_name: str, item_title: str
    ) -> int:
        """Return the id of a service's layer or table with the provided name.

        Args:
            service: The service to search.
            layer_name: The name to match exactly.
            item_title: Title of the item that points at the service. It
                stands for the layer only when the service has exactly one;
                otherwise it names the whole service.

        Returns:
            The layer's id.

        Raises:
            InvalidParameterError: If no layer matches, or several do.
        """
        layers = await service.layers()
        names = [await layer.name() for layer in layers]
        matches = [
            layer
            for layer, name in zip(layers, names, strict=True)
            if name == layer_name
        ]
        is_title = layer_name == item_title
        if not matches and is_title and len(layers) == 1:
            return layers[0].layer_id
        if not matches:
            hint = " (that is the item's title, not a layer's name)" if is_title else ""
            raise InvalidParameterError(
                f"{service._service_path} has no layer named {layer_name!r}{hint}; "
                f"its layers are {names}."
            )
        if len(matches) > 1:
            raise InvalidParameterError(
                f"{service._service_path} has several layers named {layer_name!r}, "
                f"with ids {[layer.layer_id for layer in matches]}; pass layer_id."
            )
        return matches[0].layer_id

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

    @staticmethod
    def _resolve_requested_layer(
        layer_id: int | None, layer_name: str | None, sublayer: int | None
    ) -> tuple[str, int | str] | None:
        """Return the layer argument that was provided, with its value.

        Args:
            layer_id: The ``layer_id`` argument.
            layer_name: The ``layer_name`` argument.
            sublayer: The item page URL's ``sublayer``.

        Returns:
            Which of the three was given, and its value; None if none was.

        Raises:
            InvalidParameterError: If more than one was given.
        """
        sources = {
            "layer_id": layer_id,
            "layer_name": layer_name,
            "sublayer": sublayer,
        }
        given = [
            (source, value) for source, value in sources.items() if value is not None
        ]
        if len(given) > 1:
            raise InvalidParameterError(
                "Pass only one of layer_id, layer_name, or an item page URL with "
                f"sublayer; got {' and '.join(source for source, _ in given)}."
            )
        return given[0] if given else None

    async def _resolve_rollback_and_server_async(
        self, rollback_on_failure: bool, use_server_async: bool | None
    ) -> tuple[bool, bool | None]:
        """Fit apply_edits' rollback and async settings to what the layer supports.

        Args:
            rollback_on_failure: The caller's rollback_on_failure.
            use_server_async: The caller's use_server_async; None falls back
                to the client's.

        Returns:
            rollback_on_failure, True when the layer can't disable rollback;
            and use_server_async, False when the layer can't run applyEdits
            async, else None if neither the caller nor the client chose.

        Warns:
            UserWarning: If rollback_on_failure=False but the layer does not
                support disabling rollback, or if use_server_async resolves to
                True but the layer does not support async applyEdits.
        """
        capabilities = await self.edit_capabilities()
        if not rollback_on_failure and not capabilities.rollback_on_failure:
            warnings.warn(
                f"Layer {self._layer_path} does not support rollbackOnFailure=False; "
                "the server will roll back each batch if any edit in it fails.",
                stacklevel=3,
            )
            rollback_on_failure = True
        if use_server_async is None:
            use_server_async = self._client._use_server_async
        if use_server_async and not capabilities.async_apply_edits:
            warnings.warn(
                f"Layer {self._layer_path} does not support async applyEdits; "
                "sending batches synchronously.",
                stacklevel=3,
            )
            use_server_async = False
        return rollback_on_failure, use_server_async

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

    @classmethod
    def _resolve_target_layer(
        cls,
        info: ItemInfo,
        service_url: str,
        item_layer_id: int | None,
        requested: tuple[str, int | str] | None,
    ) -> int | str:
        """Return the layer id or name to use, from the item's URL or the caller.

        Args:
            info: The item.
            service_url: The service the item's URL points at.
            item_layer_id: The layer id the item's URL ends in, if any.
            requested: What the caller asked for, from
                ``_resolve_requested_layer``.

        Returns:
            The layer's id, or its name if the caller gave ``layer_name``.

        Raises:
            InvalidParameterError: If both the item and the caller name a
                layer, or neither does.
        """
        if item_layer_id is not None and requested is not None:
            raise InvalidParameterError(
                f"Item {info.id} already points at layer {item_layer_id} of "
                f"{service_url}, so drop {requested[0]}; use {cls.__name__}"
                ".from_url() for another layer of the service."
            )
        if item_layer_id is not None:
            return item_layer_id
        if requested is None:
            raise InvalidParameterError(
                f"Item {info.id} points at the service {service_url}; pass "
                "layer_id, layer_name, or an item page URL with sublayer."
            )
        return requested[1]
