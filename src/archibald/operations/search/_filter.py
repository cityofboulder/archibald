"""SearchQueryFilter: what a portal item search looks for."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import ClassVar

from archibald.exceptions import InvalidParameterError
from archibald.serializers._date_literals import matches_literal_format


@dataclass(frozen=True, kw_only=True)
class SearchQueryFilter:
    """What a portal item search looks for, validated before any request.

    An item must match every attribute given; several values in one attribute
    mean any of them. None leaves an attribute out. Construction turns each
    text attribute into a tuple and each date into a datetime with a time zone.

    Attributes:
        text: Words to find anywhere in an item. All words in a value must
            match, in any order.
        title: Words to find in the title, read like *text*.
        tags: Tags to match.
        owner: Owner usernames.
        types: Item types, e.g. ``"Feature Service"``.
        group_ids: Ids of groups the item is shared with. ``SearchOperation``
            checks their format.
        exclude: Words that leave an item out, read like *text*.
        exclude_tags: Tags that leave an item out.
        created_after: Earliest creation date, included. A ``date`` or
            ``"YYYY-MM-DD"`` is midnight UTC; a ``datetime`` needs a time
            zone.
        created_before: Latest creation date, not included.
        modified_after: Earliest modification date, included.
        modified_before: Latest modification date, not included.
        outside_org: Match everything the portal can see, not only its own
            organization's items. Requires another attribute.
    """

    _EPOCH: ClassVar[datetime] = datetime(1970, 1, 1, tzinfo=UTC)
    # 9999-12-31. ESRI's ``*`` doesn't work as the end of a range.
    _MAX_EPOCH_MS: ClassVar[int] = 253402300799000

    text: str | Sequence[str] | None = None
    title: str | Sequence[str] | None = None
    tags: str | Sequence[str] | None = None
    owner: str | Sequence[str] | None = None
    types: str | Sequence[str] | None = None
    group_ids: str | Sequence[str] | None = None
    exclude: str | Sequence[str] | None = None
    exclude_tags: str | Sequence[str] | None = None
    created_after: str | date | None = None
    created_before: str | date | None = None
    modified_after: str | date | None = None
    modified_before: str | date | None = None
    outside_org: bool = False

    def __post_init__(self) -> None:
        """Normalize and validate every attribute, then check them together.

        Raises:
            InvalidParameterError: If a sequence is empty.
            InvalidParameterError: If a text value has no letter or digit.
            InvalidParameterError: If a date string isn't ``YYYY-MM-DD``.
            InvalidParameterError: If a ``datetime`` has no time zone.
            InvalidParameterError: If an "after" isn't earlier than its
                "before".
            InvalidParameterError: If *outside_org* is the only attribute
                given.
        """
        for name in (
            "text",
            "title",
            "tags",
            "owner",
            "types",
            "group_ids",
            "exclude",
            "exclude_tags",
        ):
            values = self._resolve_values(name, getattr(self, name))
            object.__setattr__(self, name, values)

        for field in ("created", "modified"):
            after, before = (
                self._resolve_date(name, getattr(self, name))
                for name in (f"{field}_after", f"{field}_before")
            )
            self._check_date_range(field, after, before)
            object.__setattr__(self, f"{field}_after", after)
            object.__setattr__(self, f"{field}_before", before)

        if self.outside_org and not self.build():
            raise InvalidParameterError(
                "outside_org=True needs something to search for: pass text or "
                "another search argument."
            )

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def build(self) -> str:
        """Return the search string for ESRI's ``q`` parameter.

        Every value is quoted, so none can add to or break the search syntax.
        The organization limit isn't included: it needs the portal's
        organization id.

        Returns:
            The search string; ``""`` when there is nothing to search for.
        """
        clauses = [
            self._build_words_clause("", self.text),
            self._build_words_clause("title:", self.title),
            self._build_values_clause("tags:", self.tags),
            self._build_values_clause("owner:", self.owner),
            self._build_values_clause("type:", self.types),
            self._build_values_clause("group:", self.group_ids),
            self._build_words_clause("NOT ", self.exclude),
            self._build_values_clause("NOT tags:", self.exclude_tags),
            self._build_date_clause("created"),
            self._build_date_clause("modified"),
        ]
        return " AND ".join(clause for clause in clauses if clause)

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _build_date_clause(self, field: str) -> str:
        """Return the range clause for *field*'s dates; ``""`` when both are None.

        ESRI's ranges include both ends, so the range stops 1 ms short of
        *before*.
        """
        after: datetime | None = getattr(self, f"{field}_after")
        before: datetime | None = getattr(self, f"{field}_before")
        if after is None and before is None:
            return ""
        start = 0 if after is None else self._to_epoch_ms(after)
        end = self._MAX_EPOCH_MS if before is None else self._to_epoch_ms(before) - 1
        return f"{field}:[{start} TO {end}]"

    def _build_values_clause(self, prefix: str, values: Sequence[str] | None) -> str:
        """Return a clause matching any of *values* whole; ``""`` for None."""
        if values is None:
            return ""
        return f"{prefix}({' OR '.join(self._quote(value) for value in values)})"

    def _build_words_clause(self, prefix: str, values: Sequence[str] | None) -> str:
        """Return a clause matching all the words of any of *values*; ``""`` for None.

        Words with no letter or digit are dropped: ESRI matches them to nothing
        or to everything.
        """
        if values is None:
            return ""
        groups = [
            " ".join(
                self._quote(word)
                for word in value.split()
                if self._has_alphanumeric(word)
            )
            for value in values
        ]
        return f"{prefix}({' OR '.join(f'({group})' for group in groups)})"

    @staticmethod
    def _check_date_range(
        field: str, after: datetime | None, before: datetime | None
    ) -> None:
        """Check that *field*'s "after" is earlier than its "before".

        Raises:
            InvalidParameterError: If both are given and it isn't.
        """
        if after is not None and before is not None and after >= before:
            raise InvalidParameterError(
                f"{field}_after ({after}) must be earlier than {field}_before ({before})."
            )

    @staticmethod
    def _has_alphanumeric(value: str) -> bool:
        """Return whether *value* contains a letter or digit."""
        return any(character.isalnum() for character in value)

    @staticmethod
    def _quote(value: str) -> str:
        """Return *value* as a quoted search term, escaping ``\\`` and ``"``."""
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'

    @staticmethod
    def _resolve_date(argument: str, value: str | date | None) -> datetime | None:
        """Return *value* as a datetime with a time zone; None for None.

        A date or ``YYYY-MM-DD`` string is midnight UTC.

        Raises:
            InvalidParameterError: If *value* is a string that isn't a
                ``YYYY-MM-DD`` date, or a ``datetime`` with no time zone.
        """
        if value is None:
            return None
        if isinstance(value, str):
            if not matches_literal_format(value, "esriFieldTypeDate", "DATE"):
                raise InvalidParameterError(
                    f"Invalid {argument} value {value!r}: expected 'YYYY-MM-DD'. For a "
                    "time of day, pass a datetime with a time zone."
                )
            value = date.fromisoformat(value)
        if not isinstance(value, datetime):
            return datetime.combine(value, time(), tzinfo=UTC)
        if value.utcoffset() is None:
            raise InvalidParameterError(
                f"{argument} has no time zone: {value!r}. Add one, e.g. tzinfo=UTC."
            )
        return value

    def _resolve_values(
        self, argument: str, values: str | Sequence[str] | None
    ) -> tuple[str, ...] | None:
        """Return *values* as a tuple of searchable strings; None for None.

        Raises:
            InvalidParameterError: If *values* is empty, or a value has no letter
                or digit.
        """
        if values is None:
            return None
        resolved = (values,) if isinstance(values, str) else tuple(values)
        if not resolved:
            raise InvalidParameterError(
                f"{argument} is empty: pass at least one value, or None to leave it out."
            )
        for value in resolved:
            if not self._has_alphanumeric(value):
                raise InvalidParameterError(
                    f"Invalid {argument} value {value!r}: expected at least one "
                    "letter or digit."
                )
        return resolved

    def _to_epoch_ms(self, value: datetime) -> int:
        """Return *value* in epoch milliseconds, rounded up to a whole one."""
        return -((self._EPOCH - value) // timedelta(milliseconds=1))
