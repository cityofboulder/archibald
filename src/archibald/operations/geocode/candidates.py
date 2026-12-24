"""CandidatesOperation: find every possible match for one address."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError, ScreenedAddressError
from archibald.models.candidates_result import CandidatesResult
from archibald.operations.geocode.base import BaseGeocodeOperation
from archibald.serializers._addresses import screen_address
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS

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
            await self._screen(address, params)
        if params.category is not None:
            await self._validate_category(params.category)
        if params.out_fields is not None:
            (await self._service.candidate_fields())._resolve_names(params.out_fields)

        response = await self._service._client.post(
            endpoint=self._endpoint, data=address | self._build_options(params)
        )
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

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _build_options(params: CandidatesParams) -> dict:
        """Return the form data for every option, leaving out what isn't given."""
        data = {
            "magicKey": params.magic_key,
            "maxLocations": params.max_locations,
            "outFields": ",".join(params.out_fields or ("*",)),
            "outSR": params.out_sr,
            "location": params.location and json.dumps(params.location),
            "searchExtent": params.search_extent and json.dumps(params.search_extent),
            "category": params.category and ",".join(params.category),
            "sourceCountry": params.country_code,
            "locationType": params.location_type,
            "preferredLabelValues": params.preferred_label_values
            and ",".join(
                ESRI_PREFERRED_LABELS[label] for label in params.preferred_label_values
            ),
            "matchOutOfRange": None
            if params.match_out_of_range is None
            else json.dumps(params.match_out_of_range),
            "langCode": params.lang_code,
        }
        return {key: value for key, value in data.items() if value is not None}

    async def _resolve_address(self, address: str | Mapping[str, str]) -> dict:
        """Return the address as form data, under the locator's field names.

        Args:
            address: The address, already normalized.

        Raises:
            InvalidParameterError: If address is a str and the locator has no
                one-line field, or names a field the locator doesn't have.
        """
        fields = await self._service.address_fields()
        if isinstance(address, str):
            single_line = await self._service._single_line_field()
            if single_line is None:
                raise InvalidParameterError(
                    f"{self._service._service_path} doesn't take one-line addresses. "
                    f"Pass a mapping of its address fields: {', '.join(fields.names)}."
                )
            return {single_line: address}

        names = fields._resolve_names(address, ignore_case=True)
        return dict(zip(names, address.values()))

    async def _screen(self, address: dict, params: CandidatesParams) -> None:
        """Hold the address back if one of ``params.screen``'s rules applies.

        Args:
            address: The address as form data.
            params: Supplies the rules, and whether the address is one line.

        Raises:
            ScreenedAddressError: If a rule applies.
        """
        names = (await self._service.address_fields()).names
        screened = screen_address(
            params.address if isinstance(params.address, str) else address,
            params.screen or (),
            street_field=next(iter(names), ""),
            connectors=await self._service._intersection_connectors(),
        )
        if screened is not None:
            raise ScreenedAddressError(*screened)
