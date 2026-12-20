"""EditFieldsInfo: a layer's editor-tracking fields."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import tzinfo
from typing import Self

from archibald.serializers._time_zones import layer_zone


@dataclass(frozen=True)
class EditFieldsInfo:
    """A layer's editor-tracking fields, from ``editFieldsInfo`` in its metadata.

    Attributes:
        creation_date_field: The field holding when a feature was created;
            None when not tracked.
        creator_field: The field holding who created a feature; None when not
            tracked.
        edit_date_field: The field holding when a feature was last edited;
            None when not tracked.
        editor_field: The field holding who last edited a feature; None when
            not tracked.
        time_zone: The zone the two date fields are stored in: from
            ``editFieldsInfo.dateFieldsTimeReference``, else the layer's
            ``dateFieldsTimeReference``; None when the zone is unknown.
    """

    creation_date_field: str | None
    creator_field: str | None
    edit_date_field: str | None
    editor_field: str | None
    time_zone: tzinfo | None

    @classmethod
    def from_metadata(cls, metadata: dict) -> Self | None:
        """Build the editor-tracking fields from layer metadata.

        Args:
            metadata: The layer's metadata JSON.

        Returns:
            The parsed editor-tracking fields, or None when the layer has no
            ``editFieldsInfo`` (editor tracking is off).
        """
        info = metadata.get("editFieldsInfo")
        if not info:
            return None
        reference = info.get("dateFieldsTimeReference") or metadata.get(
            "dateFieldsTimeReference"
        )
        return cls(
            creation_date_field=info.get("creationDateField"),
            creator_field=info.get("creatorField"),
            edit_date_field=info.get("editDateField"),
            editor_field=info.get("editorField"),
            time_zone=layer_zone(metadata, reference),
        )
