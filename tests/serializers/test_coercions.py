"""Tests for outbound coercion functions in _coercions.py."""

from __future__ import annotations

import warnings
from datetime import date, datetime, time, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from archibald.serializers._coercions import (
    _coerce_date_only,
    _coerce_datetime,
    _coerce_float,
    _coerce_guid,
    _coerce_integer,
    _coerce_string,
    _coerce_time_only,
    _coerce_timestamp_offset,
    _issue_message,
    CoercionIssue,
    decode_frame,
    enforce_types,
    recode_domains,
)
from tests.helpers import summarize_issues


class TestCoerceDatetime:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series(
            [None, pd.Timestamp("2024-01-01", tz="US/Mountain")],
            name="col",
            dtype=object,
        )

        _, issues = _coerce_datetime(series)

        assert issues == []

    def test_returns_no_issues_when_naive_series_is_all_nat(self):
        series = pd.Series([pd.NaT, pd.NaT], name="col", dtype="datetime64[ns]")

        _, issues = _coerce_datetime(series)

        assert issues == []

    def test_tz_aware_utc_returns_correct_ms(self):
        series = pd.Series([pd.Timestamp("1970-01-01 00:00:01", tz="UTC")], name="col")

        result, _ = _coerce_datetime(series)

        assert result.iloc[0] == 1000

    def test_tz_aware_non_utc_returns_same_ms_as_utc_equivalent(self):
        # MST is UTC-7; midnight Mountain = 07:00 UTC
        utc_series = pd.Series(
            [pd.Timestamp("2024-01-15 07:00:00", tz="UTC")], name="col"
        )
        mountain_series = pd.Series(
            [pd.Timestamp("2024-01-15 00:00:00", tz="US/Mountain")], name="col"
        )

        utc_result, _ = _coerce_datetime(utc_series)
        mountain_result, _ = _coerce_datetime(mountain_series)

        assert utc_result.iloc[0] == mountain_result.iloc[0]

    def test_nat_becomes_none(self):
        series = pd.Series([pd.NaT], name="col", dtype="datetime64[ns, UTC]")

        result, _ = _coerce_datetime(series)

        assert result.iloc[0] is None

    def test_reports_naive_issue_when_series_is_tz_naive(self):
        series = pd.Series([pd.Timestamp("2024-01-01"), pd.NaT], name="EventDate")

        _, issues = _coerce_datetime(series)

        assert summarize_issues(issues) == [("EventDate", "naive", [True, False])]

    def test_reads_naive_values_as_utc(self):
        series = pd.Series([pd.Timestamp("1970-01-01 00:00:01")], name="col")

        result, _ = _coerce_datetime(series)

        assert result.iloc[0] == 1000

    def test_result_is_all_none_when_object_series_is_all_null(self):
        series = pd.Series([None, None], name="col")

        result, _ = _coerce_datetime(series)

        assert result.tolist() == [None, None]

    @pytest.mark.parametrize(
        "value",
        [
            pd.Timestamp("1970-01-01 00:00:01", tz="UTC"),
            "1970-01-01T00:00:01+00:00",
        ],
        ids=["timestamp-utc", "iso-string-utc"],
    )
    def test_converts_to_ms_without_issues_when_object_series_is_tz_aware(self, value):
        series = pd.Series([value], name="col", dtype=object)

        result, issues = _coerce_datetime(series)

        assert result.iloc[0] == 1000
        assert issues == []

    def test_converts_to_ms_when_object_series_contains_naive_datetime_objects(self):
        series = pd.Series([datetime(1970, 1, 1, 0, 0, 1)], name="col", dtype=object)

        result, _ = _coerce_datetime(series)

        assert result.iloc[0] == 1000

    def test_reports_naive_issue_when_object_series_contains_naive_strings(self):
        series = pd.Series(["1970-01-01T00:00:01"], name="EventDate", dtype=object)

        _, issues = _coerce_datetime(series)

        assert summarize_issues(issues) == [("EventDate", "naive", [True])]

    def test_returns_none_and_reports_unparseable_when_object_series_values_are_unparseable(
        self,
    ):
        series = pd.Series(["not-a-date"], name="col", dtype=object)

        result, issues = _coerce_datetime(series)

        assert result.iloc[0] is None
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_reports_unparseable_and_naive_when_object_series_is_partially_unparseable(
        self,
    ):
        series = pd.Series(["2024-01-01", "bad"], name="col", dtype=object)

        _, issues = _coerce_datetime(series)

        assert summarize_issues(issues) == [
            ("col", "unparseable", [False, True]),
            ("col", "naive", [True, False]),
        ]

    def test_preserves_valid_values_as_ms_when_object_series_is_partially_unparseable(
        self,
    ):
        series = pd.Series(
            ["1970-01-01T00:00:01+00:00", "bad"], name="col", dtype=object
        )

        result, _ = _coerce_datetime(series)

        assert result.iloc[0] == 1000
        assert result.iloc[1] is None

    @pytest.mark.parametrize(
        ("series", "expected"),
        [
            (pd.Series([1709671530000]), [1709671530000]),
            (pd.Series([1709671530250.0, float("nan")]), [1709671530250, None]),
            (pd.Series([1709671530000, None], dtype="Int64"), [1709671530000, None]),
            (pd.Series([1709671530000, None], dtype=object), [1709671530000, None]),
            (pd.Series([np.int64(1709671530000)], dtype=object), [1709671530000]),
        ],
        ids=[
            "int64",
            "float-with-nan",
            "nullable-int64",
            "object-ints",
            "object-numpy-int",
        ],
    )
    def test_reads_numbers_as_epoch_ms_without_issues_when_series_holds_only_numbers(
        self, series, expected
    ):
        series = series.rename("col")

        result, issues = _coerce_datetime(series)

        assert result.tolist() == expected
        assert issues == []

    def test_returns_same_ms_when_coercing_its_own_output(self):
        series = pd.Series([pd.Timestamp("2024-03-05 20:45:30", tz="UTC")], name="col")

        first, _ = _coerce_datetime(series)
        result, _ = _coerce_datetime(first)

        assert result.tolist() == [1709671530000]

    def test_returns_none_and_reports_unparseable_for_numbers_when_object_series_also_holds_strings(
        self,
    ):
        series = pd.Series(
            [1709671530000, "2024-03-05T20:45:30+00:00"], name="col", dtype=object
        )

        result, issues = _coerce_datetime(series)

        assert result.tolist() == [None, 1709671530000]
        assert summarize_issues(issues) == [("col", "unparseable", [True, False])]

    def test_returns_none_and_reports_unparseable_when_series_is_boolean(self):
        series = pd.Series([True], name="col")

        result, issues = _coerce_datetime(series)

        assert result.tolist() == [None]
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    @pytest.mark.parametrize(
        ("values", "expected", "expected_issues"),
        [
            (
                ["2024-03-05T10:00:00-07:00", "2024-07-05T10:00:00-06:00"],
                [1709658000000, 1720195200000],
                [],
            ),
            (
                [
                    pd.Timestamp("2024-03-05 10:00", tz="US/Mountain"),
                    pd.Timestamp("2024-03-05 10:00", tz="US/Eastern"),
                ],
                [1709658000000, 1709650800000],
                [],
            ),
            (
                [
                    datetime(2024, 3, 5, 10),
                    datetime(2024, 3, 5, 10, tzinfo=timezone(timedelta(hours=-7))),
                ],
                [1709632800000, 1709658000000],
                [("col", "naive", [True, False])],
            ),
            (
                [date(2024, 3, 5)],
                [1709596800000],
                [("col", "naive", [True])],
            ),
            (
                [np.datetime64("2024-03-05T00:00:00")],
                [1709596800000],
                [("col", "naive", [True])],
            ),
        ],
        ids=[
            "A-mixed-offsets",
            "B-mixed-zones",
            "C-naive-and-aware",
            "H-date",
            "numpy-datetime64",
        ],
    )
    def test_converts_each_value_on_its_own_when_series_is_object(
        self, values, expected, expected_issues
    ):
        series = pd.Series(values, name="col", dtype=object)

        result, issues = _coerce_datetime(series)

        assert result.tolist() == expected
        assert summarize_issues(issues) == expected_issues

    @pytest.mark.parametrize(
        ("values", "expected", "expected_issues"),
        [
            (
                ["03/06/2024"],
                [1709683200000],
                [("col", "non_iso", [True]), ("col", "naive", [True])],
            ),
            (
                ["05/03/2024"],
                [1714694400000],
                [("col", "non_iso", [True]), ("col", "naive", [True])],
            ),
            (
                ["20240305"],
                [1709596800000],
                [("col", "non_iso", [True]), ("col", "naive", [True])],
            ),
            (
                ["March 5 2024"],
                [1709596800000],
                [("col", "non_iso", [True]), ("col", "naive", [True])],
            ),
            (
                ["03/05/2024 10:00 -0700"],
                [1709658000000],
                [("col", "non_iso", [True])],
            ),
            (
                ["2024-03-05", "03/06/2024"],
                [1709596800000, 1709683200000],
                [
                    ("col", "non_iso", [False, True]),
                    ("col", "naive", [True, True]),
                ],
            ),
            (
                ["03/06/2024", "2024-03-05"],
                [1709683200000, 1709596800000],
                [
                    ("col", "non_iso", [True, False]),
                    ("col", "naive", [True, True]),
                ],
            ),
        ],
        ids=[
            "month-first",
            "E-ambiguous-month-first",
            "compact",
            "month-name",
            "with-offset",
            "D-iso-first",
            "D-iso-last",
        ],
    )
    def test_parses_by_guessing_and_reports_non_iso_when_strings_are_not_iso(
        self, values, expected, expected_issues
    ):
        series = pd.Series(values, name="col", dtype=object)

        result, issues = _coerce_datetime(series)

        assert result.tolist() == expected
        assert summarize_issues(issues) == expected_issues

    @pytest.mark.parametrize(
        ("values", "expected", "expected_issues"),
        [
            (
                ["1709671530000"],
                [None],
                [("col", "unparseable", [True])],
            ),
            (
                ["bad"],
                [None],
                [("col", "unparseable", [True])],
            ),
            (
                ["03/05/2024 10:00 -0700", "03/05/2024 10:00 -0600"],
                [None, None],
                [("col", "unparseable", [True, True])],
            ),
        ],
        ids=["G-numeric-string", "bad", "mixed-offsets"],
    )
    def test_returns_none_and_reports_unparseable_when_fallback_cannot_parse(
        self, values, expected, expected_issues
    ):
        series = pd.Series(values, name="col", dtype=object)

        result, issues = _coerce_datetime(series)

        assert result.tolist() == expected
        assert summarize_issues(issues) == expected_issues

    def test_raises_no_warning_when_fallback_cannot_infer_format(self):
        series = pd.Series(["bad", "03/06/2024"], name="col", dtype=object)

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result, _ = _coerce_datetime(series)

        assert result.tolist() == [None, 1709683200000]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(
            ["1970-01-01T00:00:01+00:00", None, "bad"], index=[0, 0, 1], name="col"
        )

        result, issues = _coerce_datetime(series)

        assert result.tolist() == [1000, None, None]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [False, False, True])
        ]


