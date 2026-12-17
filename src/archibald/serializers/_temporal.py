"""Parse and render temporal values for the ESRI date and time field types."""

from __future__ import annotations

from datetime import date, time, timedelta

import numpy as np
import pandas as pd


def _parse_offsets(suffixes: pd.Series) -> pd.Series:
    """Parse ISO offset suffixes ("Z", "-07:00", "+0530") to timedeltas; NaN → NaT."""

    def to_timedelta(suffix: str) -> timedelta:
        """Convert one suffix; there are only a few distinct ones per column."""
        if suffix == "Z":
            return timedelta(0)
        digits = suffix[1:].replace(":", "")
        size = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        return -size if suffix[0] == "-" else size

    lookup = {s: to_timedelta(s) for s in suffixes.dropna().unique()}
    return pd.to_timedelta(suffixes.map(lookup))


def _format_offsets(offsets: pd.Series) -> pd.Series:
    """Render timedelta offsets as "±HH:MM"; NaT → NaN."""

    def to_text(offset: pd.Timedelta) -> str:
        """Render one offset; there are only a few distinct ones per column."""
        minutes = int(offset.total_seconds() // 60)
        hours, minutes = divmod(abs(minutes), 60)
        return f"{'-' if offset < pd.Timedelta(0) else '+'}{hours:02d}:{minutes:02d}"

    return offsets.map({o: to_text(o) for o in offsets.dropna().unique()})


def _split_wall_offset(
    series: pd.Series, *, times: bool = False
) -> tuple[pd.Series, pd.Series]:
    """Split non-null datetimes or ISO strings into wall-clock times and UTC offsets.

    Datetime columns convert directly. Any other column is read as ISO 8601
    text: strings as they are; dates, times, datetimes and ``np.datetime64``
    values through ``str()``. Numbers and other types are unparseable. Text
    must start with a ``YYYY-MM-DD`` date; nothing else is guessed.

    Args:
        series: Non-null values.
        times: Also accept time-only text ("HH:MM[:SS[.fff]][offset]"), read
            on an arbitrary date, and reject text without a time.

    Returns:
        ``(wall, offset)`` on series' index. ``wall`` is naive datetime64,
        the value's own clock reading, NaT where unparseable. ``offset`` is
        timedelta64, NaT where the value has no UTC offset.
    """
    iso_date = r"^\d{4}-\d{2}-\d{2}"
    iso_offset = r"(?:Z|[+-]\d{2}:?\d{2})$"

    if isinstance(series.dtype, pd.DatetimeTZDtype):
        wall = series.dt.tz_localize(None)
        return wall, wall - series.dt.tz_convert("UTC").dt.tz_localize(None)
    if pd.api.types.is_datetime64_dtype(series):
        return series, pd.Series(pd.NaT, index=series.index, dtype="timedelta64[ns]")

    if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        text = pd.Series(np.nan, index=series.index, dtype=object)
    else:
        parseable = series.map(
            lambda v: isinstance(v, (str, date, time, np.datetime64))
        )
        text = series.where(parseable).astype(object)
        text[parseable] = series[parseable].astype(str)
    text = text.astype("string")

    if times:
        text = text.where(text.str.contains(":"))
        text = text.where(~text.str.match(r"^\d{2}:"), "2000-01-01T" + text)
    offset = _parse_offsets(text.str.extract(f"({iso_offset})")[0])
    naive_text = text.str.replace(iso_offset, "", regex=True)
    wall = pd.to_datetime(
        naive_text.where(naive_text.str.match(iso_date)),
        format="ISO8601",
        errors="coerce",
    )
    return wall, offset


def _iso_text(wall: pd.Series) -> pd.Series:
    """Render naive datetimes as "YYYY-MM-DDTHH:MM:SS.fff" (ms truncated); NaT → "NaT"."""
    text = np.datetime_as_string(wall.to_numpy("datetime64[ms]"), unit="ms")
    return pd.Series(text, index=wall.index, dtype=object)


def render_date_only(series: pd.Series) -> pd.Series:
    """Render values as "YYYY-MM-DD", the local date for values with an offset."""
    wall, _ = _split_wall_offset(series)
    return _iso_text(wall).str.slice(0, 10).where(wall.notna())


def render_time_only(series: pd.Series) -> pd.Series:
    """Render values as "HH:MM:SS[.fff]", in UTC for values with an offset."""
    wall, offset = _split_wall_offset(series, times=True)
    utc = wall - offset.fillna(pd.Timedelta(0))
    text = _iso_text(utc)
    ms = text.str.slice(19)
    return (text.str.slice(11, 19) + ms.where(ms != ".000", "")).where(utc.notna())


def render_timestamp_offset(series: pd.Series) -> pd.Series:
    """Render values as "YYYY-MM-DDTHH:MM:SS[.fff]±HH:MM" with their own offset.

    Trailing zeros are trimmed from the milliseconds, matching what the server
    returns. Naive values are left null.
    """
    wall, offset = _split_wall_offset(series)
    text = _iso_text(wall)
    fraction = text.str.slice(19).str.rstrip("0").str.rstrip(".")
    rendered = text.str.slice(0, 19) + fraction + _format_offsets(offset)
    return rendered.where(wall.notna() & offset.notna())


def utc_from_numbers(series: pd.Series) -> pd.Series:
    """Read epoch milliseconds as tz-aware UTC datetimes; nulls → NaT."""
    return pd.to_datetime(series.astype("float64"), unit="ms", utc=True)


def utc_from_objects(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Read datetimes, dates and ISO strings, each with its own UTC offset, as UTC.

    Values without an offset are read as UTC. Numbers, non-ISO strings and
    other values are left NaT.

    Returns:
        ``(utc, naive_mask)`` on series' index: tz-aware UTC datetimes, NaT
        for nulls and unparseable values, and where a value had no offset.
    """
    null_mask = series.isna().to_numpy()
    wall, offset = _split_wall_offset(series.loc[~null_mask])
    instants = wall - offset.fillna(pd.Timedelta(0))

    utc = pd.Series(pd.NaT, index=series.index, dtype=instants.dtype)
    utc[~null_mask] = instants.to_numpy()
    naive_mask = pd.Series(False, index=series.index)
    naive_mask[~null_mask] = (wall.notna() & offset.isna()).to_numpy()
    return utc.dt.tz_localize("UTC"), naive_mask


def epoch_ms(utc: pd.Series) -> pd.Series:
    """Encode tz-aware UTC datetimes as int milliseconds since epoch; NaT → None.

    Returns an object-dtype Series so None is preserved rather than coerced
    back to NaN.
    """
    nat_mask = utc.isna()
    # Normalise to millisecond resolution then strip tz before the int64 cast.
    # astype("datetime64[ms]") fails on tz-aware series; tz_localize(None) strips
    # it cleanly after resolution is fixed. pandas 3 defaults to datetime64[us],
    # so the unit conversion is necessary for a correct ms-since-epoch result.
    ms: pd.Series = (
        utc.dt.as_unit("ms").dt.tz_localize(None).astype("int64").astype(object)
    )
    ms[nat_mask] = None
    return ms
