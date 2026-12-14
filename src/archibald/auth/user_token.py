from __future__ import annotations

from typing_extensions import deprecated

from archibald.auth.portal_token import PortalTokenAuth


@deprecated(
    "UserTokenAuth is deprecated and will be removed in 2.0; use PortalTokenAuth, "
    "with portal_url instead of base_url, and expiration by keyword."
)
class UserTokenAuth(PortalTokenAuth):
    """Deprecated 1.x name and signature of PortalTokenAuth.

    Args:
        username: Portal account username.
        password: Portal account password. Stored internally as a SecretStr.
        base_url: Root URL of the portal. Defaults to ArcGIS Online.
        expiration: Token lifetime in minutes. Defaults to 60.

    Raises:
        ConfigurationError: If username or password is empty, or expiration
            is less than 1.
    """

    def __init__(
        self,
        username: str,
        password: str,
        base_url: str = PortalTokenAuth._ARCGIS_ONLINE_URL,
        expiration: int = 60,
    ) -> None:
        super().__init__(username, password, portal_url=base_url, expiration=expiration)
