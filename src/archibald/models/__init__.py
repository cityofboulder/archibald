"""Data models returned by operations."""

from archibald.models.address_candidate import AddressCandidate
from archibald.models.apply_edits_result import ApplyEditsResult
from archibald.models.attachments_query_result import AttachmentsQueryResult
from archibald.models.attachments_result import AttachmentsResult
from archibald.models.candidates_result import CandidatesResult
from archibald.models.capabilities import (
    AttachmentCapabilities,
    EditCapabilities,
    GeocodeCapabilities,
    QueryCapabilities,
)
from archibald.models.directory_listing import DirectoryListing
from archibald.models.edit_fields_info import EditFieldsInfo
from archibald.models.edit_result_item import EditKind, EditResultItem, EditStatus
from archibald.models.extent_result import ExtentResult
from archibald.models.fields_result import FieldsResult
from archibald.models.geocode_result import GeocodeResult
from archibald.models.geocode_result_item import GeocodeResultItem
from archibald.models.group_info import GroupInfo
from archibald.models.item_info import ItemInfo
from archibald.models._literals import (
    DistanceUnit,
    GeocodeStatus,
    GroupRole,
    LocationType,
    LocatorFeatureType,
    PreferredLabel,
    ReverseGeocodeStatus,
    ScreenRule,
    SpatialRel,
    StatisticType,
)
from archibald.models.locator_info import LocatorInfo
from archibald.models.locators_result import LocatorsResult
from archibald.models.query_result import QueryResult
from archibald.models.reverse_geocode_item import ReverseGeocodeItem
from archibald.models.reverse_geocode_result import ReverseGeocodeResult
from archibald.models.search_result import SearchResult
from archibald.models.server_info import ServerInfo
from archibald.models.service_info import ServiceInfo
from archibald.models.statistics import StatisticTuple
from archibald.models.statistics_result import StatisticsResult
from archibald.models.suggest_result import SuggestResult
from archibald.models.suggestion import Suggestion

__all__ = [
    "AddressCandidate",
    "AttachmentCapabilities",
    "AttachmentsQueryResult",
    "AttachmentsResult",
    "ApplyEditsResult",
    "CandidatesResult",
    "DirectoryListing",
    "DistanceUnit",
    "EditCapabilities",
    "EditFieldsInfo",
    "EditKind",
    "EditResultItem",
    "EditStatus",
    "ExtentResult",
    "FieldsResult",
    "GeocodeCapabilities",
    "GeocodeResult",
    "GeocodeResultItem",
    "GeocodeStatus",
    "GroupInfo",
    "GroupRole",
    "ItemInfo",
    "LocationType",
    "LocatorFeatureType",
    "LocatorInfo",
    "LocatorsResult",
    "PreferredLabel",
    "QueryCapabilities",
    "QueryResult",
    "ReverseGeocodeItem",
    "ReverseGeocodeResult",
    "ReverseGeocodeStatus",
    "ScreenRule",
    "SearchResult",
    "ServerInfo",
    "ServiceInfo",
    "SpatialRel",
    "StatisticTuple",
    "StatisticType",
    "StatisticsResult",
    "Suggestion",
    "SuggestResult",
]
