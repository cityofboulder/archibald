"""BaseGeocodeOperation: shared plumbing for a locator's geocoding endpoints."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.serializers._addresses import screen_address
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS

if TYPE_CHECKING:
    from archibald.models._literals import ScreenRule
    from archibald.operations.geocode._params import CandidatesParams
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

    @staticmethod
    def _build_match_options(params: CandidatesParams) -> dict:
        """Convert the options in *params* to ESRI's form data conventions.

        Args:
            params: The options to convert. Ones that only some endpoints
                take, such as ``magic_key`` and ``location``, are ignored; the
                operation adds them.

        Returns:
            Form data for the request. Options that are None are left out,
            except ``outFields``, which becomes ``"*"``.
        """
        data = {
            "outFields": ",".join(params.out_fields or ("*",)),
            "outSR": params.out_sr,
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
        """Match an address to the locator's own address fields.

        Args:
            address: An address from ``normalize_address``. A mapping's field
                names can be in any case.

        Returns:
            The address's values, keyed by field name as the locator spells
            it. A one-line address has a single key, the locator's one-line
            field: ``{"SingleLine": "1777 Broadway"}``.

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

    async def _screen_address(
        self, address: str | Mapping[str, str], rules: Collection[ScreenRule]
    ) -> tuple[ScreenRule, str] | None:
        """Check whether an address should be held back instead of sent.

        Args:
            address: A one-line address as a str, or a mapping returned by
                ``_resolve_address``. Don't pass the mapping it returns for a
                one-line address, which would be read as separate fields.
            rules: The screening rules to check.

        Returns:
            The first rule that applies and the reason, or None if the address
            can be sent.
        """
        names = (await self._service.address_fields()).names
        return screen_address(
            address,
            rules,
            street_field=next(iter(names), ""),
            connectors=await self._service._intersection_connectors(),
        )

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
