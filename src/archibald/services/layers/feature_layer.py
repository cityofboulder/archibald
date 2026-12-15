"""FeatureLayer: a Layer of a FeatureServer, kept for 1.x."""

from __future__ import annotations

from archibald._deprecations import deprecate_legacy_layer_args
from archibald.services.feature_service import FeatureService
from archibald.services.layers.base import _LegacyLayer
from archibald.services.service import Service


class FeatureLayer(_LegacyLayer):
    """A ``Layer`` whose service must be a FeatureServer. 2.0 removes it.

    ``from_url`` and ``from_item`` check for FeatureServer and return a
    ``FeatureLayer``. The 1.x ``FeatureLayer(client, service_path, layer_id)``
    still works, with a ``DeprecationWarning``.
    """

    expected_type = "FeatureServer"
    _service_class = FeatureService

    @deprecate_legacy_layer_args
    def __init__(self, service: Service, layer_id: int) -> None:
        """Construct a FeatureLayer.

        Args:
            service: A FeatureServer service.
            layer_id: Layer id within the service (e.g., 0, 1, 2).
        """
        super().__init__(service, layer_id)
