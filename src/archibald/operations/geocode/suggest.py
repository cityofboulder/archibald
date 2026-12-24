"""SuggestOperation: get a locator's suggestions for partly typed text."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models.suggest_result import SuggestResult
from archibald.models.suggestion import Suggestion
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from archibald.operations.geocode._params import SuggestParams
    from archibald.services.geocode_service import GeocodeService


class SuggestOperation:
    """Execute suggest on a GeocodeService.

    Holds a reference to its owning service to access the client and service
    path. Instantiated once at GeocodeService.__init__ time.
    """

    def __init__(self, service: GeocodeService) -> None:
        self._service = service
        self._endpoint = f"{service._service_path}/suggest"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, params: SuggestParams) -> SuggestResult:
        """Request suggestions and parse the response.

        Args:
            params: What to ask for, validated without metadata.

        Returns:
            The suggestions, in the locator's order.

        Raises:
            InvalidParameterError: If a provided category isn't one of the
                locator's categories.
        """
        if params.category is not None:
            await self._validate_category(params.category)
        response = await self._service._client.post(
            endpoint=self._endpoint, data=self._build_data(params)
        )
        return SuggestResult(
            suggestions=tuple(
                Suggestion._from_esri(entry) for entry in response.json()["suggestions"]
            )
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _build_data(params: SuggestParams) -> dict:
        """Return the form data for *params*, leaving out what isn't given."""
        data = {
            "text": params.text,
            "maxSuggestions": params.max_suggestions,
            "location": params.location and json.dumps(params.location),
            "searchExtent": params.search_extent and json.dumps(params.search_extent),
            "category": params.category and ",".join(params.category),
            "countryCode": params.country_code,
            "preferredLabelValues": params.preferred_label_value
            and ESRI_PREFERRED_LABELS[params.preferred_label_value],
        }
        return {key: value for key, value in data.items() if value is not None}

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
