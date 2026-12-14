"""GroupInfo: a portal group's details."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self

from archibald.exceptions import ServiceError
from archibald.models._literals import GroupRole
from archibald.serializers._html import strip_html


@dataclass(frozen=True)
class GroupInfo:
    """A portal group that an item is shared with.

    Attributes:
        id: The 32-character group id.
        title: The group's title, as shown in the portal.
        owner: The owner's username.
        access: ``"private"``, ``"org"`` or ``"public"``: who can see the
            group, not its items.
        snippet: The group's summary, with any HTML converted to plain text;
            None when unset.
        tags: The group's tags, without empty ones.
        caller_role: The caller's role in the group: ``"admin"``,
            ``"member"``, or ``"other"`` for a group they can see but aren't
            in. Always ``"other"`` for an anonymous caller.
    """

    id: str
    title: str
    owner: str
    access: str
    snippet: str | None
    tags: tuple[str, ...]
    caller_role: GroupRole

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, body: dict, *, caller_role: GroupRole) -> Self:
        """Parse one group from the JSON of ``content/items/{id}/groups``.

        Args:
            body: The group's JSON.
            caller_role: The response key the group was listed under.

        Raises:
            ServiceError: If the JSON lacks a required key (code ``-1``; the
                JSON is in ``raw_response``).
        """
        missing = sorted({"id", "title", "owner", "access"} - body.keys())
        if missing:
            raise ServiceError(
                code=-1,
                message=f"Group JSON is missing required keys {missing}.",
                raw_response=body,
            )
        return cls(
            id=body["id"],
            title=body["title"],
            owner=body["owner"],
            access=body["access"],
            snippet=strip_html(body.get("snippet")),
            tags=tuple(tag for tag in body.get("tags") or () if tag),
            caller_role=caller_role,
        )
