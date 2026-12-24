"""BaseGeocodeOperation: shared plumbing for a locator's geocoding endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from archibald.services.geocode_service import GeocodeService


class BaseGeocodeOperation:
    """Base for operations against a GeocodeService's endpoints.

    Holds a reference to its owning service to access the client, service path
    and metadata. Subclasses set ``_endpoint`` and add an ``execute``.
    """

    def __init__(self, service: GeocodeService) -> None:
        """Bind the operation to its service.

        Args:
            service: The locator whose endpoint this operation calls.
        """
        self._service = service

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _validate_category(self, category: Sequence[str]) -> None:
        """Check category names against the locator's, ignoring case as it does.

        Args:
            category: Names to check.

        Raises:
            InvalidParameterError: If a provided category isn't one of the
                locator's categories.
        """
        listed = {name.lower() for name in await self._service.categories()}
        unknown = [name for name in category if name.lower() not in listed]
        if unknown:
            raise InvalidParameterError(
                f"Invalid category for {self._service._service_path}: "
                f"{', '.join(map(repr, unknown))}. Call the service's categories() "
                "method to see the valid names."
            )
