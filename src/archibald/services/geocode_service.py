from __future__ import annotations

from collections.abc import Collection, Hashable, Mapping, Sequence
from typing import Literal

import geopandas as gpd
import pandas as pd
from shapely.geometry.base import BaseGeometry

from archibald.client import Client
from archibald.exceptions import ServiceCapabilityError
from archibald.models._literals import (
    LocationType,
    LocatorFeatureType,
    PreferredLabel,
    ScreenRule,
)
from archibald.models.candidates_result import CandidatesResult
from archibald.models.capabilities import GeocodeCapabilities
from archibald.models.fields_result import FieldsResult
from archibald.models.geocode_result import GeocodeResult
from archibald.models.reverse_geocode_result import ReverseGeocodeResult
from archibald.models.suggest_result import SuggestResult
from archibald.operations.geocode import (
    CandidatesOperation,
    CandidatesParams,
    GeocodeOperation,
    GeocodeParams,
    ReverseGeocodeOperation,
    ReverseGeocodeParams,
    SuggestOperation,
    SuggestParams,
)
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
        self._candidates_op = CandidatesOperation(self)
        self._geocode_op = GeocodeOperation(self)
        self._reverse_geocode_op = ReverseGeocodeOperation(self)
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

    async def is_world_locator(self) -> bool:
        """Whether this is Esri's World geocoder, which can cost credits.

        Returns:
            ``locatorProperties.isAGOWorldLocator``, or False when the locator
            does not report it.
        """
        properties = await self._locator_properties()
        return bool(properties.get("isAGOWorldLocator", False))

    async def max_batch_size(self) -> int | None:
        """Most addresses the locator accepts in one geocodeAddresses request.

        Returns:
            ``locatorProperties.MaxBatchSize`` as an int, or None when the
            locator does not report one.
        """
        properties = await self._locator_properties()
        value = properties.get("MaxBatchSize")
        return None if value is None else int(value)

    async def suggested_batch_size(self) -> int | None:
        """Number of addresses the locator recommends per geocodeAddresses request.

        Returns:
            ``locatorProperties.SuggestedBatchSize`` as an int, or None when
            the locator does not report one.
        """
        properties = await self._locator_properties()
        value = properties.get("SuggestedBatchSize")
        return None if value is None else int(value)

    # ------------------------------------------------------------------
    # Geocoding operations
    # ------------------------------------------------------------------

    async def find_candidates(
        self,
        address: str | Mapping,
        *,
        magic_key: str | None = None,
        max_locations: int | None = None,
        min_score: float | None = None,
        out_fields: str | Sequence[str] | None = None,
        out_sr: int | str | None = None,
        location: BaseGeometry | dict | str | None = None,
        search_extent: BaseGeometry | dict | str | None = None,
        in_sr: int | str | None = None,
        category: str | Sequence[str] | None = None,
        country_code: str | None = None,
        location_type: LocationType | None = None,
        preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None,
        match_out_of_range: bool | None = None,
        lang_code: str | None = None,
        for_storage: bool = False,
        screen: Collection[ScreenRule] | None = ("empty",),
    ) -> CandidatesResult:
        """Find every place that may be the address given.

        Locators can ignore options they don't use, without an error.

        Args:
            address: The address on one line, or a mapping of the names
                ``address_fields()`` returns, to values. Extra
                whitespace, invisible characters and blank fields are removed.
            magic_key: The ``magic_key`` of a suggestion, with its ``text`` as
                *address*. The locator looks up the key and ignores the text.
            max_locations: The most candidates to return, 1 or more. Defaults
                to every match, up to the locator's own limit.
            min_score: The lowest score to keep, from 0 to 100. Applied after
                *max_locations*, so fewer candidates can come back than exist.
                Locators already leave out low scores themselves.
            out_fields: One or more of the names ``candidate_fields()``
                returns, spelled the same, to return as attributes. None or
                ``"*"`` returns all.
            out_sr: WKID or WKT to return locations in. Defaults to the
                locator's own. Locators ignore a WKID they don't know, so
                check the result's ``crs``. Coordinates among the attributes
                aren't converted.
            location: Point to prefer candidates near. It can change their
                order, so the best score may not be first, and which are
                returned. Shapely, or ESRI JSON as a dict or str (or
                ``"x,y"``).
            search_extent: Area to limit candidates to; its bounding box is
                used. Shapely, or ESRI JSON as a dict or str (or
                ``"xmin,ymin,xmax,ymax"``).
            in_sr: WKID or WKT of *location* and *search_extent*. Required
                when either doesn't carry its own spatial reference, which
                shapely geometries never do.
            category: One or more of the names ``categories()`` returns, in
                any case, to limit candidates to.
            country_code: Country to limit candidates to, e.g. ``"USA"``.
                Locators that cover one area usually ignore it.
            location_type: Whether to place matches on the building
                (``"rooftop"``) or on the street beside it (``"street"``).
            preferred_label_values: Which city name and which street name to
                prefer in the matched addresses, at most one of each.
            match_out_of_range: Whether to match house numbers just past a
                street's known range.
            lang_code: Language to return addresses in, e.g. ``"en"``.
            for_storage: Whether to ask for results that may be stored. Esri's
                World geocoder requires it before you save its results, and
                then the request costs ArcGIS Online credits and needs a
                token. Other locators ignore it.
            screen: Rules that hold an address back instead of sending it:
                ``"empty"``, ``"po_box"``, ``"numeric_only"`` (ZIP codes pass)
                and ``"alpha_only"`` (intersections pass). None turns
                screening off, and *magic_key* skips it.

        Returns:
            The candidates, in the locator's order; empty when nothing
            matches.

        Raises:
            InvalidParameterError: If address or an option is invalid.
            InvalidParameterError: If address names a field the locator
                doesn't have, or is a str and the locator doesn't take
                one-line addresses.
            InvalidParameterError: If a geometry has no spatial reference and
                in_sr isn't given, or in_sr is given and no geometry needs it.
            InvalidParameterError: If a provided category or out_field isn't
                one of the locator's.
            ScreenedAddressError: If a screening rule applies to the address.
            ServiceCapabilityError: If the locator doesn't advertise Geocode.
            ServiceError: If the server rejects the request, such as for an
                address that is too long or an unknown magic_key.
        """
        params = CandidatesParams(
            address=address,
            magic_key=magic_key,
            max_locations=max_locations,
            min_score=min_score,
            out_fields=out_fields,
            out_sr=out_sr,
            location=location,
            search_extent=search_extent,
            in_sr=in_sr,
            category=category,
            country_code=country_code,
            location_type=location_type,
            preferred_label_values=preferred_label_values,
            match_out_of_range=match_out_of_range,
            lang_code=lang_code,
            for_storage=for_storage,
            screen=screen,
        )
        await self._check_geocode_capabilities()
        return await self._candidates_op.execute(params)

    async def geocode(
        self,
        addresses: Sequence[str | Mapping | None] | pd.Series | pd.DataFrame,
        *,
        address_column: Hashable | None = None,
        field_map: Mapping[Hashable, str] | None = None,
        dedupe: bool = True,
        batch_size: int | None = None,
        min_score: float | None = None,
        out_fields: str | Sequence[str] | None = None,
        out_sr: int | str | None = None,
        search_extent: BaseGeometry | dict | str | None = None,
        in_sr: int | str | None = None,
        category: str | Sequence[str] | None = None,
        country_code: str | None = None,
        location_type: LocationType | None = None,
        preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None,
        match_out_of_range: bool | None = None,
        lang_code: str | None = None,
        screen: Collection[ScreenRule] | None = ("empty",),
    ) -> GeocodeResult:
        """Find the best match for each of many addresses.

        Locators can ignore options they don't use, without an error.

        Args:
            addresses: A list of one-line addresses, a list of mappings of
                the names ``address_fields()`` returns to
                values, a Series of one-line addresses, or a DataFrame. Extra
                whitespace, invisible characters and blank fields are removed.
                A missing address counts as blank.
            address_column: The DataFrame column that holds one-line
                addresses. A DataFrame needs either this or *field_map*.
            field_map: The DataFrame columns that hold parts of an address,
                mapped to the names ``address_fields()`` returns:
                ``{"zip": "Postal"}``.
            dedupe: Whether to send repeated addresses only once and copy the
                match to each of their rows. Ignores case.
            batch_size: How many addresses to send per request, up to
                ``max_batch_size()``. Defaults to ``suggested_batch_size()``,
                or to the maximum when the locator suggests none.
            min_score: The lowest score to call a match, from 0 to 100. Lower
                ones become ``"low_score"`` and keep their data.
            out_fields: One or more of the names ``candidate_fields()``
                returns, spelled the same, to return as attributes. None or
                ``"*"`` returns all, often over 50 for each address, so name a
                few for large inputs.
            out_sr: WKID or WKT to return locations in. Defaults to the
                locator's own. Locators ignore a WKID they don't know, so
                check the result's ``crs``. Coordinates among the attributes
                aren't converted.
            search_extent: Area to limit matches to; its bounding box is
                used. Shapely, or ESRI JSON as a dict or str (or
                ``"xmin,ymin,xmax,ymax"``).
            in_sr: WKID or WKT of *search_extent*. Required when it doesn't
                carry its own spatial reference, which shapely geometries
                never do.
            category: One or more of the names ``categories()`` returns, in
                any case, to limit matches to.
            country_code: Country to limit matches to, e.g. ``"USA"``.
                Locators that cover one area usually ignore it.
            location_type: Whether to place matches on the building
                (``"rooftop"``) or on the street beside it (``"street"``).
            preferred_label_values: Which city name and which street name to
                prefer in the matched addresses, at most one of each.
            match_out_of_range: Whether to match house numbers just past a
                street's known range.
            lang_code: Language to return addresses in, e.g. ``"en"``.
            screen: Rules that hold an address back instead of sending it:
                ``"empty"``, ``"po_box"``, ``"numeric_only"`` (ZIP codes pass)
                and ``"alpha_only"`` (intersections pass). None turns
                screening off.

        Returns:
            One item per input row, in input order. An address that is held
            back, has no match or whose request fails gets an item with that
            status instead of raising.

        Raises:
            InvalidParameterError: If addresses, address_column, field_map or
                an option is invalid.
            InvalidParameterError: If an address names a field the locator
                doesn't have, or is a str and the locator doesn't take
                one-line addresses.
            InvalidParameterError: If search_extent has no spatial reference
                and in_sr isn't given, or in_sr is given and isn't needed.
            InvalidParameterError: If a provided category or out_field isn't
                one of the locator's, or batch_size is over its limit.
            ServiceCapabilityError: If the locator doesn't support batch
                geocoding.
        """
        params = GeocodeParams(
            addresses=addresses,
            address_column=address_column,
            field_map=field_map,
            batch_size=batch_size,
            dedupe=dedupe,
            min_score=min_score,
            out_fields=out_fields,
            out_sr=out_sr,
            search_extent=search_extent,
            in_sr=in_sr,
            category=category,
            country_code=country_code,
            location_type=location_type,
            preferred_label_values=preferred_label_values,
            match_out_of_range=match_out_of_range,
            lang_code=lang_code,
            screen=screen,
        )
        await self._check_batch_geocode_capabilities()
        return await self._geocode_op.execute(params)

    async def reverse_geocode(
        self,
        points: (
            BaseGeometry
            | dict
            | str
            | Sequence[BaseGeometry | dict | str | None]
            | pd.Series
            | gpd.GeoDataFrame
        ),
        *,
        in_sr: int | str | None = None,
        dedupe: bool = True,
        feature_types: LocatorFeatureType | Sequence[LocatorFeatureType] | None = None,
        out_fields: str | Sequence[str] | None = None,
        out_sr: int | str | None = None,
        location_type: LocationType | None = None,
        preferred_label_values: PreferredLabel | Sequence[PreferredLabel] | None = None,
        lang_code: str | None = None,
        for_storage: bool = False,
    ) -> ReverseGeocodeResult:
        """Find the address at or near each point.

        Each point is its own request, so large inputs are slow: 10,000 points
        can take 3 to 4 minutes. The client's ``max_concurrent_requests`` sets
        how many are sent at once.

        Locators can ignore options they don't use, without an error.

        Args:
            points: One point, or a list, Series, GeoSeries or GeoDataFrame of
                them. Each is shapely, or ESRI JSON as a dict or str (or
                ``"x,y"``). A GeoDataFrame's active geometry is used. Missing
                points are allowed, and aren't sent.
            in_sr: WKID or WKT of the points that don't carry their own
                spatial reference. Shapely points and ``"x,y"`` never do,
                except in a GeoSeries or GeoDataFrame with a CRS. Check it
                carefully: some locators ignore a WKID they don't know, and
                return the wrong address without an error.
            dedupe: Whether to send identical points only once and copy the
                address to each of their rows.
            feature_types: Kinds of place to look for, such as
                ``"point_address"``. Asking for several can find less than
                asking for one: a locator searches up to 500 m for one type,
                but much less far for each of several. None looks for every
                type except ``"street_intersection"`` and ``"street_name"``.
            out_fields: One or more of the names ``candidate_fields()`` and
                ``address_fields()`` return, spelled the same, or ``InputX``
                and ``InputY``, to return as attributes. None or ``"*"``
                returns the locator's default set, which isn't all of them:
                ``Distance``, for one, has to be named.
            out_sr: WKID or WKT to return locations in. Defaults to the
                locator's own. Locators ignore a WKID they don't know, so
                check the result's ``crs``. Coordinates among the attributes
                aren't converted.
            location_type: Whether to place matches on the building
                (``"rooftop"``) or on the street beside it (``"street"``).
            preferred_label_values: Which city name and which street name to
                prefer in the addresses, at most one of each.
            lang_code: Language to return addresses in, e.g. ``"en"``.
            for_storage: Whether to ask for results that may be stored. Esri's
                World geocoder requires it before you save its results, and
                then the request needs a token and costs ArcGIS Online credits
                for each point sent; with *dedupe*, identical points are sent
                once. Other locators ignore it.

        Returns:
            One item per input row, in input order. A point that is missing,
            has no address nearby or whose request fails gets an item with
            that status instead of raising.

        Raises:
            InvalidParameterError: If points or an option is invalid.
            InvalidParameterError: If a point has no spatial reference and
                in_sr isn't given, or in_sr is given and no point needs it.
            InvalidParameterError: If a provided out_field isn't one of the
                locator's.
            ServiceCapabilityError: If the locator doesn't advertise
                ReverseGeocode.
        """
        params = ReverseGeocodeParams(
            points=points,
            in_sr=in_sr,
            dedupe=dedupe,
            feature_types=feature_types,
            out_fields=out_fields,
            out_sr=out_sr,
            location_type=location_type,
            preferred_label_values=preferred_label_values,
            lang_code=lang_code,
            for_storage=for_storage,
        )
        await self._check_reverse_geocode_capabilities()
        return await self._reverse_geocode_op.execute(params)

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

    async def _check_batch_geocode_capabilities(self) -> None:
        """Check that the locator advertises Geocode and takes batches.

        Raises:
            ServiceCapabilityError: If it doesn't.
        """
        if not (await self.geocode_capabilities()).batch_geocode:
            raise ServiceCapabilityError(
                f"{self._service_path} does not support batch geocoding."
            )

    async def _check_geocode_capabilities(self) -> None:
        """Check that the locator advertises Geocode.

        Raises:
            ServiceCapabilityError: If it doesn't.
        """
        if not (await self.geocode_capabilities()).geocode:
            raise ServiceCapabilityError(
                f"{self._service_path} does not support geocoding."
            )

    async def _check_reverse_geocode_capabilities(self) -> None:
        """Check that the locator advertises ReverseGeocode.

        Raises:
            ServiceCapabilityError: If it doesn't.
        """
        if not (await self.geocode_capabilities()).reverse_geocode:
            raise ServiceCapabilityError(
                f"{self._service_path} does not support reverse geocoding."
            )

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
        properties = await self._locator_properties()
        connectors = properties.get("IntersectionConnectors") or "& @ | and at"
        return tuple(connectors.split())

    async def _locator_properties(self) -> dict:
        """Settings the locator lists under ``locatorProperties``.

        Returns:
            The metadata's ``locatorProperties``; empty when it has none.
        """
        return (await self._get_service_metadata()).get("locatorProperties", {})

    async def _single_line_field(self) -> str | None:
        """Name of the field that takes a whole address on one line.

        Returns:
            The metadata's ``singleLineAddressField`` name, which differs
            between locators, or None when the locator has no such field.
        """
        metadata = await self._get_service_metadata()
        return (metadata.get("singleLineAddressField") or {}).get("name")
