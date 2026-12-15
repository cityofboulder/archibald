from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, cast

from archibald._deprecations import deprecated_class_entry, warn_if_user_subclass
from archibald.client import Client
from archibald.services.service import Service

if TYPE_CHECKING:
    from archibald.services.layers.map_layer import MapLayer


class MapService(Service):
    """ESRI MapServer service resource: a ``Service`` that accepts only MapServer."""

    expected_type = "MapServer"
    _service_types = (expected_type,)
    _deprecation_message: ClassVar[str] = (
        "MapService is deprecated and will be removed in 2.0; use Service."
    )

    @deprecated_class_entry
    def __init__(self, client: Client, service_path: str) -> None:
        """Construct a MapService, with a DeprecationWarning; see ``Service``.

        Args:
            client: The client to send requests with.
            service_path: The service's URL, ending in MapServer.
        """
        super().__init__(client, service_path)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Warn when a caller subclasses MapService."""
        super().__init_subclass__(**kwargs)
        warn_if_user_subclass(cls)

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
