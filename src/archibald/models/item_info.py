"""ItemInfo: a portal item's details."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Self

from archibald.exceptions import ServiceError
from archibald.models.group_info import GroupInfo
from archibald.serializers._html import strip_html


@dataclass(frozen=True)
class ItemInfo:
    """A portal item: a service, web map, file or any other item type.

    Text fields that portals store as HTML (``snippet``, ``description``,
    ``access_information``, ``license_info``) are converted to plain text.
    Unset text, whether the portal sends ``null`` or ``""``, is None.

    Attributes:
        id: The 32-character item id.
        title: The item's title, as shown in the portal.
        type: The portal item type (``"Feature Service"``, ``"Web Map"``,
            ...). It doesn't always match the service type in ``url``: many
            ``"Feature Service"`` items point at a ``MapServer``.
        type_keywords: The item's type keywords.
        url: The URL the item points at; None for items without one.
        owner: The owner's username.
        access: ``"private"``, ``"shared"``, ``"org"`` or ``"public"``.
        snippet: The item's summary.
        description: The item's description.
        tags: The item's tags, without empty ones.
        access_information: The item's credits (attribution).
        license_info: The item's terms of use.
        classification: The raw classification JSON, or None.
        score_completeness: The portal's 0-100 metadata completeness score.
        categories: Category paths such as ``"/Categories/Environment"``.
        created: When the item was created (UTC).
        modified: When the item was last modified (UTC).
        groups: The groups the item is shared with, as ``Portal.item_groups()``
            returns them. None unless requested with ``fetch_groups=True``;
            empty if the caller can see none.
    """

    id: str
    title: str
    type: str
    type_keywords: tuple[str, ...]
    url: str | None
    owner: str
    access: str
    snippet: str | None
    description: str | None
    tags: tuple[str, ...]
    access_information: str | None
    license_info: str | None
    classification: dict | None
    score_completeness: int | None
    categories: tuple[str, ...]
    created: datetime
    modified: datetime
    groups: tuple[GroupInfo, ...] | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def is_layer(self) -> bool:
        """Whether the item points at one layer rather than a whole service.

        True when ``url`` ends in a layer id (``.../MapServer/3``): open the
        item with ``Layer.from_item()``. False for services, which open with
        ``Service.from_item()``, and for every other kind of item (web maps,
        files). ``type`` doesn't tell a layer from a service.
        """
        return self.url is not None and bool(
            re.fullmatch(
                r"[^?#]*/(Feature|Map)Server/[0-9]+/?([?#].*)?",
                self.url,
                re.IGNORECASE,
            )
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, body: dict) -> Self:
        """Parse the JSON of ``content/items/{id}``.

        Raises:
            ServiceError: If the JSON lacks a required key (code ``-1``; the
                JSON is in ``raw_response``).
        """
        required = {"id", "title", "type", "owner", "access", "created", "modified"}
        missing = sorted(required - body.keys())
        if missing:
            raise ServiceError(
                code=-1,
                message=f"Item JSON is missing required keys {missing}.",
                raw_response=body,
            )
        return cls(
            id=body["id"],
            title=body["title"],
            type=body["type"],
            type_keywords=tuple(body.get("typeKeywords") or ()),
            url=body.get("url") or None,
            owner=body["owner"],
            access=body["access"],
            snippet=strip_html(body.get("snippet")),
            description=strip_html(body.get("description")),
            tags=tuple(tag for tag in body.get("tags") or () if tag),
            access_information=strip_html(body.get("accessInformation")),
            license_info=strip_html(body.get("licenseInfo")),
            classification=body.get("classification"),
            score_completeness=body.get("scoreCompleteness"),
            categories=tuple(body.get("categories") or ()),
            created=cls._from_epoch_ms(body["created"]),
            modified=cls._from_epoch_ms(body["modified"]),
        )

    @staticmethod
    def _from_epoch_ms(value: int) -> datetime:
        """Convert ESRI epoch milliseconds to a UTC datetime."""
        return datetime.fromtimestamp(value / 1000, tz=UTC)