class TestCoerceDateOnly:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, date(2024, 3, 5)], name="col", dtype=object)

        _, issues = _coerce_date_only(series)

        assert issues == []

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (date(2024, 3, 5), "2024-03-05"),
            (datetime(2024, 3, 5, 23, 30), "2024-03-05"),
            (pd.Timestamp("2024-03-05T23:30:00-07:00"), "2024-03-05"),
            ("2024-03-05", "2024-03-05"),
            ("2024-03-05T23:30:00-07:00", "2024-03-05"),
        ],
        ids=[
            "date",
            "naive-datetime",
            "aware-timestamp-keeps-local-date",
            "iso-date-string",
            "iso-datetime-string-keeps-local-date",
        ],
    )
    def test_renders_wire_value_when_value_is_accepted(self, value, expected):
        series = pd.Series([value], name="col")

        result, issues = _coerce_date_only(series)

        assert result.tolist() == [expected]
        assert issues == []

    def test_renders_wire_value_when_object_series_holds_numpy_datetime64(self):
        series = pd.Series(
            [np.datetime64("2024-03-05T23:30:00")], name="col", dtype=object
        )

        result, issues = _coerce_date_only(series)

        assert result.tolist() == ["2024-03-05"]
        assert issues == []

    @pytest.mark.parametrize(
        "null_value",
        [None, pd.NA, float("nan"), pd.NaT],
        ids=["none", "pd-na", "float-nan", "nat"],
    )
    def test_null_values_become_none(self, null_value):
        series = pd.Series([null_value], name="col", dtype=object)

        result, _ = _coerce_date_only(series)

        assert result.tolist() == [None]

    @pytest.mark.parametrize(
        "value",
        [1709671530000, True, time(10, 30), "03/05/2024", "bad"],
        ids=["epoch-ms", "bool", "time", "non-iso-string", "bad-string"],
    )
    def test_returns_none_and_reports_unparseable_when_value_is_not_accepted(
        self, value
    ):
        series = pd.Series([value], name="col")

        result, issues = _coerce_date_only(series)

        assert result.tolist() == [None]
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series([date(2024, 3, 5), None, "bad"], index=[0, 0, 1], name="col")

        result, issues = _coerce_date_only(series)

        assert result.tolist() == ["2024-03-05", None, None]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [False, False, True])
        ]


