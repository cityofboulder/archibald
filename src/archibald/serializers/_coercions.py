"""ESRI field type coercions: inbound (ESRI JSON → pandas) and outbound (pandas → ESRI JSON)."""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Literal

import numpy as np
import pandas as pd

from archibald.serializers._temporal import (
    epoch_ms,
    render_date_only,
    render_time_only,
    render_timestamp_offset,
    utc_from_numbers,
    utc_from_objects,
)

if TYPE_CHECKING:
    from archibald.models.fields_result import FieldsResult


# ─── Inbound: ESRI JSON → pandas ──────────────────────────────────────────────

ESRI_TO_PANDAS: dict[str, Callable[[pd.Series], pd.Series]] = {
    "esriFieldTypeSmallInteger": lambda s: s.astype("Int16"),
    "esriFieldTypeInteger": lambda s: s.astype("Int32"),
    "esriFieldTypeBigInteger": lambda s: s.astype("Int64"),
    "esriFieldTypeOID": lambda s: s.astype("Int64"),
    "esriFieldTypeSingle": lambda s: s.astype("float32"),
    "esriFieldTypeDouble": lambda s: s.astype("float64"),
    "esriFieldTypeDate": lambda s: pd.to_datetime(s, unit="ms", utc=True),
    "esriFieldTypeDateOnly": lambda s: pd.to_datetime(s, format="%Y-%m-%d").dt.as_unit(
        "ms"
    ),
    "esriFieldTypeTimeOnly": lambda s: (
        pd.to_datetime(s.radd("2000-01-01T"), format="ISO8601")
        .dt.time.astype(object)
        .where(s.notna(), None)
    ),
    "esriFieldTypeTimestampOffset": lambda s: (
        s.groupby(s.str.slice(-6), group_keys=False)
        .apply(pd.to_datetime, format="ISO8601")
        .reindex(s.index)
        .astype(object)
        .where(s.notna(), None)
    ),
    "esriFieldTypeGUID": lambda s: s.astype(str),
    "esriFieldTypeGlobalID": lambda s: s.astype(str),
    "esriFieldTypeXML": lambda s: s.astype(str),
    "esriFieldTypeString": lambda s: s.astype(str),
}


# ─── Outbound: pandas → ESRI JSON ─────────────────────────────────────────────

# Not in models/_literals.py: importing archibald.models here is circular
# (models.query_result imports decode_frame from this module).
CoercionIssueKind = Literal[
    "fractional", "naive", "non_iso", "truncated", "unparseable"
]
"""Problem an outbound coercer found in some of a column's values."""


@dataclass(frozen=True, eq=False)
class CoercionIssue:
    """Values an outbound coercer sent as null, changed, or had to interpret.

    Callers decide what an issue means: the write path warns
    (``enforce_types``); a caller that needs exact values can raise.

    Attributes:
        field: Name of the coerced column.
        kind: ``"unparseable"`` (sent as null), ``"fractional"`` (fractional
            part dropped for an integer field), ``"truncated"`` (string cut to
            the field's length), ``"naive"`` (datetime without a zone, read
            as UTC) or ``"non_iso"`` (date string parsed by guessing its
            format, a deprecated fallback).
        mask: Boolean Series on the input's index, True where the issue
            applies.
    """

    field: str
    kind: CoercionIssueKind
    mask: pd.Series


