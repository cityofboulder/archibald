from __future__ import annotations

from typing import TYPE_CHECKING, cast

from archibald.services.service import Service

if TYPE_CHECKING:
    from archibald.services.layers.feature_layer import FeatureLayer


class FeatureService(Service):
    """ESRI FeatureServer service resource: a ``Service`` that accepts only FeatureServer."""

    expected_type = "FeatureServer"
    _service_types = (expected_type,)

    def layer(self, layer_id: int) -> FeatureLayer:
        """Return a FeatureLayer of this service; see ``Service.layer()``.

        Args:
            layer_id: Layer id within the service (e.g., 0, 1, 2). Not
                checked against the service.

        Returns:
            The layer.
        """
        from archibald.services.layers.feature_layer import FeatureLayer

        layer = self._layers_by_id.setdefault(layer_id, FeatureLayer(self, layer_id))
        return cast(FeatureLayer, layer)
