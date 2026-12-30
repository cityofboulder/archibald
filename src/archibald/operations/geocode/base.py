"""BaseGeocodeOperation: shared plumbing for a locator's geocoding endpoints."""

from __future__ import annotations

import json
import warnings
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Literal

from archibald.exceptions import InvalidParameterError
from archibald.serializers._addresses import screen_address
from archibald.serializers._geocode import ESRI_PREFERRED_LABELS

if TYPE_CHECKING:
    from archibald.models._literals import ScreenRule
    from archibald.operations.geocode._params import CandidatesParams, GeocodeParams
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
    def _build_match_options(params: CandidatesParams | GeocodeParams) -> dict:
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

    async def _prepare_addresses(
        self,
        addresses: Sequence[str | Mapping[str, str]],
        rules: Collection[ScreenRule],
    ) -> list[tuple[dict[str, str], tuple[ScreenRule, str] | None]]:
        """Match addresses to the locator's address fields, and screen them.

        Args:
            addresses: Addresses from ``normalize_address``. A mapping's field
                names can be in any case.
            rules: The screening rules to check.

        Returns:
            Two values for each address, in order:

            - Its values, keyed by field name as the locator spells it. A
              one-line address has one key, the locator's one-line field:
              ``{"SingleLine": "1777 Broadway"}``.
            - The screening rule that holds it back and the reason, or None
              if it can be sent.

        Raises:
            InvalidParameterError: If an address names a field the locator
                doesn't have, or is a str that isn't blank and the locator has
                no one-line field.
        """
        fields = await self._service.address_fields()
        single_line = await self._service._single_line_field()
        connectors = await self._service._intersection_connectors()
        if single_line is None and any(a and isinstance(a, str) for a in addresses):
            raise InvalidParameterError(
                f"{self._service._service_path} doesn't take one-line addresses. "
                f"Pass a mapping of its address fields: {', '.join(fields.names)}."
            )
        given = {name for a in addresses if isinstance(a, Mapping) for name in a}
        spelling = dict(zip(given, fields._resolve_names(given, ignore_case=True)))
        street_field = next(iter(fields.names), "")

        prepared = []
        for address in addresses:
            if isinstance(address, Mapping):
                address = {spelling[name]: value for name, value in address.items()}
                data = address
            else:
                data = {} if single_line is None else {single_line: address}
            screened = screen_address(
                address, rules, street_field=street_field, connectors=connectors
            )
            prepared.append((data, screened))
        return prepared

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

    async def _validate_match_options(
        self, params: CandidatesParams | GeocodeParams
    ) -> None:
        """Check the options that name something in the locator's metadata.

        Args:
            params: The options to check.

        Raises:
            InvalidParameterError: If a provided category or out_field isn't
                one of the locator's.
        """
        if params.category is not None:
            await self._validate_category(params.category)
        if params.out_fields is not None:
            (await self._service.candidate_fields())._resolve_names(params.out_fields)

    async def _warn_credits(
        self, count: int, *, kind: Literal["address", "point"]
    ) -> None:
        """Warn that a request may cost credits, if the locator is Esri's World.

        Esri sets which requests are charged and can change it, so every
        lookup warns.

        Call it from ``execute``, just before sending: the warning is
        attributed to the code that called the service's method.

        Args:
            count: How many addresses or points will be sent. No warning when
                0.
            kind: What is being sent.
        """
        if not count or not await self._service.is_world_locator():
            return
        plural = {"address": "addresses", "point": "points"}[kind]
        warnings.warn(
            f"This may use ArcGIS Online credits: sending {count} "
            f"{kind if count == 1 else plural} to Esri's World geocoder.",
            stacklevel=4,
        )