def _coerce_datetime(series: pd.Series) -> tuple[pd.Series, list[CoercionIssue]]:
    """Convert a datetime Series to integer milliseconds since UTC epoch.

    The column's dtype picks the path:

    - tz-aware ``datetime64``: converted to UTC.
    - naive ``datetime64``: read as UTC and reported as a ``naive`` issue.
    - numbers, or an object Series holding only numbers: read as UTC epoch
      ms, the form query results hold when not parsed (``to_frame()``
      without ``parse_dtypes``).
    - anything else: each value on its own. Datetimes and dates are read
      through their ISO ``str()``; strings are read as ISO 8601 first. A
      value with a UTC offset keeps it; one without is read as UTC and
      reported as a ``naive`` issue. Non-ISO strings are parsed by guessing
      their format, deprecated, and reported as a ``non_iso`` issue.
      Numbers and other values, and strings the guess can't parse, are sent
      as null and reported as an ``unparseable`` issue.

    Returns:
        Object-dtype Series of int ms and None for nulls, and the issues found.
    """

    def is_number(value: object) -> bool:
        """Whether value is an int or float (Python or NumPy), excluding bool."""
        return isinstance(value, (int, float, np.number)) and not isinstance(
            value, (bool, np.bool_)
        )

    def holds_only_numbers() -> bool:
        """Whether series has a non-null value and every one is a number."""
        non_null = series.dropna()
        if non_null.empty or pd.api.types.is_bool_dtype(series):
            return False
        if pd.api.types.is_numeric_dtype(series):
            return True
        return bool(non_null.map(is_number).all())

    name = str(series.name)
    issues: list[CoercionIssue] = []
    naive_mask = pd.Series(False, index=series.index)
    if isinstance(series.dtype, pd.DatetimeTZDtype):
        utc = series.dt.tz_convert("UTC")
    elif pd.api.types.is_datetime64_dtype(series):
        naive_mask = series.notna()
        utc = series.dt.tz_localize("UTC")
    elif holds_only_numbers():
        utc = utc_from_numbers(series)
    else:
        utc, naive_mask, non_iso_mask = utc_from_objects(series)
        failed_mask = series.notna() & utc.isna()
        if failed_mask.any():
            issues.append(CoercionIssue(name, "unparseable", failed_mask))
        if non_iso_mask.any():
            issues.append(CoercionIssue(name, "non_iso", non_iso_mask))

    if naive_mask.any():
        issues.append(CoercionIssue(name, "naive", naive_mask))
    return epoch_ms(utc), issues


def _coerce_temporal(
    series: pd.Series, render: Callable[[pd.Series], pd.Series]
) -> tuple[pd.Series, list[CoercionIssue]]:
    """Render a Series to ESRI wire strings with render, handling nulls and failures.

    Values render leaves null are sent as null and reported as an
    ``unparseable`` issue.

    Args:
        series: Source Series.
        render: Converts the non-null values, leaving failures null.

    Returns:
        Object-dtype Series with str values and None for nulls/failures, and
        the issues found.
    """
    issues: list[CoercionIssue] = []
    null_mask = series.isna()
    rendered = render(series.loc[~null_mask])
    result = pd.Series(None, index=series.index, dtype=object, name=series.name)
    result[~null_mask.to_numpy()] = rendered.to_numpy(dtype=object)

    failed_mask = ~null_mask & result.isna()
    if failed_mask.any():
        issues.append(CoercionIssue(str(series.name), "unparseable", failed_mask))
    result[null_mask | failed_mask] = None
    return result, issues


def _coerce_date_only(series: pd.Series) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to DateOnly strings ("YYYY-MM-DD") for ESRI JSON.

    Accepts dates, datetimes (time dropped; tz-aware keeps its local date) and
    ISO date or datetime strings. Other values, numbers included, are sent as
    null and reported as an ``unparseable`` issue.
    """
    return _coerce_temporal(series, render_date_only)


def _coerce_time_only(series: pd.Series) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to TimeOnly strings ("HH:MM:SS[.fff]") for ESRI JSON.

    Accepts times, datetimes (date dropped), ISO time strings
    ("HH:MM[:SS[.fff]]") and ISO datetime strings; values with a UTC offset
    are converted to UTC. Other values, numbers and dates included, are sent
    as null and reported as an ``unparseable`` issue.
    """
    return _coerce_temporal(series, render_time_only)


def _coerce_timestamp_offset(
    series: pd.Series,
) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to TimestampOffset strings for ESRI JSON.

    Accepts tz-aware datetimes and ISO strings with an offset or "Z", sent
    with their own offset. Naive values are not assumed UTC: like other
    values, numbers included, they are sent as null and reported as an
    ``unparseable`` issue.
    """
    return _coerce_temporal(series, render_timestamp_offset)


def _coerce_integer(
    series: pd.Series, nullable_dtype: str
) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to a nullable integer type for ESRI JSON serialization.

    Reports issues for:
    - Non-null values that cannot be parsed as numbers (``unparseable``; sent
      as null).
    - Non-null numeric values with fractional parts, which are truncated
      (``fractional``).

    Args:
        series: Source Series.
        nullable_dtype: Target nullable integer dtype string (e.g. "Int16", "Int32").

    Returns:
        Object-dtype Series with Python int values and None for nulls/failures,
        and the issues found.
    """
    issues: list[CoercionIssue] = []
    null_mask = series.isna()
    numeric = pd.Series(pd.to_numeric(series, errors="coerce"))

    failed_mask = ~null_mask & numeric.isna()
    if failed_mask.any():
        issues.append(CoercionIssue(str(series.name), "unparseable", failed_mask))

    fractional_mask = numeric.notna() & (numeric != numeric.round())
    if fractional_mask.any():
        issues.append(CoercionIssue(str(series.name), "fractional", fractional_mask))

    # Truncate fractional parts before the nullable-int cast: pandas _safe_cast
    # rejects float arrays that still carry fractional values.
    truncated = pd.Series(
        np.trunc(numeric.to_numpy(dtype=float)),
        index=numeric.index,
    )
    result = truncated.astype(nullable_dtype).astype(object)  # type: ignore
    result[truncated.isna()] = None
    return result, issues