class TestCoerceTimeOnly:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, time(10, 30)], name="col", dtype=object)

        _, issues = _coerce_time_only(series)

        assert issues == []

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (time(10, 30), "10:30:00"),
            (time(10, 30, 0, 250000), "10:30:00.250"),
            (datetime(2024, 3, 5, 10, 0), "10:00:00"),
            (pd.Timestamp("2024-03-05T23:30:00-07:00"), "06:30:00"),
            ("10:30", "10:30:00"),
            ("10:30:15.250", "10:30:15.250"),
            ("2024-03-05T23:30:00-07:00", "06:30:00"),
        ],
        ids=[
            "time",
            "time-with-ms",
            "naive-datetime",
            "aware-timestamp-to-utc",
            "hh-mm-string",
            "hh-mm-ss-fff-string",
            "iso-datetime-string-to-utc",
        ],
    )
    def test_renders_wire_value_when_value_is_accepted(self, value, expected):
        series = pd.Series([value], name="col")

        result, issues = _coerce_time_only(series)

        assert result.tolist() == [expected]
        assert issues == []

    def test_renders_wire_value_when_object_series_holds_numpy_datetime64(self):
        series = pd.Series(
            [np.datetime64("2024-03-05T10:00:00.250")], name="col", dtype=object
        )

        result, issues = _coerce_time_only(series)

        assert result.tolist() == ["10:00:00.250"]
        assert issues == []

    @pytest.mark.parametrize(
        "null_value",
        [None, pd.NA, float("nan"), pd.NaT],
        ids=["none", "pd-na", "float-nan", "nat"],
    )
    def test_null_values_become_none(self, null_value):
        series = pd.Series([null_value], name="col", dtype=object)

        result, _ = _coerce_time_only(series)

        assert result.tolist() == [None]

    @pytest.mark.parametrize(
        "value",
        [date(2024, 3, 5), "2024-03-05", 5, True, "bad"],
        ids=["date", "iso-date-string", "number", "bool", "bad-string"],
    )
    def test_returns_none_and_reports_unparseable_when_value_is_not_accepted(
        self, value
    ):
        series = pd.Series([value], name="col")

        result, issues = _coerce_time_only(series)

        assert result.tolist() == [None]
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series([time(10, 30), None, "bad"], index=[0, 0, 1], name="col")

        result, issues = _coerce_time_only(series)

        assert result.tolist() == ["10:30:00", None, None]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [False, False, True])
        ]


class TestCoerceTimestampOffset:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series(
            [None, "2024-03-05T10:00:30-07:00"], name="col", dtype=object
        )

        _, issues = _coerce_timestamp_offset(series)

        assert issues == []

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (
                pd.Timestamp("2024-03-05T10:00:30.25-07:00"),
                "2024-03-05T10:00:30.25-07:00",
            ),
            (
                pd.Timestamp("2024-03-05 10:00:30", tz="UTC"),
                "2024-03-05T10:00:30+00:00",
            ),
            ("2024-03-05T10:00:30-07:00", "2024-03-05T10:00:30-07:00"),
            ("2024-03-05T10:00:30.250-07:00", "2024-03-05T10:00:30.25-07:00"),
            ("2024-03-05T10:00:30Z", "2024-03-05T10:00:30+00:00"),
            ("2024-03-05T10:00:30+0530", "2024-03-05T10:00:30+05:30"),
        ],
        ids=[
            "aware-timestamp",
            "aware-timestamp-utc",
            "iso-string-offset",
            "iso-string-ms-trailing-zero-trimmed",
            "iso-string-z",
            "iso-string-compact-offset",
        ],
    )
    def test_renders_wire_value_when_value_is_accepted(self, value, expected):
        series = pd.Series([value], name="col")

        result, issues = _coerce_timestamp_offset(series)

        assert result.tolist() == [expected]
        assert issues == []

    @pytest.mark.parametrize(
        "null_value",
        [None, pd.NA, float("nan"), pd.NaT],
        ids=["none", "pd-na", "float-nan", "nat"],
    )
    def test_null_values_become_none(self, null_value):
        series = pd.Series([null_value], name="col", dtype=object)

        result, _ = _coerce_timestamp_offset(series)

        assert result.tolist() == [None]

    @pytest.mark.parametrize(
        "value",
        [
            datetime(2024, 3, 5, 10, 0),
            "2024-03-05T10:00:30",
            1709671530000,
            True,
            "bad",
        ],
        ids=["naive-datetime", "naive-iso-string", "epoch-ms", "bool", "bad-string"],
    )
    def test_returns_none_and_reports_unparseable_when_value_is_not_accepted(
        self, value
    ):
        series = pd.Series([value], name="col")

        result, issues = _coerce_timestamp_offset(series)

        assert result.tolist() == [None]
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_returns_none_and_reports_unparseable_when_object_series_holds_numpy_datetime64(
        self,
    ):
        series = pd.Series(
            [np.datetime64("2024-03-05T10:00:30")], name="col", dtype=object
        )

        result, issues = _coerce_timestamp_offset(series)

        assert result.tolist() == [None]
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(
            ["2024-03-05T10:00:30-07:00", None, "bad"], index=[0, 0, 1], name="col"
        )

        result, issues = _coerce_timestamp_offset(series)

        assert result.tolist() == ["2024-03-05T10:00:30-07:00", None, None]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [False, False, True])
        ]


