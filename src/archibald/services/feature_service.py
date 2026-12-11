from __future__ import annotations

from archibald.services.service import Service


class FeatureService(Service):
    """ESRI FeatureServer service resource: a ``Service`` that accepts only FeatureServer."""

    expected_type = "FeatureServer"
    _service_types = (expected_type,)
