"""MapLayer: a Layer of a MapServer, kept for 1.x."""

from __future__ import annotations

from typing import ClassVar

from archibald._deprecations import (
    deprecate_legacy_layer_args,
    deprecated_class_entry,
)
from archibald.services.layers.base import _LegacyLayer
from archibald.services.map_service import MapService
from archibald.services.service import Service


class MapLayer(_LegacyLayer):
    """A ``Layer`` whose service must be a MapServer. 2.0 removes it.

    ``from_url`` and ``from_item`` check for MapServer and return a
    ``MapLayer``. The 1.x ``MapLayer(client, service_path, layer_id)`` still
    works. Every way of building one warns.
    """

    _deprecation_message: ClassVar[str] = (
        "MapLayer is deprecated and will be removed in 2.0; use Layer, such as "
        "Layer.from_url(client, url)."
    )

    expected_type = "MapServer"
    _service_class = MapService

    @deprecated_class_entry
    @deprecate_legacy_layer_args
    def __init__(self, service: Service, layer_id: int) -> None:
        """Construct a MapLayer.

        Args:
            service: A MapServer service.
            layer_id: Layer id within the service (e.g., 0, 1, 2).
        """
        super().__init__(service, layer_id)
