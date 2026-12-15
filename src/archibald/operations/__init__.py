"""Operations on ESRI REST endpoints: layer queries and edits, portal items and
search, and server details.
"""

from archibald.operations.attachments import (
    AddAttachmentsOperation,
    BaseAttachmentUploadOperation,
    DeleteAttachmentsOperation,
    UpdateAttachmentsOperation,
)
from archibald.operations.apply_edits import ApplyEditsOperation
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
from archibald.operations.server_info import ServerInfoOperation

__all__ = [
    "AddAttachmentsOperation",
    "BaseAttachmentUploadOperation",
    "DeleteAttachmentsOperation",
    "UpdateAttachmentsOperation",
    "ApplyEditsOperation",
    "BaseItemOperation",
    "ItemGroupsOperation",
    "ItemOperation",
    "QueryCountOperation",
    "QueryDistinctOperation",
    "QueryExtentOperation",
    "QueryIdsOperation",
    "QueryOperation",
    "QueryStatisticsOperation",
    "QueryAttachmentsOperation",
    "SearchOperation",
    "ServerInfoOperation",
]
