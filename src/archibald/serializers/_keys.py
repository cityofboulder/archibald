"""Upsert and sync keys and hashes: convert them to comparable values and find the ones that can't match."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from archibald.models.fields_result import FieldsResult
from archibald.serializers._coercions import PANDAS_TO_ESRI, CoercionIssue
from archibald.serializers._temporal import round_epoch_ms


@dataclass(frozen=True)
class _KeyProblem:
    """Rows whose key can't match, and why.

    Attributes:
        label: The key field's name, or the key fields' list for duplicates.
        mask: Boolean Series on the keys' index, True for the affected rows.
        count: How many values have the problem; for duplicates, how many
            distinct keys repeat.
        reason: What is wrong, e.g. "value(s) are null".
        examples: Offending values or keys; only the first 5 are shown.
    """

    label: str
    mask: pd.Series
    count: int
    reason: str
    examples: list

    def __str__(self) -> str:
        """Render the problem as one line: label, count, reason, examples."""
        shown = f" Examples: {self.examples[:5]}" if self.examples else ""
        return f"{self.label}: {self.count} {self.reason}.{shown}"


def canonicalize_hashes(source: pd.Series, field: dict) -> tuple[pd.Series, list[str]]:
    """Convert hash values to comparable values, and describe the ones that can't match.

    The column goes through its field's write coercer, so a hash compares
    as the write stores it. A hash can't match when the coercer truncated
    it: the layer would store it cut short, and it would never equal the
    row's hash again. Nulls are allowed. Never raises.

    Args:
        source: The hash column.
        field: The hash field's definition, a String field.

    Returns:
        The converted hashes on source's index, None for nulls, and one line
        per problem giving its count and up to 5 examples; no lines when
        every hash can match.
    """
    values, issues = PANDAS_TO_ESRI[field["type"]](source, field)
    problems = [
        _KeyProblem(
            repr(field["name"]),
            issue.mask,
            int(issue.mask.sum()),
            f"value(s) are longer than the field's {field.get('length')} UTF-8 bytes",
            source.loc[issue.mask].unique().tolist(),
        )
        for issue in issues
        if issue.kind == "truncated"
    ]
    return values, [str(problem) for problem in problems]


def canonicalize_keys(
    df: pd.DataFrame, fields: FieldsResult
) -> tuple[pd.DataFrame, list[str]]:
    """Convert key columns to comparable values, and describe the keys that can't match.

    Each column goes through its field's write coercer, so keys written
    differently (a datetime and epoch ms, ``abcd`` and ``{ABCD}``) become
    equal. Then Date keys round to the second, as the server stores them,
    unless the field has ``"precision": 1``.

    A key can't match when it is null, when its coercer couldn't convert it,
    dropped a fractional part, truncated it or had to guess a Date string's
    format, or when two rows share it once converted. Naive datetimes are
    allowed: the lookup and the write both read them as UTC. Never raises:
    the caller decides what the problems mean.

    Args:
        df: The key columns, every one a field of a type ``Layer._resolve_keys``
            accepts.
        fields: The layer's field definitions.

    Returns:
        The converted keys on df's index, None for nulls, and one line per
        problem giving its count and up to 5 examples, per key field,
        duplicates last; no lines when every key can match.
    """
    field_defs = {f["name"]: f for f in fields.fields}
    converted: dict[str, pd.Series] = {}
    problems: list[_KeyProblem] = []
    for name in df.columns:
        source = df.loc[:, name]
        converted[name], issues = _canonicalize_column(source, field_defs[name])
        problems.extend(_column_problems(source, field_defs[name], issues))

    keys = pd.DataFrame(converted, index=df.index)
    duplicates = _duplicate_problem(keys, problems)
    if duplicates is not None:
        problems.append(duplicates)
    return keys, [str(problem) for problem in problems]


def key_where_clause(keys: pd.DataFrame, fields: FieldsResult) -> str:
    """Build a where clause that returns every feature whose key could equal one of keys.

    One predicate per key column, AND-ed, so a composite key can also return
    features that match on each field but not on the whole key; the caller
    matches the fetched features exactly. Date keys become ranges 14 hours
    either side of their UTC time, since the server reads literals in a time
    zone the lookup doesn't know, with overlapping ranges merged. Every other
    key goes in an ``IN`` list.

    Args:
        keys: Converted keys from ``canonicalize_keys``, without nulls.
        fields: The layer's field definitions.

    Returns:
        The where clause.
    """
    types = fields.field_type_map
    predicates = []
    for name in keys.columns:
        values = keys[name].unique().tolist()
        if types[name] == "esriFieldTypeDate":
            predicates.append(_date_ranges(name, values))
        else:
            literals = ", ".join(_literal(value, types[name]) for value in values)
            predicates.append(f"{name} IN ({literals})")
    return " AND ".join(predicates)


def _canonicalize_column(
    source: pd.Series, field: dict
) -> tuple[pd.Series, list[CoercionIssue]]:
    """Convert one key column with its write coercer, then round Date keys as the server stores them.

    Returns:
        Object-dtype values with None for nulls, and the coercer's issues.
    """
    esri_type = field["type"]
    values, issues = PANDAS_TO_ESRI[esri_type](source, field)
    if esri_type == "esriFieldTypeDate" and field.get("precision") != 1:
        values = round_epoch_ms(values)
    return values.astype(object).where(values.notna(), None), issues


def _column_problems(
    source: pd.Series, field: dict, issues: list[CoercionIssue]
) -> list[_KeyProblem]:
    """List one key column's nulls and the coercer issues that stop a key matching.

    Naive datetimes (``naive`` issues) are not problems.
    """
    reasons = {
        "unparseable": "value(s) can't be converted to {type}",
        "fractional": "value(s) have a fractional part",
        "truncated": "value(s) are longer than the field's {length} UTF-8 bytes",
        "non_iso": "value(s) aren't ISO 8601 (convert them first, e.g. with pd.to_datetime)",
    }
    label = repr(field["name"])
    problems = []
    nulls = source.isna()
    if nulls.any():
        problems.append(
            _KeyProblem(label, nulls, int(nulls.sum()), "value(s) are null", [])
        )
    for issue in issues:
        if issue.kind not in reasons:
            continue
        reason = reasons[issue.kind].format(
            type=field["type"].removeprefix("esriFieldType"),
            length=field.get("length"),
        )
        examples = source.loc[issue.mask].unique().tolist()
        count = int(issue.mask.sum())
        problems.append(_KeyProblem(label, issue.mask, count, reason, examples))
    return problems


def _duplicate_problem(
    keys: pd.DataFrame, problems: list[_KeyProblem]
) -> _KeyProblem | None:
    """Find rows that share a converted key with another row.

    Rows that already have a problem are left out: two nulls, or two values
    that couldn't be converted, would otherwise be reported again as
    duplicates of each other.

    Returns:
        The duplicates as one problem, counting the distinct keys that repeat
        and showing up to 5 of them, or None when every key is unique.
    """
    already_reported = pd.Series(False, index=keys.index)
    for problem in problems:
        already_reported |= problem.mask
    dupes = keys.duplicated(keep=False) & ~already_reported
    if not dupes.any():
        return None
    shared = keys[dupes].drop_duplicates()
    examples = [tuple(row) for row in shared.head(5).to_numpy().tolist()]
    reason = "key(s) are duplicated"
    return _KeyProblem(str(list(keys.columns)), dupes, len(shared), reason, examples)


def _date_ranges(name: str, epoch_ms: list[int]) -> str:
    """Render Date keys as merged ranges 14 hours either side, ends on whole seconds.

    The server reads TIMESTAMP literals in the layer's time zone, which the
    lookup doesn't know, so an exact UTC literal can miss the feature; no
    zone is more than 14 hours from UTC, so the range always covers it.
    Overlapping ranges are merged, since AGOL rejects a clause with too many.
    The start is floored and the end ceiled, so a key with milliseconds
    stays inside its range and the literals carry whole seconds.
    """

    def timestamp(ms: int) -> str:
        """Render epoch ms as a TIMESTAMP literal in UTC wall time."""
        return pd.Timestamp(ms, unit="ms").strftime("TIMESTAMP '%Y-%m-%d %H:%M:%S'")

    margin = 14 * 3_600_000
    ranges: list[list[int]] = []
    for ms in sorted(int(value) for value in epoch_ms):
        start = (ms - margin) // 1000 * 1000
        end = -(-(ms + margin) // 1000) * 1000
        if ranges and start <= ranges[-1][1]:
            ranges[-1][1] = end
        else:
            ranges.append([start, end])
    clauses = [
        f"{name} BETWEEN {timestamp(start)} AND {timestamp(end)}"
        for start, end in ranges
    ]
    return clauses[0] if len(clauses) == 1 else f"({' OR '.join(clauses)})"


def _literal(value: object, esri_type: str) -> str:
    """Render one converted key of a non-Date type as a SQL literal."""
    if esri_type == "esriFieldTypeDateOnly":
        return f"DATE '{value}'"
    if esri_type in (
        "esriFieldTypeString",
        "esriFieldTypeGUID",
        "esriFieldTypeGlobalID",
    ):
        return "'" + str(value).replace("'", "''") + "'"
    return str(value)
