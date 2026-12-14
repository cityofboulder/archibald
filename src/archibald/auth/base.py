# archibald/auth/base.py
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator

import httpx
from anyio import Lock
from pydantic import SecretStr

from archibald.errors import handle_esri_errors
from archibald.exceptions import ConfigurationError, TokenRefreshError


class ArcGISAuth(httpx.Auth, ABC):
    """Abstract base class for all archibald authentication implementations.

    Subclasses must implement get_token(), which is called on every request.
    Token caching, refresh logic, and expiry management are the subclass's
    responsibility. This base class owns only the header injection contract.
    """

    requires_response_body = False

    @property
    def portal_url(self) -> str | None:
        """Root URL of the portal this auth belongs to, or None if it has none.

        Portal endpoints (items, search) are built from this root. The base
        implementation returns None; subclasses tied to a portal override it.
        """
        return None

    @property
    def server_url(self) -> str | None:
        """Root URL of the standalone server this auth belongs to, or None.

        The base implementation returns None; subclasses for an account on an
        ArcGIS Server override it.
        """
        return None

    @abstractmethod
    async def get_token(self) -> str:
        """Return a valid access token.

        Implementations are responsible for caching, refresh, and expiry.
        This method must always return a token that is ready to use.
        """

    @abstractmethod
    async def force_refresh(self) -> None:
        """Unconditionally refresh the access token.

        Called by ArchieClient when a 498/499 response is received. Implementations
        must fetch a fresh token regardless of any cached state.
        """

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        """Inject the Bearer token into the request's Authorization header."""
        token = await self.get_token()
        request.headers["Authorization"] = f"Bearer {token}"
        yield request

    async def __aenter__(self) -> ArcGISAuth:
        """Enter the async context manager."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Exit the async context manager and release resources."""
        await self.aclose()

    async def aclose(self) -> None:
        """Release any resources held by this auth instance.

        Subclasses that hold an internal httpx.AsyncClient should override
        this method to close it. The base implementation is a no-op.
        """


class GenerateTokenAuth(ArcGISAuth):
    """Trades a username and password for tokens at a generateToken endpoint.

    Lazily initialises an internal httpx.AsyncClient on the first request.
    Tokens are cached and proactively refreshed before expiry. Safe for use
    across concurrent requests via an anyio.Lock. Subclasses set _TOKEN_PATH,
    the endpoint's path under root_url.

    Args:
        username: Account username.
        password: Account password. Stored internally as a SecretStr.
        root_url: Root URL of the portal or server to sign in to. Tokens are
            issued for it as their referer.
        expiration: Token lifetime in minutes.

    Raises:
        ConfigurationError: If username or password is empty, or expiration
            is less than 1.
    """

    _EXPIRY_BUFFER_SECONDS = 60
    _TOKEN_PATH: str

    def __init__(
        self,
        username: str,
        password: str,
        *,
        root_url: str,
        expiration: int,
    ) -> None:
        if not username:
            raise ConfigurationError("username must not be empty.")
        if not password:
            raise ConfigurationError("password must not be empty.")
        if expiration < 1:
            raise ConfigurationError("expiration must be at least 1 minute.")

        self._username = username
        self._password = SecretStr(password)
        self._root_url = root_url.rstrip("/")
        self._token_url = self._root_url + self._TOKEN_PATH
        self._expiration = expiration

        self._token: SecretStr | None = None
        self._expires_at: float = 0.0
        self._client: httpx.AsyncClient | None = None
        self._lock: Lock | None = None

    def _is_valid(self) -> bool:
        """Return True if the cached token exists and is not close to expiry."""
        return (
            self._token is not None
            and time.time() < self._expires_at - self._EXPIRY_BUFFER_SECONDS
        )

    async def _get_client(self) -> httpx.AsyncClient:
        """Return the internal httpx.AsyncClient, creating it if necessary."""
        if self._client is None:
            self._client = httpx.AsyncClient()
        return self._client

    async def _get_lock(self) -> Lock:
        """Return the anyio.Lock, creating it if necessary."""
        if self._lock is None:
            self._lock = Lock()
        return self._lock

    @handle_esri_errors
    async def _request_token(self) -> httpx.Response:
        """POST to the generateToken endpoint and return the raw response.

        Raises:
            TokenRefreshError: If the HTTP request itself fails.
        """
        client = await self._get_client()
        try:
            return await client.post(
                self._token_url,
                data={
                    "username": self._username,
                    "password": self._password.get_secret_value(),
                    "client": "referer",
                    "referer": self._root_url,
                    "expiration": self._expiration,
                    "f": "json",
                },
            )
        except httpx.HTTPError as exc:
            # exc holds the request, and with it the password
            raise TokenRefreshError(
                f"Token request failed ({type(exc).__name__}): {exc}"
            ) from None

    async def _fetch_token(self) -> None:
        """Request a new token and store it along with its expiry.

        Raises:
            TokenRefreshError: If the response does not contain a valid token
                or expiry.
        """
        response = await self._request_token()
        body = response.json()

        token = body.get("token")
        expires = body.get("expires")

        if not token:
            raise TokenRefreshError("Token endpoint response did not contain a token.")
        if expires is None:
            raise TokenRefreshError(
                "Token endpoint response did not contain an expiry."
            )

        self._token = SecretStr(token)
        self._expires_at = expires / 1000.0

    async def get_token(self) -> str:
        """Return a valid token, refreshing if necessary.

        Uses a double-checked lock to prevent concurrent refresh races.

        Raises:
            TokenRefreshError: If the token cannot be obtained or refreshed.
        """
        if self._is_valid():
            return self._token.get_secret_value()  # type: ignore[union-attr]

        lock = await self._get_lock()
        async with lock:
            if not self._is_valid():
                await self._fetch_token()

        return self._token.get_secret_value()  # type: ignore[union-attr]

    async def force_refresh(self) -> None:
        """Invalidate the cached token and fetch a new one immediately.

        Intended for use by the client layer when a 498 or 499 is received
        despite a nominally valid token.

        Raises:
            TokenRefreshError: If the token cannot be refreshed.
        """
        self._token = None
        self._expires_at = 0.0
        await self.get_token()

    async def aclose(self) -> None:
        """Close the internal httpx.AsyncClient if one was created."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