def _coerce_float(series: pd.Series) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to float for ESRI JSON serialization.

    Non-null values that cannot be parsed as a number are sent as null and
    reported as an ``unparseable`` issue. NaN and null values become None.

    Args:
        series: Source Series.

    Returns:
        Object-dtype Series with Python float values and None for nulls/failures,
        and the issues found.
    """
    issues: list[CoercionIssue] = []
    null_mask = series.isna()
    numeric = pd.Series(pd.to_numeric(series, errors="coerce"))

    failed_mask = ~null_mask & numeric.isna()
    if failed_mask.any():
        issues.append(CoercionIssue(str(series.name), "unparseable", failed_mask))

    result = numeric.astype("float64").astype(object)
    result[numeric.isna()] = None
    return result, issues


def _coerce_string(
    series: pd.Series, max_length: int | None = None
) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to strings for ESRI JSON serialization.

    Null values (None, pd.NA, NaN) are preserved as None rather than converted
    to the strings "None", "<NA>", or "nan". If max_length is given, values
    whose UTF-8 encoding exceeds it are truncated and reported as a
    ``truncated`` issue.

    Length is measured in UTF-8 bytes, the strictest of the measures backing
    databases use (characters, UTF-16 units, bytes), so truncated values fit
    on any backend. A multi-byte character that straddles the limit is dropped
    whole.

    Args:
        series: Source Series.
        max_length: Maximum allowed length in UTF-8 bytes; None means no
            truncation.

    Returns:
        Object-dtype Series with Python str values and None for nulls, and the
        issues found.
    """
    issues: list[CoercionIssue] = []
    null_mask = series.isna()
    result = series.astype(str).astype(object)
    result[null_mask] = None

    if max_length is not None:

        def truncate(value: str) -> str:
            """Cut value to max_length UTF-8 bytes, dropping a split character."""
            return value.encode("utf-8")[:max_length].decode("utf-8", errors="ignore")

        non_null_strs = result.loc[~null_mask].astype(str)
        truncated = non_null_strs.map(truncate)
        too_long_mask = pd.Series(False, index=series.index)
        too_long_mask[~null_mask.to_numpy()] = (truncated != non_null_strs).to_numpy()
        if too_long_mask.any():
            issues.append(CoercionIssue(str(series.name), "truncated", too_long_mask))
        result[~null_mask] = truncated

    return result, issues


def _coerce_guid(series: pd.Series) -> tuple[pd.Series, list[CoercionIssue]]:
    """Coerce a Series to GUID strings for ESRI JSON serialization.

    Null values (None, pd.NA, NaN) are preserved as None rather than converted
    to the strings "None", "<NA>", or "nan". Non-null values are cast to str,
    uppercased, and braces are added if missing.

    Args:
        series: Source Series.
    Returns:
        Object-dtype Series with Python str values and None for nulls, and no
        issues.
    """
    null_mask = series.isna()
    result = series.astype(str).str.upper().astype(object)

    non_null = result[~null_mask]
    needs_braces = ~non_null.str.startswith("{")
    non_null[needs_braces] = "{" + non_null[needs_braces] + "}"
    result[~null_mask] = non_null
    result[null_mask] = None

    return result, []


