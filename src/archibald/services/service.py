"""Service: a FeatureServer or MapServer service resource."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.services.base import BaseService

if TYPE_CHECKING:
    from archibald.services.layer import Layer


class Service(BaseService):
    """ESRI FeatureServer or MapServer service resource.

    ``kind`` says which. What the service and its layers support comes from
    their metadata, not from the kind.
    """

    _service_types = ("FeatureServer", "MapServer")

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def layer(self, layer_id: int) -> Layer:
        """Return a layer of this service. Sends no request.

        Layers built from one service share its cached metadata.

        Args:
            layer_id: Layer id within the service (e.g., 0, 1, 2). Not
                checked against the service.

        Returns:
            The layer.
        """
        from archibald.services.layer import Layer

        return Layer(self, layer_id)
