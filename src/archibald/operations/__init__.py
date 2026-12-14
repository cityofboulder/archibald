"""Operations on ESRI REST endpoints: layer queries and edits, portal search."""

from archibald.operations.attachments import (
    AddAttachmentsOperation,
    BaseAttachmentUploadOperation,
    DeleteAttachmentsOperation,
    UpdateAttachmentsOperation,
)
from archibald.operations.apply_edits import ApplyEditsOperation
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
    "QueryCountOperation",
    "QueryDistinctOperation",
    "QueryExtentOperation",
    "QueryIdsOperation",
    "QueryOperation",
    "QueryStatisticsOperation",
    "QueryAttachmentsOperation",
    "SearchOperation",
]