class TestCoerceInteger:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, 2.0, 3], name="col")

        _, issues = _coerce_integer(series, "Int32")

        assert issues == []

    @pytest.mark.parametrize(
        "dtype",
        ["Int16", "Int32", "Int64"],
        ids=["int16", "int32", "int64"],
    )
    def test_integer_values_become_python_int(self, dtype):
        series = pd.Series([1, 2, 3], name="col")

        result, _ = _coerce_integer(series, dtype)

        assert all(isinstance(v, int) for v in result)
        assert result.tolist() == [1, 2, 3]

    @pytest.mark.parametrize(
        "null_value",
        [None, float("nan"), pd.NA],
        ids=["none", "float-nan", "pd-na"],
    )
    def test_null_values_become_none(self, null_value):
        series = pd.Series([null_value], name="col")

        result, _ = _coerce_integer(series, "Int32")

        assert result.iloc[0] is None

    def test_non_numeric_string_becomes_none_and_is_reported_unparseable(self):
        series = pd.Series(["abc"], name="col")

        result, issues = _coerce_integer(series, "Int32")

        assert result.iloc[0] is None
        assert summarize_issues(issues) == [("col", "unparseable", [True])]

    def test_reports_fractional_issue_when_float_has_fractional_part(self):
        series = pd.Series([1.7, 2.0], name="col")

        _, issues = _coerce_integer(series, "Int32")

        assert summarize_issues(issues) == [("col", "fractional", [True, False])]

    def test_fractional_float_value_is_truncated_not_rounded(self):
        series = pd.Series([1.7], name="col")

        result, _ = _coerce_integer(series, "Int32")

        assert result.iloc[0] == 1

    def test_reports_both_issues_when_series_mixes_invalid_and_fractional(self):
        series = pd.Series(["abc", 1.7], name="col")

        _, issues = _coerce_integer(series, "Int32")

        assert summarize_issues(issues) == [
            ("col", "unparseable", [True, False]),
            ("col", "fractional", [False, True]),
        ]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(["abc", 1.7, 3], index=[0, 0, 1], name="col")

        result, issues = _coerce_integer(series, "Int32")

        assert result.tolist() == [None, 1, 3]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [True, False, False]),
            ("col", "fractional", [False, True, False]),
        ]


class TestCoerceFloat:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, 1, 2.5], name="col", dtype=object)

        _, issues = _coerce_float(series)

        assert issues == []

    def test_float_values_become_python_float(self):
        series = pd.Series([1.5, 2.5], name="col")

        result, _ = _coerce_float(series)

        assert all(isinstance(v, float) for v in result)
        assert result.tolist() == [1.5, 2.5]

    def test_nan_becomes_none(self):
        series = pd.Series([float("nan")], name="col")

        result, _ = _coerce_float(series)

        assert result.iloc[0] is None

    @pytest.mark.parametrize(
        "null_value",
        [None, pd.NA],
        ids=["none", "pd-na"],
    )
    def test_null_values_become_none(self, null_value):
        series = pd.Series([null_value], name="col", dtype=object)

        result, _ = _coerce_float(series)

        assert result.iloc[0] is None

    def test_non_numeric_string_becomes_none_and_is_reported_unparseable(self):
        series = pd.Series(["abc", 1.5], name="col")

        result, issues = _coerce_float(series)

        assert result.tolist() == [None, 1.5]
        assert summarize_issues(issues) == [("col", "unparseable", [True, False])]

    def test_integer_values_become_float(self):
        series = pd.Series([1, 2, 3], name="col")

        result, _ = _coerce_float(series)

        assert all(isinstance(v, float) for v in result)

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(["abc", None, 1.5], index=[0, 0, 1], name="col")

        result, issues = _coerce_float(series)

        assert result.tolist() == [None, None, 1.5]
        assert summarize_issues(issues) == [
            ("col", "unparseable", [True, False, False])
        ]