# Dispatch: maps each ESRI type to callable(series, field_def) → (values, issues).
# field_def is the raw field dict from FieldsResult.fields (may be None).
PANDAS_TO_ESRI: dict[
    str, Callable[[pd.Series, dict | None], tuple[pd.Series, list[CoercionIssue]]]
] = {
    "esriFieldTypeSmallInteger": lambda s, _: _coerce_integer(s, "Int16"),
    "esriFieldTypeInteger": lambda s, _: _coerce_integer(s, "Int32"),
    "esriFieldTypeBigInteger": lambda s, _: _coerce_integer(s, "Int64"),
    "esriFieldTypeOID": lambda s, _: _coerce_integer(s, "Int64"),
    "esriFieldTypeSingle": lambda s, _: _coerce_float(s),
    "esriFieldTypeDouble": lambda s, _: _coerce_float(s),
    "esriFieldTypeDate": lambda s, _: _coerce_datetime(s),
    "esriFieldTypeDateOnly": lambda s, _: _coerce_date_only(s),
    "esriFieldTypeTimeOnly": lambda s, _: _coerce_time_only(s),
    "esriFieldTypeTimestampOffset": lambda s, _: _coerce_timestamp_offset(s),
    "esriFieldTypeGUID": lambda s, _: _coerce_guid(s),
    "esriFieldTypeGlobalID": lambda s, _: _coerce_guid(s),
    "esriFieldTypeXML": lambda s, _: _coerce_string(s),
    "esriFieldTypeString": lambda s, f: _coerce_string(s, (f or {}).get("length")),
    # esriFieldTypeGeometry: handled by geopandas, not in the editable field set
    # esriFieldTypeBlob, esriFieldTypeRaster: not editable
}


_ISSUE_CATEGORIES: dict[CoercionIssueKind, type[Warning]] = {
    "non_iso": FutureWarning,
}
"""Warning category per issue kind on the write path; UserWarning when absent."""


def _issue_message(issue: CoercionIssue, field: dict, series: pd.Series) -> str:
    """Render the write path's warning text for one coercion issue.

    Args:
        issue: The issue to describe.
        field: The coerced field's definition, for its ESRI type and length.
        series: The values the coercer was given, for the examples.

    Returns:
        The warning message.
    """
    name = issue.field
    count = int(issue.mask.sum())
    esri_type = str(field.get("type", "")).removeprefix("esriFieldType")
    if issue.kind == "unparseable":
        examples = series.loc[issue.mask].unique().tolist()[:5]
        hint = (
            ". Values need a UTC offset; naive datetimes are not sent."
            if esri_type == "TimestampOffset"
            else ""
        )
        return (
            f"Column '{name}': {count} value(s) could not be converted to "
            f"{esri_type} and will be sent as null. Examples: {examples}{hint}"
        )
    if issue.kind == "fractional":
        return (
            f"Column '{name}': {count} value(s) have fractional parts that will be "
            f"lost when converted to {esri_type}."
        )
    if issue.kind == "truncated":
        return (
            f"Column '{name}': {count} value(s) exceed the maximum length of "
            f"{field.get('length')} UTF-8 bytes and will be truncated."
        )
    if issue.kind == "non_iso":
        examples = series.loc[issue.mask].unique().tolist()[:5]
        return (
            f"Column '{name}': {count} value(s) aren't ISO 8601 and were parsed "
            "by guessing their format, which is deprecated; in 2.0 they won't be "
            f"converted. Convert them first, e.g. pd.to_datetime(df['{name}'], "
            f"format=...). Examples: {examples}"
        )
    return (
        f"Column '{name}' contains timezone-naive datetimes and will be "
        "serialized as UTC. Localize explicitly "
        f"(e.g. df['{name}'] = df['{name}'].dt.tz_localize('UTC')) "
        "to suppress this warning."
    )


