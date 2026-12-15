from __future__ import annotations

import re
from abc import ABC
from typing import Self

import httpx

from archibald.client import ArchieClient
from archibald.exceptions import InvalidServiceURL
from archibald.models.item_info import ItemInfo
from archibald.portal._item_reference import ItemReference, is_item_page_url
from archibald.serializers._geometry import convert_sr
from archibald.server import Server


class BaseService(ABC):
    """Base class for all ESRI REST service resources.

    Validates on construction that the service path ends with one of the
    class's service types. Provides a single async method for fetching and
    caching service-level metadata.
    """

    _service_types: tuple[str, ...]

    def __init__(self, client: ArchieClient, service_path: str) -> None:
        self._client = client
        self._service_path = service_path.rstrip("/")
        self._kind = self._resolve_kind(self._service_path)
        self._service_metadata: dict | None = None
        self._server: Server | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    async def crs(self) -> int | str | None:
        """The service's spatial reference system.

        Prefers ``latestWkid``, then ``wkid``; a service with only a custom
        CRS returns its WKT string. None when the service declares no
        spatial reference.
        """
        sr = (await self._get_service_metadata()).get("spatialReference")
        return convert_sr(sr, direction="from_esri")

    async def description(self) -> str:
        """Human-readable service description."""
        return (await self._get_service_metadata()).get("serviceDescription", "")

    @property
    def kind(self) -> str:
        """The service type the path ends in, e.g. ``"FeatureServer"``.

        Spelled as ESRI does, whatever the path's casing.
        """
        return self._kind

    async def max_record_count(self) -> int:
        """Maximum number of records the service returns per request."""
        return (await self._get_service_metadata()).get("maxRecordCount", 1000)

    @property
    def server(self) -> Server:
        """The ArcGIS Server the service is on. Sends no request.

        The server that built the service with ``server.service()``; otherwise
        worked out from the service's URL (the part before ``/rest/``) on
        first access and kept.

        Raises:
            InvalidServiceURL: If the service's URL has no 'rest' path
                segment.
            ConfigurationError: If the service path is relative and the
                client has no base_url.
        """
        if self._server is None:
            url = self._client._build_url(url=None, endpoint=self._service_path)
            self._server = Server.from_url(self._client, url)
        return self._server

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    @classmethod
    async def from_item(cls, client: ArchieClient, item: str | ItemInfo) -> Self:
        """Construct the service a portal item points at.

        The item's URL must name this class's service type; the item's
        ``type`` is ignored, since many "Feature Service" items point at a
        MapServer. The item's host gets the token only if the client already
        trusts it.

        Args:
            client: The ArchieClient instance.
            item: An item id (looked up on the auth's portal), an item page
                URL (looked up on that portal), or an ``ItemInfo``.

        Returns:
            The service at the item's URL.

        Raises:
            InvalidServiceURL: If the item has no URL, names a layer (its URL
                ends in a layer id, or the item page URL has ``sublayer``), or
                its URL doesn't end in one of the class's service types.
            InvalidParameterError: If *item* is an invalid item id or a URL
                that isn't an item page.
            ConfigurationError: If *item* is an item id and the client's auth
                has no portal URL.
            ServiceError: If the item doesn't exist or isn't accessible.
            AuthorizationError: If the item is private and the request has
                no token.
        """
        reference = ItemReference.parse(item)
        info, service_url, layer_id = await cls._resolve_item(client, reference)
        if layer_id is None:
            layer_id = reference.sublayer
        if layer_id is not None:
            raise InvalidServiceURL(
                f"Item {info.id} names layer {layer_id} of {service_url}; use "
                "Layer.from_item()."
            )
        return cls(client, service_url)

    @classmethod
    def from_url(cls, client: ArchieClient, url: str) -> Self:
        """Construct the service from its absolute REST URL.

        Any query string or fragment is ignored, including a token: requests
        authenticate through the client.

        Args:
            client: The ArchieClient instance.
            url: The service's URL, e.g.
                "https://host/arcgis/rest/services/MyService/FeatureServer".

        Returns:
            The service, with the cleaned URL as its path.

        Raises:
            InvalidServiceURL: If the URL isn't absolute, is a portal item
                page, or doesn't end in one of the class's service types.
        """
        return cls(client, cls._clean_url(url))

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_url(url: str) -> str:
        """Return an absolute URL without its query string, fragment or trailing slash.

        Args:
            url: The URL to clean.

        Returns:
            The cleaned URL.

        Raises:
            InvalidServiceURL: If the URL isn't absolute, or is a portal item
                page.
        """
        parsed = httpx.URL(url)
        if not parsed.is_absolute_url:
            raise InvalidServiceURL(
                f"Expected an absolute URL, got: {url!r}; use the constructor for "
                "a path relative to the client's base_url."
            )
        if is_item_page_url(parsed):
            raise InvalidServiceURL(
                f"{url} is a portal item page, not a REST URL; use from_item()."
            )
        return str(parsed.copy_with(query=None, fragment=None)).rstrip("/")

    @classmethod
    def _describe_service_types(cls, suffix: str = "") -> str:
        """Quote the class's service types for an error message.

        Args:
            suffix: Text appended to each type inside its quotes.

        Returns:
            e.g. ``'FeatureServer'``, or ``'FeatureServer/<layer id>' or
            'MapServer/<layer id>'`` with suffix ``"/<layer id>"``.
        """
        return " or ".join(
            f"'{service_type}{suffix}'" for service_type in cls._service_types
        )

    async def _get_service_metadata(self) -> dict:
        """Fetch and cache the service-level metadata JSON.

        Subsequent calls return the cached result without I/O.
        """
        if self._service_metadata is None:
            response = await self._client.get(endpoint=self._service_path)
            self._service_metadata = response.json()
        return self._service_metadata  # type: ignore[return-value]

    @classmethod
    async def _resolve_item(
        cls, client: ArchieClient, reference: ItemReference
    ) -> tuple[ItemInfo, str, int | None]:
        """Fetch a referenced item and split its URL into service URL and layer id.

        Args:
            client: The client to fetch the item with.
            reference: The item reference.

        Returns:
            The item, its cleaned URL without a trailing layer id, and that
            layer id (None when the URL doesn't end in one).

        Raises:
            InvalidServiceURL: If the item has no URL.
        """
        info = await reference.resolve(client)
        if info.url is None:
            raise InvalidServiceURL(f"Item {info.id} ({info.type!r}) has no URL.")
        service_url, layer_id = cls._split_layer_id(cls._clean_url(info.url))
        return info, service_url, layer_id

    def _resolve_kind(self, path: str) -> str:
        """Return the service type a path ends in, spelled as in ``_service_types``.

        The type matches case-insensitively, as ArcGIS servers do; the path
        keeps the caller's casing.

        Args:
            path: Stripped service path, relative to the client's base_url
                or absolute.

        Returns:
            The matching entry of ``_service_types``.

        Raises:
            InvalidServiceURL: If the path ends in none of the service types.
        """
        lowered = path.lower()
        for service_type in self._service_types:
            if lowered.endswith(service_type.lower()):
                return service_type
        raise InvalidServiceURL(
            f"Expected path ending in {self._describe_service_types()}, got: {path}"
        )

    @staticmethod
    def _split_layer_id(url: str) -> tuple[str, int | None]:
        """Split a trailing ``/<layer id>`` off a URL.

        Args:
            url: The URL to split.

        Returns:
            The URL without the layer id, and the layer id; the URL unchanged
            and None when it doesn't end in one.
        """
        match = re.fullmatch(r"(.+)/(\d+)", url, re.ASCII)
        if match is None:
            return url, None
        return match.group(1), int(match.group(2))
