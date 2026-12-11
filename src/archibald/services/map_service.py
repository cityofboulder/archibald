from __future__ import annotations

from archibald.services.service import Service


class MapService(Service):
    """ESRI MapServer service resource: a ``Service`` that accepts only MapServer."""

    expected_type = "MapServer"
    _service_types = (expected_type,)