def recode_domains(
    df: pd.DataFrame,
    fields: FieldsResult,
    *,
    direction: Literal["from_esri", "to_esri"] = "from_esri",
) -> pd.DataFrame:
    """Translate coded domain values between codes and human-readable names.

    ``from_esri``: replaces domain codes with their names (e.g. ``1`` → ``"Active"``).
    ``to_esri``: replaces names with their codes (e.g. ``"Active"`` → ``1``).
    Unmapped values (codes absent from the domain) pass through unchanged.
    Null values are preserved as-is.

    Args:
        df: DataFrame to translate (returned as a new object; never mutated).
        fields: Layer field definitions providing coded-value domain metadata.
        direction: ``"from_esri"`` expands codes to names; ``"to_esri"`` collapses
            names back to codes.

    Returns:
        New DataFrame with translated columns; columns without a coded-value
        domain are left unchanged.
    """
    domain_maps = fields.domain_maps
    if not domain_maps:
        return df

    map_key = "to_name" if direction == "from_esri" else "to_code"
    cols = set(df.columns)
    replacements = {}
    for col_name, maps in domain_maps.items():
        if col_name not in cols:
            continue
        null_mask = df[col_name].isna()
        lookup = maps[map_key]
        mapped = df[col_name].map(lookup)
        # Warn when only some non-null values appear in the domain: translated
        # and untranslated values will coexist in the output column, producing
        # mixed types (e.g. int + str). This is fine when ALL values are
        # unmapped (passthrough, uniform type) or all are mapped.
        unmapped_mask = ~null_mask & mapped.isna()
        if unmapped_mask.any() and (~null_mask & mapped.notna()).any():
            examples = df[col_name][unmapped_mask].unique().tolist()[:5]
            warnings.warn(
                f"Column '{col_name}': {int(unmapped_mask.sum())} value(s) were not "
                f"found in the domain and will remain unchanged, producing a "
                f"mixed-type column. Examples: {examples}",
                UserWarning,
                stacklevel=4,
            )
        # map() returns NaN for keys absent from the lookup; fall back to the
        # original value so unmapped codes pass through. Cast to object so the
        # result can hold mixed types, then restore nulls to None explicitly
        # (where() dtype promotion turns None → NaN on float results).
        result = mapped.where(mapped.notna(), df[col_name]).astype(object)
        result[null_mask] = None
        replacements[col_name] = result

    return df.assign(**replacements) if replacements else df


def enforce_types(
    df: pd.DataFrame,
    fields: FieldsResult,
    *,
    direction: Literal["from_esri", "to_esri"] = "from_esri",
) -> pd.DataFrame:
    """Apply ESRI ↔ pandas type coercions to df based on field metadata.

    Args:
        df: DataFrame to coerce (returned as a new object; never mutated).
        fields: Layer field definitions providing type and length metadata.
        direction: ``"from_esri"`` converts ESRI JSON → pandas types (e.g.
            ``Int32``, ``datetime64[ms, UTC]`` for Date, naive
            ``datetime64[ms]`` for DateOnly, ``datetime.time`` for TimeOnly,
            offset ``Timestamp`` objects for TimestampOffset); ``"to_esri"``
            converts pandas → ESRI JSON types suitable for serialization.

    Returns:
        New DataFrame with coerced columns; columns whose ESRI type has no
        registered coercer are left unchanged.

    Warns:
        UserWarning: ``to_esri`` only, one per issue a coercer reports:
            values sent as null, fractional parts or over-length strings
            truncated, timezone-naive datetimes sent as UTC.
        FutureWarning: ``to_esri`` only, for Date strings that aren't ISO
            8601 and were parsed by guessing their format.
    """
    cols = set(df.columns)
    if direction == "from_esri":
        conversions = {
            f["name"]: ESRI_TO_PANDAS[f["type"]](df[f["name"]])
            for f in fields.fields
            if f["name"] in cols and f.get("type") in ESRI_TO_PANDAS
        }
        return df.assign(**conversions) if conversions else df

    conversions = {}
    for field in fields.fields:
        name = field["name"]
        if name not in cols or field.get("type") not in PANDAS_TO_ESRI:
            continue
        series = df.loc[:, name]
        conversions[name], issues = PANDAS_TO_ESRI[field["type"]](series, field)
        for issue in issues:
            warnings.warn(
                _issue_message(issue, field, series),
                _ISSUE_CATEGORIES.get(issue.kind, UserWarning),
                stacklevel=3,
            )
    return df.assign(**conversions) if conversions else df


def decode_frame(
    df: pd.DataFrame,
    fields: FieldsResult,
    *,
    parse_dtypes: bool,
    apply_coded_values: bool,
) -> pd.DataFrame:
    """Parse ESRI types and translate coded-value domains in a result frame.

    Type coercion always runs before domain lookup when coded values are
    applied and the fields carry domain maps: domain codes must be typed
    consistently for the mapping to match. When apply_coded_values is True
    but no fields have domains, coercion is skipped unless parse_dtypes is
    also True.

    Args:
        df: Frame built from a result's rows (returned as a new object; never
            mutated).
        fields: Field definitions providing type and domain metadata.
        parse_dtypes: Convert columns to pandas types from the ESRI types.
        apply_coded_values: Replace domain codes with their names.

    Returns:
        The parsed and decoded frame, or df unchanged when neither applies.
    """
    apply_domains = apply_coded_values and bool(fields.domain_maps)
    if parse_dtypes or apply_domains:
        df = enforce_types(df, fields, direction="from_esri")
    if apply_domains:
        return recode_domains(df, fields, direction="from_esri")
    return df
