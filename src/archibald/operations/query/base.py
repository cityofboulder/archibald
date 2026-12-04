"""BaseQueryOperation: shared plumbing for every /query response mode."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import SpatialRel
from archibald.serializers._date_literals import validate_date_literals
from archibald.serializers._query import filter_params

if TYPE_CHECKING:
    from archibald.operations.query._filter import QueryFilter
    from archibald.services import BaseLayer


class BaseQueryOperation:
    """Base for operations against a layer's /query endpoint.

    Holds a reference to its owning layer to access the client, layer path,
    and metadata. Subclasses add an ``execute`` for one response mode.
    """

    def __init__(self, layer: BaseLayer) -> None:
        """Bind the operation to its layer.

        Args:
            layer: The layer whose /query endpoint this operation calls.
        """
        self._layer = layer
        self._endpoint = f"{layer._layer_path}/query"

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _resolve_filter(self, query_filter: QueryFilter) -> dict:
        """Validate the filter against the layer's metadata and serialize it.

        Args:
            query_filter: Filter validated without metadata.

        Returns:
            The filter's ESRI query parameters.

        Raises:
            InvalidParameterError: If the filter fails ``_validate_filter``.
        """
        await self._validate_filter(query_filter)
        return filter_params(query_filter)

    async def _post(self, params: dict) -> dict:
        """POST params to the layer's /query endpoint.

        Args:
            params: ESRI query parameters.

        Returns:
            The response JSON.
        """
        response = await self._layer._client.post(endpoint=self._endpoint, data=params)
        return response.json()

    async def _resolve_field_names(self, fields: list[str] | str) -> list[str]:
        """Parse field names and check each against the layer's fields.

        Each name is stripped of surrounding whitespace. ``"*"`` is not
        expanded, so it fails as an unknown field.

        Args:
            fields: A list of field names, or a comma-separated string.

        Returns:
            The field names, in the order given.

        Raises:
            InvalidParameterError: If any field name is not found (case-sensitive).
            InvalidParameterError: If any field name is given more than once.
        """
        joined = fields if isinstance(fields, str) else ",".join(fields)
        names = [name.strip() for name in joined.split(",")]

        valid_names = set((await self._layer.fields()).names)
        unknown = set(names) - valid_names
        if unknown:
            raise InvalidParameterError(
                f"Unknown field names: {', '.join(sorted(unknown))}. "
                f"Valid fields: {', '.join(sorted(valid_names))}"
            )
        duplicates = sorted(name for name, n in Counter(names).items() if n > 1)
        if duplicates:
            raise InvalidParameterError(
                f"Duplicate field names: {', '.join(duplicates)}. Name each field once."
            )
        return names

    async def _resolve_out_fields(self, out_fields: list[str] | str | None) -> str:
        """Normalize out_fields to a comma-separated string of the layer's fields.

        Args:
            out_fields: None or "*" (all fields), a list of field names, or a
                comma-separated string.

        Returns:
            Comma-separated field string.

        Raises:
            InvalidParameterError: If any field name is not found (case-sensitive).
            InvalidParameterError: If any field name is given more than once.
        """
        if out_fields is None or out_fields == "*":
            return ",".join((await self._layer.fields()).names)
        return ",".join(await self._resolve_field_names(out_fields))

    async def _validate_filter(self, query_filter: QueryFilter) -> None:
        """Validate the filter against the layer's metadata.

        Args:
            query_filter: Filter validated without metadata.

        Raises:
            InvalidParameterError: If where compares a date/time-typed field
                to an improperly formatted or unwrapped literal.
            InvalidParameterError: If the filter has a geometry but the layer
                has none (tables silently ignore a geometry filter).
            InvalidParameterError: If spatial_rel can never match between the
                query geometry's shape class (a polygon when buffered) and the
                layer's.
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
