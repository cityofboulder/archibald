from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx

from archibald.auth.base import GenerateTokenAuth
from archibald.exceptions import ConfigurationError


class ServerTokenAuth(GenerateTokenAuth):
    """Signs in to a standalone ArcGIS Server with a username and password.

    For an account on the server itself. If the server belongs to a portal
    (``client.server_info()`` says whether it does), use PortalTokenAuth with
    the portal account instead.

    Tokens are cached and proactively refreshed before expiry. Safe for use
    across concurrent requests.

    Args:
        username: Server account username.
        password: Server account password. Stored internally as a SecretStr.
        server_url: Root URL of the server: the part of a service URL before
            ``/rest/services``, such as ``https://host/arcgis``.
        expiration: Token lifetime in minutes. Defaults to 60. The server may
            cap it.

    Raises:
        ConfigurationError: If username or password is empty, expiration is
            less than 1, or server_url includes ``/rest``.
    """

    _TOKEN_PATH = "/tokens/generateToken"

    def __init__(
        self, username: str, password: str, *, server_url: str, expiration: int = 60
    ) -> None:
        super().__init__(
            username,
            password,
            root_url=self._validate_server_url(server_url),
            expiration=expiration,
        )

    @property
    def server_url(self) -> str:
        """Root URL of the server tokens are generated from."""
        return self._root_url

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        """Inject the token and the Referer it was issued for.

        A standalone server rejects the token (498) without that Referer.
        """
        request.headers["Referer"] = self._root_url
        async for authorized in super().async_auth_flow(request):
            yield authorized

    @staticmethod
    def _validate_server_url(url: str) -> str:
        """Validate that *url* is a server root and return it.

        Raises:
            ConfigurationError: If *url* has a ``rest`` path segment.
        """
        if "/rest/" in f"{url}/":
            raise ConfigurationError(
                "server_url must be the server's root, without '/rest/services' "
                f"or anything after it; got: {url}"
            )
        return url
