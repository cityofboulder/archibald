from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from shapely.geometry.base import BaseGeometry

from archibald.client import Client
from archibald.exceptions import ServiceCapabilityError
from archibald.models.capabilities import GeocodeCapabilities
from archibald.models.fields_result import FieldsResult
from archibald.models.suggest_result import SuggestResult
from archibald.operations.geocode import SuggestOperation, SuggestParams
from archibald.services.base import BaseService


class GeocodeService(BaseService):
    """ESRI GeocodeServer (address locator) service resource."""

    _service_types = ("GeocodeServer",)

    def __init__(self, client: Client, service_path: str) -> None:
        """Construct a locator. Sends no request.

        Args:
            client: The client to send requests with.
            service_path: Path or URL ending in "GeocodeServer".

        Raises:
            InvalidServiceURL: If the path doesn't end in "GeocodeServer".
        """
        super().__init__(client, service_path)
        self._suggest_op = SuggestOperation(self)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    async def address_fields(self) -> FieldsResult:
        """Fields the locator accepts an address in, one part to each.

        Returns:
            The metadata's ``addressFields``, in the locator's order; empty
            when it lists none. The one-line field isn't among them.
        """
        metadata = await self._get_service_metadata()
        return FieldsResult(fields=metadata.get("addressFields") or [])

    async def candidate_fields(self) -> FieldsResult:
        """Fields the locator can return with each match.

        Returns:
            The metadata's ``candidateFields``, in the locator's order; empty
            when it lists none.
        """
        metadata = await self._get_service_metadata()
        return FieldsResult(fields=metadata.get("candidateFields") or [])

    async def categories(self) -> tuple[str, ...]:
        """Names of the place and address categories the locator can filter by.

        Returns:
            Every name in the metadata's ``categories``, each parent before its
            children; empty when the locator lists none.
        """

        def flatten(entries: list[dict]) -> list[str]:
            """Return the names in *entries* and everything nested in them."""
            return [
                name
                for entry in entries
                for name in (entry["name"], *flatten(entry.get("categories", [])))
            ]

        metadata = await self._get_service_metadata()
        return tuple(flatten(metadata.get("categories", [])))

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
    # Geocoding operations
    # ------------------------------------------------------------------

    async def suggest(
        self,
        text: str,
        *,
        max_suggestions: int | None = None,
        location: BaseGeometry | dict | str | None = None,
        search_extent: BaseGeometry | dict | str | None = None,
        in_sr: int | str | None = None,
        category: str | Sequence[str] | None = None,
        country_code: str | None = None,
        preferred_label_value: Literal["local_city", "postal_city"] | None = None,
    ) -> SuggestResult:
        """Suggest addresses and places that match partly typed text.

        Locators can ignore options they don't use, without an error.

        Args:
            text: The text typed so far.
            max_suggestions: The most suggestions to return, 1 or more.
                Defaults to the locator's own number, usually 5. Locators
                also have an upper limit.
            location: Point to list the nearest suggestions to first. It
                reorders suggestions but doesn't leave any out. Shapely, or
                ESRI JSON as a dict or str (or ``"x,y"``).
            search_extent: Area to limit suggestions to; its bounding box is
                used. Shapely, or ESRI JSON as a dict or str (or
                ``"xmin,ymin,xmax,ymax"``).
            in_sr: WKID or WKT of *location* and *search_extent*. Required
                when either doesn't carry its own spatial reference, which
                shapely geometries never do.
            category: One or more of the names ``categories()`` returns, in
                any case, to limit suggestions to.
            country_code: Country to limit suggestions to, e.g. ``"USA"``.
                Locators that cover one area usually ignore it.
            preferred_label_value: Which city name to prefer in the
                suggestions: the one used for mail (``"postal_city"``) or the
                one the address is in (``"local_city"``).

        Returns:
            The suggestions, in the locator's order; empty when nothing
            matches.

        Raises:
            InvalidParameterError: If text is blank, or an option is invalid.
            InvalidParameterError: If a geometry has no spatial reference and
                in_sr isn't given, or in_sr is given and no geometry needs it.
            InvalidParameterError: If a provided category isn't one of the
                locator's categories.
            ServiceCapabilityError: If the locator doesn't advertise Suggest.
            ServiceError: If the server rejects the request. Some locators
                advertise Suggest but answer it with a 400 "Invalid URL."
        """
        params = SuggestParams(
            text=text,
            max_suggestions=max_suggestions,
            location=location,
            search_extent=search_extent,
            in_sr=in_sr,
            category=category,
            country_code=country_code,
            preferred_label_value=preferred_label_value,
        )
        await self._check_suggest_capabilities()
        return await self._suggest_op.execute(params)

    # ------------------------------------------------------------------
    # Capability checks
    # ------------------------------------------------------------------

    async def geocode_capabilities(self) -> GeocodeCapabilities:
        """What this locator advertises support for, parsed from its metadata.

        Returns:
            The locator's capabilities, built from cached metadata.
        """
        return GeocodeCapabilities.from_metadata(await self._get_service_metadata())

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _check_suggest_capabilities(self) -> None:
        """Check that the locator advertises Suggest.

        Raises:
            ServiceCapabilityError: If it doesn't.
        """
        if not (await self.geocode_capabilities()).suggest:
            raise ServiceCapabilityError(
                f"{self._service_path} does not support suggest."
            )

    async def _intersection_connectors(self) -> tuple[str, ...]:
        """What the locator reads as joining two streets, e.g. ``"&"``.

        Returns:
            The metadata's ``IntersectionConnectors``, or a default set when
            the locator lists none.
        """
        properties = (await self._get_service_metadata()).get("locatorProperties", {})
        connectors = properties.get("IntersectionConnectors") or "& @ | and at"
        return tuple(connectors.split())

    async def _single_line_field(self) -> str | None:
        """Name of the field that takes a whole address on one line.

        Returns:
            The metadata's ``singleLineAddressField`` name, which differs
            between locators, or None when the locator has no such field.
        """
        metadata = await self._get_service_metadata()
        return (metadata.get("singleLineAddressField") or {}).get("name")
