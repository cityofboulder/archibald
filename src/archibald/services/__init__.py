"""ESRI service and layer resource clients."""

from typing import TYPE_CHECKING, Any

from archibald.services.base import BaseService
from archibald.services.feature_service import FeatureService
from archibald.services.geocode_service import GeocodeService
from archibald.services.layer import Layer
from archibald.services.map_service import MapService
from archibald.services.service import Service
from archibald.services.layers.feature_layer import FeatureLayer
from archibald.services.layers.map_layer import MapLayer

__all__ = [
    "Service",
    "Layer",
    "GeocodeService",
    "BaseService",
    "BaseLayer",
    "FeatureService",
    "FeatureLayer",
    "MapService",
    "MapLayer",
]

if TYPE_CHECKING:
    from archibald.services.layers.base import _LegacyLayer as BaseLayer


def __getattr__(name: str) -> Any:
    """Return the deprecated ``BaseLayer`` name, with a DeprecationWarning."""
    if name == "BaseLayer":
        from archibald.services.layers import base

        return base.BaseLayer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