class TestCoerceString:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, "hello"], name="col", dtype=object)

        _, issues = _coerce_string(series, max_length=10)

        assert issues == []

    def test_string_values_returned_as_str(self):
        series = pd.Series(["hello", "world"], name="col")

        result, _ = _coerce_string(series)

        assert result.tolist() == ["hello", "world"]

    def test_none_becomes_none_not_string(self):
        series = pd.Series([None], name="col", dtype=object)

        result, _ = _coerce_string(series)

        assert result.iloc[0] is None

    def test_pd_na_becomes_none_not_string(self):
        series = pd.Series([pd.NA], name="col", dtype=object)

        result, _ = _coerce_string(series)

        assert result.iloc[0] is None

    def test_float_nan_becomes_none_not_string(self):
        series = pd.Series([float("nan")], name="col")

        result, _ = _coerce_string(series)

        assert result.iloc[0] is None

    def test_no_max_length_does_not_truncate(self):
        long_val = "x" * 1000
        series = pd.Series([long_val], name="col")

        result, issues = _coerce_string(series)

        assert result.iloc[0] == long_val
        assert issues == []

    def test_values_within_max_length_not_truncated(self):
        series = pd.Series(["hello", "hi"], name="col")

        result, issues = _coerce_string(series, max_length=10)

        assert result.tolist() == ["hello", "hi"]
        assert issues == []

    def test_values_over_max_length_are_truncated(self):
        series = pd.Series(["hello world"], name="col")

        result, _ = _coerce_string(series, max_length=5)

        assert result.iloc[0] == "hello"

    def test_reports_truncated_issue_for_each_over_length_value(self):
        series = pd.Series(["too long", None, "ok", "also too long"], name="col")

        _, issues = _coerce_string(series, max_length=3)

        assert summarize_issues(issues) == [
            ("col", "truncated", [True, False, False, True])
        ]

    @pytest.mark.parametrize(
        "value, max_length, expected",
        [
            ("ééééé", 5, "éé"),
            ("ab🙃", 5, "ab"),
            ("“hi”", 4, "“h"),
            ("é", 1, ""),
            ("’" * 2000, 4000, "’" * 1333),
        ],
        ids=[
            "two-byte-chars-cut-by-bytes",
            "emoji-straddling-limit-dropped-whole",
            "curly-quote-counts-three-bytes",
            "limit-smaller-than-first-char",
            "long-note-with-curly-quotes",
        ],
    )
    def test_values_are_truncated_when_over_byte_limit_but_under_character_limit(
        self, value, max_length, expected
    ):
        series = pd.Series([value], name="col")

        result, issues = _coerce_string(series, max_length=max_length)

        assert result.iloc[0] == expected
        assert len(result.iloc[0].encode("utf-8")) <= max_length
        assert summarize_issues(issues) == [("col", "truncated", [True])]

    @pytest.mark.parametrize(
        "value, max_length",
        [
            ("ab🙃", 6),
            ("ééé", 6),
            ("“hi”", 8),
        ],
        ids=[
            "emoji-at-byte-limit",
            "two-byte-chars-at-byte-limit",
            "curly-quotes-at-byte-limit",
        ],
    )
    def test_multibyte_values_are_not_truncated_when_at_byte_limit(
        self, value, max_length
    ):
        series = pd.Series([value], name="col")

        result, issues = _coerce_string(series, max_length=max_length)

        assert result.iloc[0] == value
        assert issues == []

    def test_null_values_not_counted_in_truncation(self):
        series = pd.Series([None, "hello"], name="col", dtype=object)

        result, _ = _coerce_string(series, max_length=10)

        assert result.iloc[0] is None
        assert result.iloc[1] == "hello"

    def test_integer_column_converted_to_string(self):
        series = pd.Series([1, 2, 3], name="col")

        result, _ = _coerce_string(series)

        assert result.tolist() == ["1", "2", "3"]

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(["hello world", None, "hi"], index=[0, 0, 1], name="col")

        result, issues = _coerce_string(series, max_length=5)

        assert result.tolist() == ["hello", None, "hi"]
        assert summarize_issues(issues) == [("col", "truncated", [True, False, False])]


class TestCoerceGuid:
    def test_returns_no_issues_when_input_is_clean(self):
        series = pd.Series([None, "abc-123"], name="col", dtype=object)

        _, issues = _coerce_guid(series)

        assert issues == []

    @pytest.mark.parametrize(
        "value, expected",
        [
            ("abc-123", "{ABC-123}"),
            ("{abc-123}", "{ABC-123}"),
            ("{ABC-123}", "{ABC-123}"),
        ],
        ids=["no-braces-lowercase", "braces-lowercase", "braces-uppercase"],
    )
    def test_value_uppercased_with_braces(self, value, expected):
        series = pd.Series([value], name="col")

        result, _ = _coerce_guid(series)

        assert result.iloc[0] == expected

    @pytest.mark.parametrize(
        "null_value",
        [None, pd.NA, float("nan")],
        ids=["none", "pd-na", "float-nan"],
    )
    def test_null_values_become_none_not_string(self, null_value):
        series = pd.Series([null_value], name="col", dtype=object)

        result, _ = _coerce_guid(series)

        assert result.iloc[0] is None

    def test_mixed_null_and_valid_values(self):
        series = pd.Series([None, "abc-123"], name="col", dtype=object)

        result, _ = _coerce_guid(series)

        assert result.iloc[0] is None
        assert result.iloc[1] == "{ABC-123}"

    def test_follows_positions_when_index_has_duplicate_labels(self):
        series = pd.Series(["abc", None, "{DEF}"], index=[0, 0, 1], name="col")

        result, issues = _coerce_guid(series)

        assert result.tolist() == ["{ABC}", None, "{DEF}"]
        assert issues == []


