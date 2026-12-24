"""Capability models parsed from layer and service metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


def _capability_set(metadata: dict) -> set[str]:
    """Parse the comma-separated ``capabilities`` string into lowercase names.

    Args:
        metadata: The layer's or service's metadata JSON.

    Returns:
        The capability names, stripped and lowercased; empty when the key is
        missing.
    """
    return {c.strip().lower() for c in metadata.get("capabilities", "").split(",")}


@dataclass(frozen=True)
class AttachmentCapabilities:
    """What a layer supports for attachments.

    Each field reads one key of the layer metadata; a missing key reads as
    ``False``:

    - ``enabled``: ``hasAttachments``
    - ``query``: ``advancedQueryCapabilities.supportsQueryAttachments``
    - ``query_count_only``:
      ``advancedQueryCapabilities.supportsQueryAttachmentsCountOnly``
    - ``query_order_by_fields``:
      ``advancedQueryCapabilities.supportsQueryAttachmentsOrderByFields``
    """

    enabled: bool
    query: bool
    query_count_only: bool
    query_order_by_fields: bool

    @classmethod
    def from_metadata(cls, metadata: dict) -> Self:
        """Build the capabilities from layer metadata.

        Args:
            metadata: The layer's metadata JSON.

        Returns:
            The parsed attachment capabilities.
        """
        adv = metadata.get("advancedQueryCapabilities", {})
        return cls(
            enabled=bool(metadata.get("hasAttachments", False)),
            query=bool(adv.get("supportsQueryAttachments", False)),
            query_count_only=bool(adv.get("supportsQueryAttachmentsCountOnly", False)),
            query_order_by_fields=bool(
                adv.get("supportsQueryAttachmentsOrderByFields", False)
            ),
        )


@dataclass(frozen=True)
class EditCapabilities:
    """What a feature layer supports for editing.

    Each field reads one key of the layer metadata; a missing key reads as
    ``False``:

    - ``apply_edits``: ``Editing`` in ``capabilities``
    - ``async_apply_edits``:
      ``advancedEditingCapabilities.supportsAsyncApplyEdits``
    - ``rollback_on_failure``: ``supportsRollbackOnFailureParameter``
    - ``update``: ``Update`` in ``capabilities``
    """

    apply_edits: bool
    async_apply_edits: bool
    rollback_on_failure: bool
    update: bool

    @classmethod
    def from_metadata(cls, metadata: dict) -> Self:
        """Build the capabilities from layer metadata.

        Args:
            metadata: The layer's metadata JSON.

        Returns:
            The parsed edit capabilities.
        """
        caps = _capability_set(metadata)
        adv = metadata.get("advancedEditingCapabilities", {})
        return cls(
            apply_edits="editing" in caps,
            async_apply_edits=bool(adv.get("supportsAsyncApplyEdits", False)),
            rollback_on_failure=bool(
                metadata.get("supportsRollbackOnFailureParameter", False)
            ),
            update="update" in caps,
        )


@dataclass(frozen=True)
class GeocodeCapabilities:
    """What a locator advertises support for.

    A locator can advertise an operation its server then fails to run, in
    which case the server's error is raised as ``ServiceError``. Each field
    reads the locator's metadata; a missing key reads as ``False``:

    - ``batch_geocode``: ``Geocode`` in ``capabilities``, and
      ``locatorProperties.MaxBatchSize`` above 0
    - ``geocode``: ``Geocode`` in ``capabilities``
    - ``reverse_geocode``: ``ReverseGeocode`` in ``capabilities``
    - ``suggest``: ``Suggest`` in ``capabilities``
    """

    batch_geocode: bool
    geocode: bool
    reverse_geocode: bool
    suggest: bool

    @classmethod
    def from_metadata(cls, metadata: dict) -> Self:
        """Build the capabilities from locator metadata.

        Args:
            metadata: The locator's metadata JSON.

        Returns:
            The parsed geocode capabilities.
        """
        caps = _capability_set(metadata)
        max_batch_size = metadata.get("locatorProperties", {}).get("MaxBatchSize", 0)
        return cls(
            batch_geocode="geocode" in caps and int(max_batch_size) > 0,
            geocode="geocode" in caps,
            reverse_geocode="reversegeocode" in caps,
            suggest="suggest" in caps,
        )


@dataclass(frozen=True)
class QueryCapabilities:
    """What a layer supports for ``/query``.

    Each field reads one key of the layer metadata; a missing key reads as
    ``False``, or ``None`` for ``spatial_relationships``:

    - ``distinct``: ``advancedQueryCapabilities.supportsDistinct``
    - ``having_clause``: ``advancedQueryCapabilities.supportsHavingClause``
    - ``pagination_on_aggregated_queries``:
      ``advancedQueryCapabilities.supportsPaginationOnAggregatedQueries``
    - ``percentile_statistics``:
      ``advancedQueryCapabilities.supportsPercentileStatistics``
    - ``query``: ``Query`` in ``capabilities``
    - ``query_with_distance``:
      ``advancedQueryCapabilities.supportsQueryWithDistance``
    - ``returning_query_extent``:
      ``advancedQueryCapabilities.supportsReturningQueryExtent``
    - ``spatial_relationships``: ``supportedSpatialRelationships``; ``None``
      when the layer doesn't advertise them, which means any is allowed
    - ``statistics``: ``advancedQueryCapabilities.supportsStatistics``
    """

    distinct: bool
    having_clause: bool
    pagination_on_aggregated_queries: bool
    percentile_statistics: bool
    query: bool
    query_with_distance: bool
    returning_query_extent: bool
    spatial_relationships: frozenset[str] | None
    statistics: bool

    @classmethod
    def from_metadata(cls, metadata: dict) -> Self:
        """Build the capabilities from layer metadata.

        Args:
            metadata: The layer's metadata JSON.

        Returns:
            The parsed query capabilities.
        """
        adv = metadata.get("advancedQueryCapabilities", {})
        rels = metadata.get("supportedSpatialRelationships")
        return cls(
            distinct=bool(adv.get("supportsDistinct", False)),
            having_clause=bool(adv.get("supportsHavingClause", False)),
            pagination_on_aggregated_queries=bool(
                adv.get("supportsPaginationOnAggregatedQueries", False)
            ),
            percentile_statistics=bool(adv.get("supportsPercentileStatistics", False)),
            query="query" in _capability_set(metadata),
            query_with_distance=bool(adv.get("supportsQueryWithDistance", False)),
            returning_query_extent=bool(adv.get("supportsReturningQueryExtent", False)),
            spatial_relationships=None if rels is None else frozenset(rels),
            statistics=bool(adv.get("supportsStatistics", False)),
        )
