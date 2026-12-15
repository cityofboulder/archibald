"""ServiceInfo: one service in an ArcGIS Server's directory listing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True)
class ServiceInfo:
    """A service as a server's directory lists it.

    Every type the server lists is kept, including ones archibald has no
    class for (``GPServer``, ``SceneServer``). One service can be listed
    once per type.

    Attributes:
        name: The service's name, with its folder (``"osmp/TrailsNEW"``).
        type: The service type (``"FeatureServer"``, ``"MapServer"``, ...).
        folder: The folder the service is in; None at the root.
        url: The service's URL, built on the server root that was asked,
            never taken from the listing, so its host is the caller's.
    """

    name: str
    type: str
    folder: str | None
    url: str

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, entry: dict, services_url: str) -> Self:
        """Parse one entry of a listing's ``services``.

        Args:
            entry: The entry, ``{name, type}`` and sometimes ``url``, which is
                ignored.
            services_url: The ``{root}/rest/services`` URL that was asked.
        """
        name, type_ = entry["name"], entry["type"]
        return cls(
            name=name,
            type=type_,
            folder=name.rpartition("/")[0] or None,
            url=f"{services_url}/{name}/{type_}",
        )
