"""CandidatesOperation: find every possible match for one address."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

from archibald.exceptions import ScreenedAddressError
from archibald.models.candidates_result import CandidatesResult
from archibald.operations.geocode.base import BaseGeocodeOperation

if TYPE_CHECKING:
    from archibald.operations.geocode._params import CandidatesParams
    from archibald.services.geocode_service import GeocodeService


class CandidatesOperation(BaseGeocodeOperation):
    """Execute findAddressCandidates on a GeocodeService.

    Instantiated once at GeocodeService.__init__ time.
    """

    def __init__(self, service: GeocodeService) -> None:
        """Bind the operation to its service.

        Args:
            service: The locator whose findAddressCandidates endpoint this
                operation calls.
        """
        super().__init__(service)
        self._endpoint = f"{service._service_path}/findAddressCandidates"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, params: CandidatesParams) -> CandidatesResult:
        """Check the address and options, request candidates and parse them.

        Args:
            params: What to ask for, validated without metadata.

        Returns:
            The candidates scoring at least ``params.min_score``, in the
            locator's order.

        Raises:
            InvalidParameterError: If the address names a field the locator
                doesn't have, or is a str and the locator has no one-line
                field.
            InvalidParameterError: If a provided category or out_field isn't
                one of the locator's.
            ScreenedAddressError: If a screening rule applies to the address.
        """
        address = await self._resolve_address(params.address)
        if params.magic_key is None:
            screened = await self._screen_address(
                params.address if isinstance(params.address, str) else address,
                params.screen or (),
            )
            if screened is not None:
                raise ScreenedAddressError(*screened)
        if params.category is not None:
            await self._validate_category(params.category)
        if params.out_fields is not None:
            (await self._service.candidate_fields())._resolve_names(params.out_fields)

        data = address | self._build_match_options(params)
        if params.magic_key is not None:
            data["magicKey"] = params.magic_key
        if params.max_locations is not None:
            data["maxLocations"] = params.max_locations
        if params.location is not None:
            data["location"] = json.dumps(params.location)
        response = await self._service._client.post(endpoint=self._endpoint, data=data)
        result = CandidatesResult._from_esri(response.json())
        if params.min_score is None:
            return result
        return replace(
            result,
            candidates=tuple(
                candidate
                for candidate in result.candidates
                if candidate.score >= params.min_score
            ),
        )
