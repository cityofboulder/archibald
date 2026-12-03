"""Per-ESRI-type keyword/format rules for DATE/TIMESTAMP/TIME literals in WHERE clauses."""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError

if TYPE_CHECKING:
    from archibald.models import FieldsResult

_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"
_TIME_RE = r"^\d{2}:\d{2}:\d{2}$"
_TIMESTAMP_RE = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"
_TIMESTAMP_OFFSET_RE = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{2}:\d{2}$"

ESRI_DATE_TYPE_KEYWORDS: dict[str, dict[str, tuple[str, str, str]]] = {
    "esriFieldTypeDate": {
        "DATE": (_DATE_RE, "%Y-%m-%d", "DATE 'YYYY-MM-DD'"),
        "TIMESTAMP": (
            _TIMESTAMP_RE,
            "%Y-%m-%d %H:%M:%S",
            "TIMESTAMP 'YYYY-MM-DD HH:MM:SS'",
        ),
    },
    "esriFieldTypeDateOnly": {
        "DATE": (_DATE_RE, "%Y-%m-%d", "DATE 'YYYY-MM-DD'"),
    },
    "esriFieldTypeTimeOnly": {
        "TIME": (_TIME_RE, "%H:%M:%S", "TIME 'HH:MM:SS'"),
    },
    "esriFieldTypeTimestampOffset": {
        "TIMESTAMP": (
            _TIMESTAMP_OFFSET_RE,
            "%Y-%m-%d %H:%M:%S %z",
            "TIMESTAMP 'YYYY-MM-DD HH:MM:SS +HH:MM'",
        ),
    },
}


def matches_literal_format(value: str, esri_type: str, keyword: str) -> bool:
    """Check a literal's value against the shape and calendar rules for its keyword.

    The shape regex enforces exact zero-padded width (rejecting e.g.
    "2018-6-5"); ``datetime.strptime`` additionally rejects values that pass
    the shape regex but aren't real calendar dates/times (e.g. "2020-01-32",
    "2020-13-01"), since ``strptime`` alone is lenient about digit padding.

    Args:
        value: The literal's quoted value.
        esri_type: ``esriFieldType*`` name of the compared field.
        keyword: Upper-case literal keyword (``DATE``, ``TIME`` or
            ``TIMESTAMP``), valid for esri_type.

    Returns:
        True if value has the keyword's exact shape and is a real date/time.
    """
    value_re, strptime_fmt, _ = ESRI_DATE_TYPE_KEYWORDS[esri_type][keyword]
    if not re.match(value_re, value):
        return False
    try:
        datetime.strptime(value, strptime_fmt)
    except ValueError:
        return False
    return True


def validate_date_literals(where: str, fields: FieldsResult) -> None:
    """Validate the DATE/TIMESTAMP/TIME literals compared to date-typed fields.

    Scans where for comparisons, BETWEEN/NOT BETWEEN, and IN/NOT IN
    clauses against any field typed esriFieldTypeDate, esriFieldTypeDateOnly,
    esriFieldTypeTimeOnly, or esriFieldTypeTimestampOffset, and checks that
    each literal uses a keyword and value format valid for that field's type.

    This is a regex-based scan, not a full SQL parser: field names embedded
    inside unrelated string literals can false-positive, nested IN(...)
    sub-expressions aren't supported, and function-style literals like
    CURRENT_TIMESTAMP are not recognized.

    Args:
        where: WHERE clause to scan.
        fields: The layer's fields, used to find the date/time-typed ones.

    Raises:
        InvalidParameterError: If a date/time-typed field is compared to a
            bare string literal.
        InvalidParameterError: If a literal's keyword is not valid for its
            field's type.
        InvalidParameterError: If a literal's value does not match its
            keyword's format.
    """
    for esri_type in ESRI_DATE_TYPE_KEYWORDS:
        names = fields.filter(types=esri_type).names
        if names:
            _scan_where(where, names, esri_type)


def _scan_where(where: str, field_names: list[str], esri_type: str) -> None:
    """Validate every comparison, BETWEEN and IN literal against the given fields.

    Args:
        where: WHERE clause to scan.
        field_names: Names of the fields typed esri_type.
        esri_type: ``esriFieldType*`` name shared by field_names.

    Raises:
        InvalidParameterError: If any matched literal is invalid for
            esri_type; see ``_validate_literal``.
    """
    field_alt = "|".join(
        re.escape(n) for n in sorted(field_names, key=len, reverse=True)
    )
    literal = r"(?:(?P<kw>[A-Za-z]+)\s+)?'(?P<val>[^']*)'"

    simple_re = re.compile(
        rf"\b(?P<field>{field_alt})\b\s*(?:=|<>|!=|>=|<=|>|<)\s*{literal}"
    )
    between_re = re.compile(
        rf"\b(?P<field>{field_alt})\b\s+(?i:NOT\s+)?(?i:BETWEEN)\s+"
        rf"(?:(?P<kw1>[A-Za-z]+)\s+)?'(?P<val1>[^']*)'\s+(?i:AND)\s+"
        rf"(?:(?P<kw2>[A-Za-z]+)\s+)?'(?P<val2>[^']*)'"
    )
    in_re = re.compile(
        rf"\b(?P<field>{field_alt})\b\s+(?i:NOT\s+)?(?i:IN)\s*\(\s*(?P<list>[^)]*)\)"
    )
    literal_re = re.compile(literal)

    for match in simple_re.finditer(where):
        _validate_literal(match["field"], esri_type, match["kw"], match["val"])

    for match in between_re.finditer(where):
        _validate_literal(match["field"], esri_type, match["kw1"], match["val1"])
        _validate_literal(match["field"], esri_type, match["kw2"], match["val2"])

    for match in in_re.finditer(where):
        for lit in literal_re.finditer(match["list"]):
            _validate_literal(match["field"], esri_type, lit["kw"], lit["val"])


def _validate_literal(field: str, esri_type: str, kw: str | None, val: str) -> None:
    """Validate one literal extracted from a WHERE clause.

    Args:
        field: Name of the compared field.
        esri_type: ``esriFieldType*`` name of the field.
        kw: The literal's keyword, or None for a bare string literal.
        val: The literal's quoted value.

    Raises:
        InvalidParameterError: If kw is missing (a bare string literal).
        InvalidParameterError: If kw is not valid for esri_type.
        InvalidParameterError: If val does not match the format kw requires.
    """
    allowed = ESRI_DATE_TYPE_KEYWORDS[esri_type]
    examples = [example for _, _, example in allowed.values()]

    if kw is None:
        raise InvalidParameterError(
            f"Field '{field}' is date/time-typed ({esri_type}) and cannot be "
            f"compared to a bare string literal '{val}'. Wrap it in one of: "
            f"{', '.join(examples)}."
        )

    kw_upper = kw.upper()
    if kw_upper not in allowed:
        raise InvalidParameterError(
            f"Field '{field}' ({esri_type}) does not support the '{kw}' keyword. "
            f"Use one of: {', '.join(examples)}."
        )

    if not matches_literal_format(val, esri_type, kw_upper):
        example = allowed[kw_upper][-1]
        raise InvalidParameterError(
            f"Field '{field}' ({esri_type}) has a malformed {kw_upper} literal "
            f"'{val}'. Expected format: {example}."
        )
