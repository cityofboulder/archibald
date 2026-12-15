"""Server: an ArcGIS Server, and what it reports about itself."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

import httpx

from archibald.client import ArchieClient
from archibald.exceptions import ConfigurationError, InvalidServiceURL
from archibald.models.directory_listing import DirectoryListing
from archibald.models.server_info import ServerInfo
from archibald.models.service_info import ServiceInfo
from archibald.operations.directory import DirectoryOperation

if TYPE_CHECKING:
    from archibald.services.service import Service


class Server:
    """An ArcGIS Server, reached through a client.

    Works with any auth: a server that belongs to a portal takes the portal's
    tokens. Requests go through the client, so the token goes to the server
    only if the client trusts the server's host. On a host it doesn't trust,
    listings are made anonymously, without saying so, and leave out the
    secured services.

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
        self._directory_op = DirectoryOperation(self)
        self._services_by_path: dict[str, Service] = {}

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def folders(self) -> tuple[str, ...]:
        """List the folders at the root of the services directory.

        Folders are one level deep. A server lists folders the caller can't
        read, too. Anonymous on a host the client doesn't trust.

        Returns:
            The folder names, in the server's order; empty for a server with
            no folders, such as ArcGIS Online's hosted servers.
        """
        listing = await self._directory_op.execute()
        return listing.folders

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

    def service(self, service: str | ServiceInfo) -> Service:
        """Return a FeatureServer or MapServer service on this server. Sends no request.

        The same path returns the same object each time, so repeated calls
        share its cached metadata. Its ``server`` is this server.

        Args:
            service: The service's path under ``rest/services``, such as
                ``"osmp/TrailsNEW/FeatureServer"``, or a ``ServiceInfo`` from
                ``services()`` or ``walk()``. A ``ServiceInfo`` is placed on
                this server by its name and type; its ``url`` isn't used.

        Returns:
            The service, at its absolute URL on this server.

        Raises:
            InvalidServiceURL: If the path, or the ``ServiceInfo``'s type,
                isn't a FeatureServer or MapServer.
        """
        from archibald.services.service import Service

        if isinstance(service, ServiceInfo):
            service = f"{service.name}/{service.type}"
        path = service.strip("/")
        if path not in self._services_by_path:
            built = Service(self._client, f"{self._server_url}/rest/services/{path}")
            built._server = self
            self._services_by_path[path] = built
        return self._services_by_path[path]

    async def services(self, folder: str | None = None) -> tuple[ServiceInfo, ...]:
        """List the services at the root of the directory or in one folder.

        Lists only the services the caller can see: anonymous on a host the
        client doesn't trust, so secured services are left out.

        Args:
            folder: A folder name from ``folders()``; None for the root.

        Returns:
            The services, in the server's order, every type included.

        Raises:
            InvalidParameterError: If *folder* isn't letters, digits and
                underscores. No request is sent.
            TokenMissingError: If the folder is secured and no token was sent.
            AuthorizationError: If the caller can't read the folder.
        """
        listing = await self._directory_op.execute(folder)
        return listing.services

    async def walk(self) -> DirectoryListing:
        """List every folder and every service on the server.

        Lists the root, then every folder concurrently. A folder that answers
        499 or 403 is skipped and named in ``inaccessible_folders``. Anonymous
        on a host the client doesn't trust.

        Returns:
            The folders, and the services of the root and each readable
            folder, in the server's order.

        Raises:
            Exception: Any other failing folder's error, with its original type
                and a note naming the folder. The remaining requests are
                cancelled.
        """
        return await self._directory_op.execute(all_folders=True)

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
