"""ServerInfo: what an ArcGIS server reports about itself."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True)
class ServerInfo:
    """An ArcGIS server's own description of itself, from ``rest/info``.

    Every value is the server's unverified claim: any server can name any
    portal or token service. Check them with someone who knows the server
    before sending it a token or a password.

    Attributes:
        version: The server's version (``"11.5.0"``); None when not reported,
            as by a portal.
        owning_portal_url: Root URL of the portal the server says it belongs
            to; None for a standalone server.
        owning_org_id: Id of the ArcGIS Online organization the server says
            it belongs to; None elsewhere.
        token_service_url: Where the server says its tokens come from. A
            portal's is its ``generateToken`` endpoint; a standalone server's
            is usually the root above that (``.../arcgis/tokens/``). None
            when not reported.
        uses_tokens: Whether the server says it uses token security; None
            when not reported.
    """

    version: str | None
    owning_portal_url: str | None
    owning_org_id: str | None
    token_service_url: str | None
    uses_tokens: bool | None

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, body: dict) -> Self:
        """Parse the JSON of ``rest/info``, with None for anything missing."""
        auth_info = body.get("authInfo") or {}
        return cls(
            version=body.get("fullVersion") or None,
            owning_portal_url=body.get("owningSystemUrl") or None,
            owning_org_id=body.get("owningTenant") or None,
            token_service_url=auth_info.get("tokenServicesUrl") or None,
            uses_tokens=auth_info.get("isTokenBasedSecurity"),
        )
