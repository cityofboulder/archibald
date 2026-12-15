"""_LegacyLayer: the 1.x layer surface, for FeatureLayer and MapLayer; 2.0 removes it.

``Layer`` ships as 2.0 wants it. What 1.x callers still rely on (raw query
kwargs, positional query arguments, ESRI unit names and the ``supports_*``
accessors) lives here, so 2.0 deletes this module rather than reworking
``Layer``.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, ClassVar, Self

from shapely.geometry.base import BaseGeometry
from typing_extensions import deprecated

from archibald._deprecations import (
    QUERY_KWARG_REPLACEMENTS,
    deprecate_positional,
    deprecated_class_entry,
    resolve_legacy_units,
    warn_deprecated,
    warn_if_user_subclass,
    warn_replaced_kwargs,
)
from archibald.client import Client
from archibald.exceptions import InvalidParameterError, LayerCapabilityError
from archibald.models._literals import DistanceUnit, SpatialRel
from archibald.models.attachments_query_result import AttachmentsQueryResult
from archibald.models.item_info import ItemInfo
from archibald.models.query_result import QueryResult
from archibald.serializers._query import ESRI_SPATIAL_RELS
from archibald.services.layer import Layer

if TYPE_CHECKING:
    from archibald.operations.query import QueryFilter


class _LegacyLayer(Layer):
    """A ``Layer`` that also accepts the 1.x forms. Base of the 1.x classes.

    ``FeatureLayer`` and ``MapLayer`` build on it; ``BaseLayer`` is its 1.x
    name. Building one through a 1.x class, or naming ``BaseLayer``, warns.
    """

    _deprecation_message: ClassVar[str] = (
        "BaseLayer is deprecated and will be removed in 2.0; use Layer."
    )

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Warn when a caller subclasses a 1.x layer class."""
        super().__init_subclass__(**kwargs)
        warn_if_user_subclass(cls)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    @classmethod
    @deprecated_class_entry
    async def from_item(
        cls,
        client: Client,
        item: str | ItemInfo,
        *,
        layer_id: int | None = None,
        layer_name: str | None = None,
    ) -> Self:
        """Construct the layer a portal item points at, with a DeprecationWarning.

        See ``Layer.from_item()``.
        """
        return await super().from_item(
            client, item, layer_id=layer_id, layer_name=layer_name
        )

    @classmethod
    @deprecated_class_entry
    def from_url(cls, client: Client, url: str) -> Self:
        """Construct the layer from its REST URL, with a DeprecationWarning.

        See ``Layer.from_url()``.
        """
        return super().from_url(client, url)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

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
        **kwargs: Any,
    ) -> QueryResult:
        """Execute a query on this layer, accepting the 1.x forms.

        Takes everything ``Layer.query()`` takes and raises what it raises.
        2.0 removes the 1.x forms with this class.

        Args:
            where: WHERE clause (default "1=1" returns all features).
            out_fields: As in ``Layer.query()``; positional is deprecated.
            return_geometry: As in ``Layer.query()``; positional is deprecated.
            out_sr: As in ``Layer.query()``; positional is deprecated.
            order_by: As in ``Layer.query()``.
            result_offset: As in ``Layer.query()``.
            result_record_count: As in ``Layer.query()``.
            apply_coded_values: As in ``Layer.query()``; positional is
                deprecated.
            geometry: As in ``Layer.query()``.
            in_sr: As in ``Layer.query()``.
            spatial_rel: As in ``Layer.query()``.
            relation_param: As in ``Layer.query()``.
            distance: As in ``Layer.query()``.
            units: As in ``Layer.query()``; ESRI names (e.g.
                ``"esriSRUnit_Meter"``) are deprecated but still accepted.
            **kwargs: Raw query parameters (e.g., resultType), passed through.
                Those with a named param (outFields, returnGeometry, outSR,
                inSR, spatialRel, relationParam, geometryType, orderByFields,
                resultOffset, resultRecordCount) warn.

        Returns:
            QueryResult with aggregated features, field definitions, and geometry type.

        Raises:
            InvalidParameterError: If a kwarg selects a different response
                mode (e.g. returnCountOnly); the message names the method to use.
            InvalidParameterError: If a resultPaginationToken kwarg is given.
            InvalidParameterError: If a named param duplicates its ESRI kwarg.
            InvalidParameterError: If a geometryType kwarg disagrees with the
                geometry.
            InvalidParameterError: If a relationParam kwarg is given without a
                spatialRel kwarg of esriSpatialRelRelation.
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

        self._validate_raw_kwargs(
            query_filter,
            kwargs,
            order_by=order_by,
            result_offset=result_offset,
            result_record_count=result_record_count,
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
        **kwargs: Any,
    ) -> AttachmentsQueryResult:
        """Query attachments on this layer, accepting raw parameters.

        Takes everything ``Layer.query_attachments()`` takes and raises what
        it raises. 2.0 removes the raw parameters with this class.

        Args:
            object_ids: As in ``Layer.query_attachments()``.
            global_ids: As in ``Layer.query_attachments()``.
            definition_expression: As in ``Layer.query_attachments()``.
            attachments_definition_expression: As in
                ``Layer.query_attachments()``.
            attachment_types: As in ``Layer.query_attachments()``.
            size: As in ``Layer.query_attachments()``.
            keywords: As in ``Layer.query_attachments()``.
            return_url: As in ``Layer.query_attachments()``.
            return_metadata: As in ``Layer.query_attachments()``.
            order_by_fields: As in ``Layer.query_attachments()``.
            result_offset: As in ``Layer.query_attachments()``.
            result_record_count: As in ``Layer.query_attachments()``.
            return_count_only: As in ``Layer.query_attachments()``.
            **kwargs: Raw queryAttachments parameters, passed through unchanged.

        Returns:
            AttachmentsQueryResult with attachment groups and field metadata.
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

    @deprecated(
        "supports_apply_edits() is deprecated and will be removed in 2.0; use "
        "edit_capabilities().apply_edits."
    )
    async def supports_apply_edits(self) -> bool:
        """Whether this layer supports applyEdits operations.

        Deprecated: use ``edit_capabilities().apply_edits``.

        Returns:
            True if the layer's capabilities include editing.
        """
        return (await self.edit_capabilities()).apply_edits

    @deprecated(
        "supports_async_apply_edits() is deprecated and will be removed in 2.0; "
        "use edit_capabilities().async_apply_edits."
    )
    async def supports_async_apply_edits(self) -> bool:
        """Whether this layer supports server-side async applyEdits processing.

        Deprecated: use ``edit_capabilities().async_apply_edits``.

        Returns:
            True if the layer advertises supportsAsyncApplyEdits in its
            advancedEditingCapabilities.
        """
        return (await self.edit_capabilities()).async_apply_edits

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

    @deprecated(
        "supports_rollback_on_failure() is deprecated and will be removed in 2.0; "
        "use edit_capabilities().rollback_on_failure."
    )
    async def supports_rollback_on_failure(self) -> bool:
        """Whether this layer supports the rollbackOnFailure parameter.

        Deprecated: use ``edit_capabilities().rollback_on_failure``.

        Returns:
            True if the layer resource advertises
            supportsRollbackOnFailureParameter at its root.
        """
        return (await self.edit_capabilities()).rollback_on_failure

    @deprecated(
        "supports_update() is deprecated and will be removed in 2.0; use "
        "edit_capabilities().update."
    )
    async def supports_update(self) -> bool:
        """Whether this layer supports updating existing features and attachments.

        Deprecated: use ``edit_capabilities().update``.

        Returns:
            True if the layer's capabilities include the Update operation.
        """
        return (await self.edit_capabilities()).update

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_raw_kwargs(
        query_filter: QueryFilter,
        kwargs: dict,
        *,
        order_by: list[str] | str | None = None,
        result_offset: int | None = None,
        result_record_count: int | None = None,
    ) -> None:
        """Check the caller's raw query kwargs against the named params.

        Args:
            query_filter: Validated filter.
            kwargs: The caller's raw query kwargs.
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
            if esri_key in kwargs:
                raise InvalidParameterError(
                    f"{esri_key} selects a different response mode; "
                    f"use layer.{method}() instead of query()."
                )

        if "resultPaginationToken" in kwargs:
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
            if value is not None and esri_key in kwargs:
                raise InvalidParameterError(
                    f"Pass either {name} or the {esri_key} kwarg, not both."
                )

        if (
            "relationParam" in kwargs
            and kwargs.get("spatialRel") != ESRI_SPATIAL_RELS["relation"]
        ):
            raise InvalidParameterError(
                "relationParam has no effect unless spatial_rel='relation'; "
                "pass it as relation_param."
            )

        geometry_type = query_filter.geometry_type
        if geometry_type is not None and (
            kwargs.get("geometryType", geometry_type) != geometry_type
        ):
            raise InvalidParameterError(
                f"geometryType kwarg {kwargs['geometryType']!r} disagrees with "
                f"the geometry, which is {geometry_type!r}."
            )


if TYPE_CHECKING:
    BaseLayer = _LegacyLayer


def __getattr__(name: str) -> Any:
    """Return the deprecated ``BaseLayer`` name, with a DeprecationWarning."""
    if name == "BaseLayer":
        warn_deprecated(_LegacyLayer._deprecation_message)
        return _LegacyLayer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
