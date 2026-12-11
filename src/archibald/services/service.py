"""Service: a FeatureServer or MapServer service resource."""

from __future__ import annotations

from archibald.services.base import BaseService


class Service(BaseService):
    """ESRI FeatureServer or MapServer service resource.

    ``kind`` says which. What the service and its layers support comes from
    their metadata, not from the kind.
    """

    _service_types = ("FeatureServer", "MapServer")