class TestIssueMessage:
    def test_names_esri_type_and_examples_when_unparseable(self):
        series = pd.Series(["abc", "xyz", 1], name="Status")
        issue = CoercionIssue("Status", "unparseable", pd.Series([True, True, False]))

        message = _issue_message(
            issue, {"name": "Status", "type": "esriFieldTypeInteger"}, series
        )

        assert message == (
            "Column 'Status': 2 value(s) could not be converted to Integer and will "
            "be sent as null. Examples: ['abc', 'xyz']"
        )

    def test_lists_five_distinct_examples_when_unparseable(self):
        series = pd.Series(["a", "a", "b", "c", "d", "e", "f"], name="Score")
        issue = CoercionIssue("Score", "unparseable", pd.Series([True] * 7))

        message = _issue_message(
            issue, {"name": "Score", "type": "esriFieldTypeDouble"}, series
        )

        assert message.endswith("Examples: ['a', 'b', 'c', 'd', 'e']")

    def test_appends_offset_hint_when_timestamp_offset_is_unparseable(self):
        series = pd.Series(["2024-03-05T10:00:30"], name="EventStamp")
        issue = CoercionIssue("EventStamp", "unparseable", pd.Series([True]))

        message = _issue_message(
            issue,
            {"name": "EventStamp", "type": "esriFieldTypeTimestampOffset"},
            series,
        )

        assert message == (
            "Column 'EventStamp': 1 value(s) could not be converted to "
            "TimestampOffset and will be sent as null. Examples: "
            "['2024-03-05T10:00:30']. Values need a UTC offset; naive datetimes "
            "are not sent."
        )

    def test_names_esri_type_when_fractional(self):
        series = pd.Series([1.7, 2], name="Status")
        issue = CoercionIssue("Status", "fractional", pd.Series([True, False]))

        message = _issue_message(
            issue, {"name": "Status", "type": "esriFieldTypeSmallInteger"}, series
        )

        assert message == (
            "Column 'Status': 1 value(s) have fractional parts that will be lost when "
            "converted to SmallInteger."
        )

    def test_names_field_length_when_truncated(self):
        series = pd.Series(["way_too_long", "ok"], name="Name")
        issue = CoercionIssue("Name", "truncated", pd.Series([True, False]))

        message = _issue_message(
            issue,
            {"name": "Name", "type": "esriFieldTypeString", "length": 10},
            series,
        )

        assert message == (
            "Column 'Name': 1 value(s) exceed the maximum length of 10 UTF-8 bytes "
            "and will be truncated."
        )

    def test_names_deprecation_and_examples_when_non_iso(self):
        series = pd.Series(["03/06/2024", "2024-03-05"], name="EventDate")
        issue = CoercionIssue("EventDate", "non_iso", pd.Series([True, False]))

        message = _issue_message(
            issue, {"name": "EventDate", "type": "esriFieldTypeDate"}, series
        )

        assert message == (
            "Column 'EventDate': 1 value(s) aren't ISO 8601 and were parsed by "
            "guessing their format, which is deprecated; in 2.0 they won't be "
            "converted. Convert them first, e.g. pd.to_datetime(df['EventDate'], "
            "format=...). Examples: ['03/06/2024']"
        )

    def test_gives_localize_hint_when_naive(self):
        series = pd.Series([pd.Timestamp("2024-01-01")], name="EventDate")
        issue = CoercionIssue("EventDate", "naive", pd.Series([True]))

        message = _issue_message(
            issue, {"name": "EventDate", "type": "esriFieldTypeDate"}, series
        )

        assert message == (
            "Column 'EventDate' contains timezone-naive datetimes and will be "
            "serialized as UTC. Localize explicitly "
            "(e.g. df['EventDate'] = df['EventDate'].dt.tz_localize('UTC')) "
            "to suppress this warning."
        )


