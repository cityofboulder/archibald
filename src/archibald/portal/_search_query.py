"""Build a portal item search's ``q`` string from keyword arguments."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta

from archibald.exceptions import InvalidParameterError
from archibald.serializers._date_literals import matches_literal_format

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# 9999-12-31 in epoch ms. ESRI's ``*`` doesn't work as the end of a range.
MAX_EPOCH_MS = 253402300799000


def build_search_query(
    text: str | Sequence[str] | None = None,
    *,
    title: str | Sequence[str] | None = None,
    tags: str | Sequence[str] | None = None,
    owner: str | Sequence[str] | None = None,
    types: str | Sequence[str] | None = None,
    exclude: str | Sequence[str] | None = None,
    exclude_tags: str | Sequence[str] | None = None,
    created_after: str | date | None = None,
    created_before: str | date | None = None,
    modified_after: str | date | None = None,
    modified_before: str | date | None = None,
) -> str:
    """Return the search string for the given arguments.

    Every value is quoted, so none can add to or break the search syntax.
    An item must match every argument given; several values in one argument
    mean any of them.

    Args:
        text: Words to find anywhere in an item. All words in a value must
            match, in any order.
        title: Words to find in the title, read like *text*.
        exclude: Words that leave an item out, read like *text*.
        tags: Tags to match.
        exclude_tags: Tags that leave an item out.
        owner: Owner usernames.
        types: Item types, e.g. ``"Feature Service"``.
        created_after: Earliest creation date, included. A ``date`` or
            ``"YYYY-MM-DD"`` is midnight UTC; a ``datetime`` needs a time
            zone.
        created_before: Latest creation date, not included.
        modified_after: Earliest modification date, included.
        modified_before: Latest modification date, not included.

    Returns:
        The search string; ``""`` when every argument is None.

    Raises:
        InvalidParameterError: If a value has no letter or digit, a sequence
            is empty, a date string isn't ``YYYY-MM-DD``, a ``datetime`` has
            no time zone, or an "after" isn't earlier than its "before".
    """
    clauses = [
        _build_words_clause("", "text", text),
        _build_words_clause("title:", "title", title),
        _build_words_clause("NOT ", "exclude", exclude),
        _build_values_clause("tags:", "tags", tags),
        _build_values_clause("NOT tags:", "exclude_tags", exclude_tags),
        _build_values_clause("owner:", "owner", owner),
        _build_values_clause("type:", "types", types),
        _build_date_clause("created", created_after, created_before),
        _build_date_clause("modified", modified_after, modified_before),
    ]
    return " AND ".join(clause for clause in clauses if clause)


def _build_date_clause(
    field: str, after: str | date | None, before: str | date | None
) -> str:
    """Return *field*'s range clause; ``""`` when both dates are None.

    Raises:
        InvalidParameterError: If a date string isn't ``YYYY-MM-DD``, a
            ``datetime`` has no time zone, or *after* isn't earlier than
            *before*.
    """
    if after is None and before is None:
        return ""
    start = 0 if after is None else _to_epoch_ms(f"{field}_after", after)
    end = (
        MAX_EPOCH_MS if before is None else _to_epoch_ms(f"{field}_before", before) - 1
    )
    if after is not None and before is not None and start > end:
        raise InvalidParameterError(
            f"{field}_after ({after}) must be earlier than {field}_before ({before})."
        )
    return f"{field}:[{start} TO {end}]"


def _build_values_clause(
    prefix: str, argument: str, values: str | Sequence[str] | None
) -> str:
    """Return a clause matching any of *values* whole; ``""`` for None.

    Raises:
        InvalidParameterError: If *values* is empty or a value is blank.
    """
    if values is None:
        return ""
    terms = [_quote(value) for value in _resolve_values(argument, values)]
    return f"{prefix}({' OR '.join(terms)})"


def _build_words_clause(
    prefix: str, argument: str, values: str | Sequence[str] | None
) -> str:
    """Return a clause matching all the words of any of *values*; ``""`` for None.

    Words with no letter or digit are dropped: ESRI matches them to nothing
    or to everything.

    Raises:
        InvalidParameterError: If *values* is empty or a value is blank.
    """
    if values is None:
        return ""
    groups = [
        " ".join(_quote(word) for word in value.split() if _has_alphanumeric(word))
        for value in _resolve_values(argument, values)
    ]
    return f"{prefix}({' OR '.join(f'({group})' for group in groups)})"


def _has_alphanumeric(value: str) -> bool:
    """Return whether *value* contains a letter or digit."""
    return any(character.isalnum() for character in value)


def _quote(value: str) -> str:
    """Return *value* as a quoted search term, escaping ``\\`` and ``"``."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _resolve_values(argument: str, values: str | Sequence[str]) -> tuple[str, ...]:
    """Return *values* as a tuple of searchable strings.

    Raises:
        InvalidParameterError: If *values* is empty, or a value has no letter
            or digit.
    """
    resolved = (values,) if isinstance(values, str) else tuple(values)
    if not resolved:
        raise InvalidParameterError(
            f"{argument} is empty: pass at least one value, or None to leave it out."
        )
    for value in resolved:
        if not _has_alphanumeric(value):
            raise InvalidParameterError(
                f"Invalid {argument} value {value!r}: expected at least one "
                "letter or digit."
            )
    return resolved


def _to_epoch_ms(argument: str, value: str | date) -> int:
    """Return *value* in epoch milliseconds, rounded up to a whole one.

    Raises:
        InvalidParameterError: If *value* is a string that isn't a
            ``YYYY-MM-DD`` date, or a ``datetime`` with no time zone.
    """
    if isinstance(value, str):
        if not matches_literal_format(value, "esriFieldTypeDate", "DATE"):
            raise InvalidParameterError(
                f"Invalid {argument} value {value!r}: expected 'YYYY-MM-DD'. For a "
                "time of day, pass a datetime with a time zone."
            )
        value = date.fromisoformat(value)
    if not isinstance(value, datetime):
        value = datetime.combine(value, time(), tzinfo=UTC)
    elif value.utcoffset() is None:
        raise InvalidParameterError(
            f"{argument} has no time zone: {value!r}. Add one, e.g. tzinfo=UTC."
        )
    return -((EPOCH - value) // timedelta(milliseconds=1))
