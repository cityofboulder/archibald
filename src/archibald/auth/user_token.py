from __future__ import annotations

from archibald._deprecations import deprecate_renamed_kwargs
from archibald.auth.base import GenerateTokenAuth


class UserTokenAuth(GenerateTokenAuth):
    """Signs in to a portal (ArcGIS Online or Enterprise) with a username and password.

    Tokens are cached and proactively refreshed before expiry. Safe for use
    across concurrent requests. For an account on an ArcGIS Server that
    belongs to no portal, use ServerTokenAuth.

    Args:
        username: Portal account username.
        password: Portal account password. Stored internally as a SecretStr.
        portal_url: Root URL of the portal. Defaults to ArcGIS Online.
        expiration: Token lifetime in minutes. Defaults to 60.

    Raises:
        ConfigurationError: If username or password is empty, or expiration
            is less than 1.

    Warns:
        DeprecationWarning: If portal_url is passed under its 1.x name,
            base_url.
    """

    _ARCGIS_ONLINE_URL = "https://www.arcgis.com"
    _TOKEN_PATH = "/sharing/rest/generateToken"

    @deprecate_renamed_kwargs("UserTokenAuth", base_url="portal_url")
    def __init__(
        self,
        username: str,
        password: str,
        portal_url: str = _ARCGIS_ONLINE_URL,
        expiration: int = 60,
    ) -> None:
        super().__init__(username, password, root_url=portal_url, expiration=expiration)

    @property
    def portal_url(self) -> str:
        """Root URL of the portal tokens are generated from."""
        return self._root_url