class TestEnforceTypes:
    def test_from_esri_converts_integer_to_nullable_dtype(self, fields_result):
        df = pd.DataFrame({"OBJECTID": [1, 2, 3]})

        result = enforce_types(df, fields_result, direction="from_esri")

        assert result["OBJECTID"].dtype == pd.Int64Dtype()

    def test_from_esri_converts_date_to_utc_datetime(self, fields_result):
        ms = 1_704_067_200_000  # 2024-01-01 00:00:00 UTC
        df = pd.DataFrame({"EventDate": [ms]})

        result = enforce_types(df, fields_result, direction="from_esri")

        assert str(result["EventDate"].dtype) == "datetime64[ms, UTC]"
        assert result["EventDate"].iloc[0] == pd.Timestamp("2024-01-01", tz="UTC")

    @pytest.mark.parametrize(
        ("name", "value", "expected"),
        [
            ("EventDay", "2024-03-05", pd.Timestamp("2024-03-05")),
            ("EventTime", "13:45:30", time(13, 45, 30)),
            ("EventTime", "13:45:30.250", time(13, 45, 30, 250000)),
            (
                "EventStamp",
                "2024-03-05T13:45:30.25-07:00",
                pd.Timestamp("2024-03-05T13:45:30.250-07:00"),
            ),
            (
                "EventStamp",
                "2024-03-05T13:45:30.250-07:00",
                pd.Timestamp("2024-03-05T13:45:30.250-07:00"),
            ),
            (
                "EventStamp",
                "2024-03-05T13:45:30+05:30",
                pd.Timestamp("2024-03-05T13:45:30+05:30"),
            ),
            (
                "EventStamp",
                "2024-03-05T13:45:30+00:00",
                pd.Timestamp("2024-03-05T13:45:30+00:00"),
            ),
        ],
        ids=[
            "date-only",
            "time-only-whole-seconds",
            "time-only-ms",
            "timestamp-offset-trimmed-fraction",
            "timestamp-offset-three-digit-fraction",
            "timestamp-offset-half-hour-offset",
            "timestamp-offset-utc",
        ],
    )
    def test_from_esri_parses_temporal_string_types_when_server_format_given(
        self, temporal_fields_result, name, value, expected
    ):
        df = pd.DataFrame({name: [value]})

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert result[name].iloc[0] == expected
        assert str(result[name].iloc[0]) == str(expected)

    @pytest.mark.parametrize(
        ("name", "value", "dtype"),
        [
            ("EventDay", "2024-03-05", "datetime64[ms]"),
            ("EventTime", "13:45:30", "object"),
            ("EventStamp", "2024-03-05T13:45:30-07:00", "object"),
        ],
        ids=["date-only", "time-only", "timestamp-offset-single-offset"],
    )
    def test_from_esri_gives_documented_dtype_when_temporal_string_type(
        self, temporal_fields_result, name, value, dtype
    ):
        df = pd.DataFrame({name: [value, value]})

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert str(result[name].dtype) == dtype

    @pytest.mark.parametrize(
        ("values", "expected"),
        [
            (["2024-03-05", None], [pd.Timestamp("2024-03-05"), pd.NaT]),
            ([None, None], [pd.NaT, pd.NaT]),
        ],
        ids=["some-null", "all-null"],
    )
    def test_from_esri_gives_nat_when_date_only_value_is_null(
        self, temporal_fields_result, values, expected
    ):
        df = pd.DataFrame({"EventDay": values})

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert result["EventDay"].tolist() == expected

    @pytest.mark.parametrize(
        ("name", "values"),
        [
            ("EventTime", ["13:45:30", None]),
            ("EventTime", [None, None]),
            ("EventStamp", ["2024-03-05T13:45:30-07:00", None]),
            ("EventStamp", [None, None]),
        ],
        ids=[
            "time-only-some-null",
            "time-only-all-null",
            "timestamp-offset-some-null",
            "timestamp-offset-all-null",
        ],
    )
    def test_from_esri_gives_none_when_time_value_is_null(
        self, temporal_fields_result, name, values
    ):
        df = pd.DataFrame({name: values})

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert result[name].iloc[1] is None
        assert result[name].dtype == object

    def test_from_esri_keeps_each_offset_when_timestamp_offsets_are_mixed(
        self, temporal_fields_result
    ):
        df = pd.DataFrame(
            {
                "EventStamp": [
                    "2024-03-05T13:45:30-07:00",
                    "2024-11-05T13:45:30-06:00",
                    "2024-03-05T13:45:30+05:30",
                ]
            }
        )

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert [v.utcoffset() for v in result["EventStamp"]] == [
            timedelta(hours=-7),
            timedelta(hours=-6),
            timedelta(hours=5, minutes=30),
        ]

    def test_from_esri_keeps_index_when_temporal_column_has_custom_index(
        self, temporal_fields_result
    ):
        df = pd.DataFrame(
            {
                "EventDay": ["2024-03-05", None, "2024-03-06"],
                "EventTime": ["13:45:30", None, "13:45:31"],
                "EventStamp": [
                    "2024-03-05T13:45:30-07:00",
                    None,
                    "2024-11-05T13:45:30-06:00",
                ],
            },
            index=[9, 4, 7],
        )

        result = enforce_types(df, temporal_fields_result, direction="from_esri")

        assert result.index.tolist() == [9, 4, 7]
        assert result["EventDay"].tolist() == [
            pd.Timestamp("2024-03-05"),
            pd.NaT,
            pd.Timestamp("2024-03-06"),
        ]
        assert result["EventTime"].tolist() == [
            time(13, 45, 30),
            None,
            time(13, 45, 31),
        ]
        assert result["EventStamp"].tolist() == [
            pd.Timestamp("2024-03-05T13:45:30-07:00"),
            None,
            pd.Timestamp("2024-11-05T13:45:30-06:00"),
        ]

    def test_from_esri_round_trips_to_server_strings_when_written_back(
        self, temporal_fields_result
    ):
        df = pd.DataFrame(
            {
                "EventDay": ["2024-03-05", None],
                "EventTime": ["13:45:30.250", None],
                "EventStamp": ["2024-03-05T13:45:30.25-07:00", None],
            }
        )

        parsed = enforce_types(df, temporal_fields_result, direction="from_esri")
        result = enforce_types(parsed, temporal_fields_result, direction="to_esri")

        assert result.to_dict("list") == {
            "EventDay": ["2024-03-05", None],
            "EventTime": ["13:45:30.250", None],
            "EventStamp": ["2024-03-05T13:45:30.25-07:00", None],
        }

    def test_to_esri_converts_datetime_to_ms_int(self, fields_result):
        df = pd.DataFrame(
            {"EventDate": pd.to_datetime(["2024-01-01"]).tz_localize("UTC")}
        )

        result = enforce_types(df, fields_result, direction="to_esri")

        assert result["EventDate"].iloc[0] == 1_704_067_200_000

    @pytest.mark.parametrize(
        ("name", "value", "expected"),
        [
            ("EventDay", date(2024, 3, 5), "2024-03-05"),
            ("EventTime", time(10, 30), "10:30:00"),
            ("EventStamp", "2024-03-05T10:00:30Z", "2024-03-05T10:00:30+00:00"),
        ],
        ids=["date-only", "time-only", "timestamp-offset"],
    )
    def test_to_esri_converts_temporal_string_types(
        self, temporal_fields_result, name, value, expected
    ):
        df = pd.DataFrame({name: [value]})

        result = enforce_types(df, temporal_fields_result, direction="to_esri")

        assert result[name].tolist() == [expected]

    def test_to_esri_warns_once_per_issue(self, fields_result):
        df = pd.DataFrame({"Status": ["abc", 1.7], "Name": ["way_too_long", "ok"]})

        with pytest.warns(UserWarning) as record:
            enforce_types(df, fields_result, direction="to_esri")

        assert [str(w.message) for w in record] == [
            "Column 'Name': 1 value(s) exceed the maximum length of 10 UTF-8 bytes "
            "and will be truncated.",
            "Column 'Status': 1 value(s) could not be converted to Integer and will "
            "be sent as null. Examples: ['abc']",
            "Column 'Status': 1 value(s) have fractional parts that will be lost when "
            "converted to Integer.",
        ]

    def test_to_esri_warns_future_warning_only_when_issue_is_non_iso(
        self, fields_result
    ):
        df = pd.DataFrame({"EventDate": ["03/06/2024"]})

        with pytest.warns(Warning) as record:
            enforce_types(df, fields_result, direction="to_esri")

        assert [w.category for w in record] == [FutureWarning, UserWarning]

    def test_to_esri_truncates_string_to_field_length(self, fields_result):
        # fields_result.Name has length=10; use an 11-char string to trigger truncation
        df = pd.DataFrame({"Name": ["way_too_long"]})

        with pytest.warns(UserWarning, match="truncated"):
            result = enforce_types(df, fields_result, direction="to_esri")

        assert result["Name"].iloc[0] == "way_too_lo"

    def test_leaves_unregistered_type_column_unchanged(self, fields_result):
        df = pd.DataFrame({"Unknown": [1, 2, 3]})

        result = enforce_types(df, fields_result, direction="from_esri")

        assert result["Unknown"].tolist() == [1, 2, 3]

    @pytest.mark.parametrize(
        "direction", ["from_esri", "to_esri"], ids=["from_esri", "to_esri"]
    )
    def test_returns_copy_not_inplace(self, fields_result, direction):
        df = pd.DataFrame({"OBJECTID": [1]})

        result = enforce_types(df, fields_result, direction=direction)

        assert result is not df

    @pytest.mark.parametrize(
        "direction", ["from_esri", "to_esri"], ids=["from_esri", "to_esri"]
    )
    def test_empty_dataframe_returns_empty(self, fields_result, direction):
        df = pd.DataFrame({"OBJECTID": pd.Series([], dtype="int64")})

        result = enforce_types(df, fields_result, direction=direction)

        assert result.empty


