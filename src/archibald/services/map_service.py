from __future__ import annotations

from typing import TYPE_CHECKING, cast

from archibald.services.service import Service

if TYPE_CHECKING:
    from archibald.services.layers.map_layer import MapLayer


class MapService(Service):
    """ESRI MapServer service resource: a ``Service`` that accepts only MapServer."""

    expected_type = "MapServer"
    _service_types = (expected_type,)

    def layer(self, layer_id: int) -> MapLayer:
        """Return a MapLayer of this service; see ``Service.layer()``.

        Args:
            layer_id: Layer id within the service (e.g., 0, 1, 2). Not
                checked against the service.

        Returns:
            The layer.
        """
        from archibald.services.layers.map_layer import MapLayer

        layer = self._layers_by_id.setdefault(layer_id, MapLayer(self, layer_id))
        return cast(MapLayer, layer)
