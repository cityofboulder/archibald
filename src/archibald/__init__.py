"""archibald — async Python client for ESRI ArcGIS REST APIs."""

from typing import TYPE_CHECKING, Any

from archibald.auth import (
    ArcGISAuth,
    NoAuth,
    PortalTokenAuth,
    ServerTokenAuth,
    UserTokenAuth,
)
from archibald.client import ArchieClient, Client
from archibald.exceptions import (
    ArchieError,
    ArcGISError,
    ArchieClientError,
    AuthorizationError,
    ConfigurationError,
    InvalidParameterError,
    InvalidServiceURL,
    LayerCapabilityError,
    MissingGeometryError,
    NotFoundError,
    ServiceError,
    TokenExpiredError,
    TokenMissingError,
    TokenRefreshError,
    TruncatedResponseError,
)
from archibald.models import (
    ApplyEditsResult,
    AttachmentCapabilities,
    DirectoryListing,
    DistanceUnit,
    EditCapabilities,
    EditFieldsInfo,
    EditKind,
    EditResultItem,
    EditStatus,
    ExtentResult,
    FieldsResult,
    GroupInfo,
    GroupRole,
    ItemInfo,
    QueryCapabilities,
    QueryResult,
    SearchResult,
    ServerInfo,
    ServiceInfo,
    SpatialRel,
    StatisticTuple,
    StatisticType,
    StatisticsResult,
)
from archibald.portal import Portal
from archibald.server import Server
from archibald.services import (
    BaseService,
    FeatureLayer,
    FeatureService,
    Layer,
    MapLayer,
    MapService,
    Service,
)

__all__ = [
    # auth
    "ArcGISAuth",
    "NoAuth",
    "PortalTokenAuth",
    "ServerTokenAuth",
    "UserTokenAuth",
    # client
    "Client",
    "ArchieClient",
    # exceptions
    "ArchieError",
    "ArcGISError",
    "TokenExpiredError",
    "TokenMissingError",
    "AuthorizationError",
    "NotFoundError",
    "ServiceError",
    "TruncatedResponseError",
    "ArchieClientError",
    "TokenRefreshError",
    "ConfigurationError",
    "InvalidServiceURL",
    "LayerCapabilityError",
    "InvalidParameterError",
    "MissingGeometryError",
    # models
    "QueryResult",
    "FieldsResult",
    "ApplyEditsResult",
    "EditResultItem",
    "EditKind",
    "EditStatus",
    "ExtentResult",
    "QueryCapabilities",
    "AttachmentCapabilities",
    "EditCapabilities",
    "EditFieldsInfo",
    "DistanceUnit",
    "SpatialRel",
    "StatisticTuple",
    "StatisticType",
    "StatisticsResult",
    "ItemInfo",
    "GroupInfo",
    "GroupRole",
    "SearchResult",
    "ServerInfo",
    "ServiceInfo",
    "DirectoryListing",
    # portal and server
    "Portal",
    "Server",
    # services
    "Service",
    "Layer",
    "BaseService",
    "BaseLayer",
    "FeatureService",
    "MapService",
    "FeatureLayer",
    "MapLayer",
]

if TYPE_CHECKING:
    from archibald.services.layers.base import _LegacyLayer as BaseLayer


def __getattr__(name: str) -> Any:
    """Return the deprecated ``BaseLayer`` name, with a DeprecationWarning."""
    if name == "BaseLayer":
        from archibald import services

        return services.BaseLayer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