class TestRecodeDomains:
    @pytest.mark.parametrize(
        "direction, input_val, expected_val",
        [
            ("from_esri", 1, "Active"),
            ("from_esri", 0, "Inactive"),
            ("from_esri", 2, "Pending"),
            ("to_esri", "Active", 1),
            ("to_esri", "Inactive", 0),
            ("to_esri", "Pending", 2),
        ],
        ids=[
            "from-esri-code-1",
            "from-esri-code-0",
            "from-esri-code-2",
            "to-esri-active",
            "to-esri-inactive",
            "to-esri-pending",
        ],
    )
    def test_translates_domain_values(
        self, fields_result_with_domains, direction, input_val, expected_val
    ):
        df = pd.DataFrame({"Status": [input_val]})

        result = recode_domains(df, fields_result_with_domains, direction=direction)

        assert result["Status"].iloc[0] == expected_val

    @pytest.mark.parametrize(
        "direction, value",
        [("from_esri", 99), ("to_esri", "Unknown")],
        ids=["code-from-esri", "name-to-esri"],
    )
    def test_unmapped_value_passes_through_unchanged(
        self, fields_result_with_domains, direction, value
    ):
        df = pd.DataFrame({"Status": [value]})

        result = recode_domains(df, fields_result_with_domains, direction=direction)

        assert result["Status"].iloc[0] == value

    @pytest.mark.parametrize(
        "direction",
        ["from_esri", "to_esri"],
        ids=["from-esri", "to-esri"],
    )
    def test_null_value_preserved(self, fields_result_with_domains, direction):
        df = pd.DataFrame({"Status": [None]}, dtype=object)

        result = recode_domains(df, fields_result_with_domains, direction=direction)

        assert result["Status"].iloc[0] is None

    def test_non_domain_column_left_unchanged(self, fields_result_with_domains):
        df = pd.DataFrame({"Status": [1], "Name": ["Alice"]})

        result = recode_domains(df, fields_result_with_domains, direction="from_esri")

        assert result["Name"].iloc[0] == "Alice"

    def test_returns_original_df_when_no_domain_fields(self, fields_result):
        df = pd.DataFrame({"Status": [1]})

        result = recode_domains(df, fields_result, direction="from_esri")

        assert result is df

    def test_leaves_df_unchanged_when_domain_field_not_queried(
        self, fields_result_with_domains
    ):
        # Status has a domain but isn't in the DataFrame (e.g. out_fields omitted it).
        df = pd.DataFrame({"Name": ["Alice"]})

        result = recode_domains(df, fields_result_with_domains, direction="from_esri")

        assert list(result.columns) == ["Name"]

    def test_returns_copy_not_inplace(self, fields_result_with_domains):
        df = pd.DataFrame({"Status": [1]})

        result = recode_domains(df, fields_result_with_domains, direction="from_esri")

        assert result is not df

    @pytest.mark.parametrize(
        "direction, values",
        [
            ("from_esri", [1, 99]),
            ("to_esri", ["Active", "Unknown"]),
        ],
        ids=["from-esri-mixed", "to-esri-mixed"],
    )
    def test_warns_when_unmapped_values_mix_with_mapped(
        self, fields_result_with_domains, direction, values
    ):
        df = pd.DataFrame({"Status": values})

        with pytest.warns(UserWarning, match="Status"):
            recode_domains(df, fields_result_with_domains, direction=direction)

    def test_warning_includes_unmapped_example_values(self, fields_result_with_domains):
        df = pd.DataFrame({"Status": [1, 99, 100]})

        with pytest.warns(UserWarning, match="99"):
            recode_domains(df, fields_result_with_domains, direction="from_esri")

    def test_no_warning_when_all_values_mapped(self, fields_result_with_domains):
        df = pd.DataFrame({"Status": [0, 1, 2]})

        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            recode_domains(df, fields_result_with_domains, direction="from_esri")

    def test_no_warning_when_all_values_unmapped(self, fields_result_with_domains):
        # All unmapped → uniform passthrough, no mixed types, no warning.
        df = pd.DataFrame({"Status": [99, 100]})

        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            recode_domains(df, fields_result_with_domains, direction="from_esri")


class TestDecodeFrame:
    @pytest.mark.parametrize(
        "fields_fixture, apply_coded_values",
        [
            ("fields_result_with_domains", False),
            ("fields_result", True),
        ],
        ids=["no-options", "coded-values-without-domains"],
    )
    def test_returns_df_unchanged_when_nothing_to_decode(
        self, request, fields_fixture, apply_coded_values
    ):
        fields = request.getfixturevalue(fields_fixture)
        df = pd.DataFrame({"Status": [1]})

        result = decode_frame(
            df, fields, parse_dtypes=False, apply_coded_values=apply_coded_values
        )

        assert result is df

    def test_parses_dtypes_when_parse_dtypes_true(self, fields_result):
        df = pd.DataFrame({"Status": [1]})

        result = decode_frame(
            df, fields_result, parse_dtypes=True, apply_coded_values=False
        )

        assert result["Status"].dtype == pd.Int32Dtype()

    @pytest.mark.parametrize(
        "parse_dtypes", [False, True], ids=["raw-types", "parsed-types"]
    )
    def test_replaces_codes_with_names_when_apply_coded_values_true(
        self, fields_result_with_domains, parse_dtypes
    ):
        df = pd.DataFrame({"Status": [1, 0]})

        result = decode_frame(
            df,
            fields_result_with_domains,
            parse_dtypes=parse_dtypes,
            apply_coded_values=True,
        )

        assert result["Status"].tolist() == ["Active", "Inactive"]
