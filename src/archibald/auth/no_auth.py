from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx

from archibald.auth.base import ArcGISAuth


class NoAuth(ArcGISAuth):
    """Authentication implementation for public ESRI services that require no credentials.

    Args:
        portal_url: Optional root URL of a portal, for anonymous access to its
            public items and search.
    """

    def __init__(self, portal_url: str | None = None) -> None:
        self._portal_url = None if portal_url is None else portal_url.rstrip("/")

    @property
    def portal_url(self) -> str | None:
        """Root URL of the portal given at construction, or None."""
        return self._portal_url

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        """Pass the request through without adding any Authorization header."""
        yield request

    async def get_token(self) -> str:
        """NoAuth does not issue tokens; returns an empty string."""
        return ""

    async def force_refresh(self) -> None:
        """No-op: NoAuth has no token to refresh."""
