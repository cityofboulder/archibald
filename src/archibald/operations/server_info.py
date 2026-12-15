"""Operation for an ArcGIS Server's /rest/info endpoint."""

from __future__ import annotations

from typing import TYPE_CHECKING

from archibald.models.server_info import ServerInfo

if TYPE_CHECKING:
    from archibald.server import Server


class ServerInfoOperation:
    """Fetch what a server reports about itself.

    Holds a reference to its owning server to access the client and server
    root. Instantiated once at Server.__init__ time.
    """

    def __init__(self, server: Server) -> None:
        self._server = server
        self._endpoint = f"{server._server_url}/rest/info"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self) -> ServerInfo:
        """Fetch the server's description of itself, without the auth token.

        Returns:
            The server's description of itself.
        """
        response = await self._server._client.get(endpoint=self._endpoint, auth=None)
        return ServerInfo._from_esri(response.json())
