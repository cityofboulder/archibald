from __future__ import annotations

from archibald.models.capabilities import GeocodeCapabilities
from archibald.services.base import BaseService


class GeocodeService(BaseService):
    """ESRI GeocodeServer (address locator) service resource."""

    _service_types = ("GeocodeServer",)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    async def max_batch_size(self) -> int | None:
        """Most addresses the locator accepts in one geocodeAddresses request.

        Returns:
            ``locatorProperties.MaxBatchSize`` as an int, or None when the
            locator does not report one.
        """
        properties = (await self._get_service_metadata()).get("locatorProperties", {})
        value = properties.get("MaxBatchSize")
        return None if value is None else int(value)

    # ------------------------------------------------------------------
    # Capability checks
    # ------------------------------------------------------------------

    async def geocode_capabilities(self) -> GeocodeCapabilities:
        """What this locator advertises support for, parsed from its metadata.

        Returns:
            The locator's capabilities, built from cached metadata.
        """
        return GeocodeCapabilities.from_metadata(await self._get_service_metadata())
