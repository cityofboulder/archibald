"""archibald — async Python client for ESRI ArcGIS REST APIs."""

from archibald.auth import ArcGISAuth, NoAuth, UserTokenAuth
from archibald.client import ArchieClient
from archibald.exceptions import (
    AddressNotFoundError,
    ArchieError,
    ArcGISError,
    ArchieClientError,
    AuthorizationError,
    CapabilityError,
    ConfigurationError,
    InvalidParameterError,
    InvalidServiceURL,
    LayerCapabilityError,
    MissingGeometryError,
    NotFoundError,
    RejectedAddressError,
    ServiceCapabilityError,
    ServiceError,
    TokenExpiredError,
    TokenMissingError,
    TokenRefreshError,
)
from archibald.models import (
    ApplyEditsResult,
    DistanceUnit,
    EditKind,
    EditResultItem,
    EditStatus,
    ExtentResult,
    FieldsResult,
    QueryResult,
    SpatialRel,
    StatisticTuple,
    StatisticType,
    StatisticsResult,
)
from archibald.services import (
    BaseLayer,
    BaseService,
    FeatureLayer,
    FeatureService,
    MapLayer,
    MapService,
)

__all__ = [
    # auth
    "ArcGISAuth",
    "NoAuth",
    "UserTokenAuth",
    # client
    "ArchieClient",
    # exceptions
    "ArchieError",
    "ArcGISError",
    "TokenExpiredError",
    "TokenMissingError",
    "AuthorizationError",
    "NotFoundError",
    "ServiceError",
    "AddressNotFoundError",
    "ArchieClientError",
    "TokenRefreshError",
    "ConfigurationError",
    "InvalidServiceURL",
    "CapabilityError",
    "LayerCapabilityError",
    "ServiceCapabilityError",
    "InvalidParameterError",
    "RejectedAddressError",
    "MissingGeometryError",
    # models
    "QueryResult",
    "FieldsResult",
    "ApplyEditsResult",
    "EditResultItem",
    "EditKind",
    "EditStatus",
    "ExtentResult",
    "DistanceUnit",
    "SpatialRel",
    "StatisticTuple",
    "StatisticType",
    "StatisticsResult",
    # services
    "BaseService",
    "BaseLayer",
    "FeatureService",
    "MapService",
    "FeatureLayer",
    "MapLayer",
]
