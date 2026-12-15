"""Server: an ArcGIS Server, and what it reports about itself."""

from __future__ import annotations

from typing import Self

import httpx

from archibald.client import ArchieClient
from archibald.exceptions import ConfigurationError, InvalidServiceURL
from archibald.models.server_info import ServerInfo


class Server:
    """An ArcGIS Server, reached through a client.

    Works with any auth: a server that belongs to a portal takes the portal's
    tokens. Requests go through the client, so the token goes to the server
    only if the client trusts the server's host.

    Args:
        client: The client to send requests with.
        server_url: Root URL of the server: the part of a service URL before
            ``/rest/services``, such as ``https://host/arcgis``. Defaults to
            the server in the client's base_url, then to
            ``client.auth.server_url``. Use ``from_url()`` for a longer URL.

    Raises:
        ConfigurationError: If *server_url* includes ``/rest``, or isn't given
            and neither the client nor its auth names a server.
    """

    def __init__(self, client: ArchieClient, *, server_url: str | None = None) -> None:
        self._client = client
        self._server_url = self._resolve_server_url(server_url)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    @classmethod
    def from_url(cls, client: ArchieClient, url: str) -> Self:
        """Construct the server behind a REST URL.

        Args:
            client: The client to send requests with.
            url: Any REST URL on the server, such as a folder, service or
                layer URL. Any query string or fragment is ignored.

        Returns:
            The server.

        Raises:
            InvalidServiceURL: If *url* isn't a full URL containing '/rest/'.
        """
        return cls(client, server_url=cls._extract_root(url))

    async def info(self) -> ServerInfo:
        """Fetch what the server reports about itself.

        Says which portal the server belongs to and where its tokens come
        from, for working out a 498/499. The values are the server's own
        unverified claims. Sent without the auth token, which the endpoint
        doesn't need, so it works before credentials do.

        Returns:
            The server's description of itself.
        """
        response = await self._client.get(
            endpoint=f"{self._server_url}/rest/info", auth=None
        )
        return ServerInfo._from_esri(response.json())

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_root(url: str) -> str:
        """Return the part of a REST URL before its first 'rest' path segment.

        Raises:
            InvalidServiceURL: If *url* isn't an absolute URL with a 'rest'
                path segment.
        """
        parsed = httpx.URL(url)
        root, rest, _ = f"{parsed.path}/".partition("/rest/")
        if not (parsed.is_absolute_url and rest):
            raise InvalidServiceURL(
                f"Expected a full URL containing '/rest/', got: {url}"
            )
        return str(parsed.copy_with(path=root or "/", query=None, fragment=None))

    def _resolve_server_url(self, server_url: str | None) -> str:
        """Return the server root, without a trailing slash.

        The first one set of *server_url*, the client's base_url and the
        auth's server_url.

        Raises:
            ConfigurationError: If none is set, or *server_url* has a 'rest'
                path segment.
        """
        if server_url and "/rest/" in f"{server_url}/":
            raise ConfigurationError(
                "server_url must be the server's root, without '/rest/services' "
                f"or anything after it; got: {server_url}. Server.from_url() "
                "takes a longer URL."
            )
        base_url = self._client._base_url
        url = (
            server_url
            or (base_url and self._extract_root(base_url))
            or self._client.auth.server_url
        )
        if not url:
            raise ConfigurationError(
                "Server needs a server URL: pass server_url=, pass base_url to "
                "ArchieClient(), or use an auth with one "
                "(ServerTokenAuth(server_url=...))."
            )
        return url.rstrip("/")
