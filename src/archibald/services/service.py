"""Service: a FeatureServer or MapServer service resource."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from archibald.client import ArchieClient
from archibald.exceptions import ServiceError
from archibald.services.base import BaseService

if TYPE_CHECKING:
    from archibald.services.layer import Layer


class Service(BaseService):
    """ESRI FeatureServer or MapServer service resource.

    ``kind`` says which. What the service and its layers support comes from
    their metadata, not from the kind.
    """

    _service_types = ("FeatureServer", "MapServer")

    def __init__(self, client: ArchieClient, service_path: str) -> None:
        """Construct the service. Sends no request.

        Args:
            client: The ArchieClient instance.
            service_path: Path relative to the client's base_url, or an
                absolute URL, ending in FeatureServer or MapServer.

        Raises:
            InvalidServiceURL: If the path ends in neither service type.
        """
        super().__init__(client, service_path)
        self._layers: tuple[Layer, ...] | None = None
        self._layers_by_id: dict[int, Any] = {}

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def layer(self, layer_id: int) -> Layer:
        """Return a layer of this service. Sends no request.

        The same id returns the same object each time, with its metadata
        already filled if ``layers()`` listed it. Layers of one service share
        its cached metadata.

        Args:
            layer_id: Layer id within the service (e.g., 0, 1, 2). Not
                checked against the service.

        Returns:
            The layer.
        """
        from archibald.services.layer import Layer

        return self._layers_by_id.setdefault(layer_id, Layer(self, layer_id))

    async def layers(self) -> tuple[Layer, ...]:
        """Return the service's layers and tables, in one request.

        Reads ``{service}/layers``; each layer's metadata is filled from its
        entry, so its getters (``name()``, ``layer_type()``, ``fields()``,
        capabilities) send no further request. Group and raster layers are
        included. The result is cached on the service, and ``layer(n)``
        returns these same objects.

        Returns:
            Layers, then tables, each in server order (ids aren't sorted).

        Raises:
            ServiceError: If an entry has no ``id`` (code ``-1``; the entry
                is in ``raw_response``).
        """
        if self._layers is None:
            response = await self._client.get(endpoint=f"{self._service_path}/layers")
            listing = response.json()
            entries = [*listing.get("layers", []), *listing.get("tables", [])]
            self._layers = tuple(self._layer_from_entry(entry) for entry in entries)
        return self._layers

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _layer_from_entry(self, entry: dict) -> Layer:
        """Return the layer of one ``{service}/layers`` entry, its metadata filled.

        Args:
            entry: The layer's JSON from the listing, which equals
                ``GET {layer}``.

        Returns:
            The layer.

        Raises:
            ServiceError: If the entry has no ``id``.
        """
        if "id" not in entry:
            raise ServiceError(
                code=-1,
                message=f"A layer entry of {self._service_path}/layers has no id.",
                raw_response=entry,
            )
        layer = self.layer(entry["id"])
        layer._layer_metadata = entry
        return layer
