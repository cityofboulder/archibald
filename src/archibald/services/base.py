from __future__ import annotations

import re
from abc import ABC
from typing import Self

import httpx

from archibald.client import ArchieClient
from archibald.exceptions import InvalidServiceURL
from archibald.serializers._geometry import convert_sr


class BaseService(ABC):
    """Base class for all ESRI REST service resources.

    Validates that the provided service path ends with the expected service type on
    construction. Provides a single async method for fetching and caching
    service-level metadata.
    """

    expected_type: str

    def __init__(self, client: ArchieClient, service_path: str) -> None:
        self._client = client
        self._service_path = self._validate_path(service_path.rstrip("/"))
        self._service_metadata: dict | None = None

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

    async def max_record_count(self) -> int:
        """Maximum number of records the service returns per request."""
        return (await self._get_service_metadata()).get("maxRecordCount", 1000)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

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
            InvalidServiceURL: If the URL isn't absolute or doesn't end in
                expected_type.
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
            InvalidServiceURL: If the URL isn't absolute.
        """
        parsed = httpx.URL(url)
        if not parsed.is_absolute_url:
            raise InvalidServiceURL(
                f"Expected an absolute URL, got: {url!r}; use the constructor for "
                "a path relative to the client's base_url."
            )
        return str(parsed.copy_with(query=None, fragment=None)).rstrip("/")

    async def _get_service_metadata(self) -> dict:
        """Fetch and cache the service-level metadata JSON.

        Subsequent calls return the cached result without I/O.
        """
        if self._service_metadata is None:
            response = await self._client.get(endpoint=self._service_path)
            self._service_metadata = response.json()
        return self._service_metadata  # type: ignore[return-value]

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

    def _validate_path(self, path: str) -> str:
        """Validate that the path ends with the expected service type and return it.

        The type matches case-insensitively, as ArcGIS servers do; the path
        keeps the caller's casing.

        Args:
            path: Stripped service path, relative to the client's base_url
                or absolute.

        Returns:
            The validated path unchanged.

        Raises:
            InvalidServiceURL: If the path does not end with expected_type.
        """
        if not path.lower().endswith(self.expected_type.lower()):
            raise InvalidServiceURL(
                f"Expected path ending in '{self.expected_type}', got: {path}"
            )
        return path
