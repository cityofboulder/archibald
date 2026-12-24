"""Operations on ESRI REST endpoints: layer queries and edits, portal items and
search, server directories, locators.
"""

from archibald.operations.attachments import (
    AddAttachmentsOperation,
    BaseAttachmentUploadOperation,
    DeleteAttachmentsOperation,
    UpdateAttachmentsOperation,
)
from archibald.operations.apply_edits import ApplyEditsOperation
from archibald.operations.directory import DirectoryOperation
from archibald.operations.geocode import CandidatesOperation, SuggestOperation
from archibald.operations.items import (
    BaseItemOperation,
    ItemGroupsOperation,
    ItemOperation,
)
from archibald.operations.query import (
    QueryCountOperation,
    QueryDistinctOperation,
    QueryExtentOperation,
    QueryIdsOperation,
    QueryOperation,
    QueryStatisticsOperation,
)
from archibald.operations.query_attachments import QueryAttachmentsOperation
from archibald.operations.search import SearchOperation

__all__ = [
    "AddAttachmentsOperation",
    "BaseAttachmentUploadOperation",
    "DeleteAttachmentsOperation",
    "UpdateAttachmentsOperation",
    "ApplyEditsOperation",
    "DirectoryOperation",
    "BaseItemOperation",
    "ItemGroupsOperation",
    "ItemOperation",
    "CandidatesOperation",
    "QueryCountOperation",
    "QueryDistinctOperation",
    "QueryExtentOperation",
    "QueryIdsOperation",
    "QueryOperation",
    "QueryStatisticsOperation",
    "QueryAttachmentsOperation",
    "SearchOperation",
    "SuggestOperation",
]
