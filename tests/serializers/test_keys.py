"""Tests for key canonicalization in _keys.py."""

from __future__ import annotations

import warnings
from datetime import date

import pandas as pd
import pytest

from archibald.serializers._coercions import CoercionIssue
from archibald.serializers._date_literals import validate_date_literals
from archibald.serializers._keys import (
    _canonicalize_column,
    _column_problems,
    _duplicate_problem,
    _KeyProblem,
    canonicalize_hashes,
    canonicalize_keys,
    key_where_clause,
)


class TestKeyProblem:
    @pytest.mark.parametrize(
        "examples,expected",
        [
            (["a", "b"], "'Status': 2 value(s) are bad. Examples: ['a', 'b']"),
            (
                list("abcdefg"),
                "'Status': 2 value(s) are bad. Examples: ['a', 'b', 'c', 'd', 'e']",
            ),
            ([], "'Status': 2 value(s) are bad."),
        ],
        ids=["with_examples", "more_than_five_examples", "without_examples"],
    )
    def test_renders_label_count_reason_and_examples(self, examples, expected):
        problem = _KeyProblem(
            "'Status'", pd.Series([True, True, False]), 2, "value(s) are bad", examples
        )

        line = str(problem)

        assert line == expected


class TestCanonicalizeColumn:
    @pytest.mark.parametrize(
        "field,written,other",
        [
            ("Status", ["5"], [5]),
            ("Status", [5.0], [5]),
            ("AssetID", ["abcd"], ["{ABCD}"]),
            (
                "EventDate",
                [pd.Timestamp("2024-03-05 13:45:30", tz="UTC")],
                [1709646330000],
            ),
            ("EventDay", [date(2024, 3, 5)], ["2024-03-05"]),
        ],
        ids=[
            "integer_string_vs_int",
            "integer_float_vs_int",
            "guid_bare_lowercase_vs_braced",
            "date_datetime_vs_epoch_ms",
            "date_only_date_vs_string",
        ],
    )
    def test_converts_to_equal_values_when_keys_are_written_differently(
        self, key_field_defs, field, written, other
    ):
        written_series = pd.Series(written, name=field)
        other_series = pd.Series(other, name=field)

        written_values, _ = _canonicalize_column(written_series, key_field_defs[field])
        other_values, _ = _canonicalize_column(other_series, key_field_defs[field])

        assert written_values.tolist() == other_values.tolist()

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("EventDate", 1709646330500, 1709646331000),
            ("EventDate", 1709646330499, 1709646330000),
            ("LoggedAt", 1709646330600, 1709646330600),
        ],
        ids=[
            "date_half_second_rounds_up",
            "date_under_half_second_rounds_down",
            "date_with_precision_keeps_ms",
        ],
    )
    def test_rounds_to_what_the_server_stores_when_the_field_drops_ms(
        self, key_field_defs, field, value, expected
    ):
        series = pd.Series([value], name=field)

        values, _ = _canonicalize_column(series, key_field_defs[field])

        assert values.tolist() == [expected]

    @pytest.mark.parametrize(
        "field",
        ["Status", "AssetID", "EventDate", "EventDay"],
        ids=["integer", "guid", "date", "date_only"],
    )
    def test_returns_none_when_a_key_is_null(self, key_field_defs, field):
        series = pd.Series([None], name=field, dtype=object)

        values, _ = _canonicalize_column(series, key_field_defs[field])

        assert values.tolist() == [None]

    def test_returns_the_coercer_issues_when_a_value_cannot_be_converted(
        self, key_field_defs
    ):
        series = pd.Series(["abc", 5], name="Status")

        _, issues = _canonicalize_column(series, key_field_defs["Status"])

        assert [(issue.kind, issue.mask.tolist()) for issue in issues] == [
            ("unparseable", [True, False])
        ]


class TestColumnProblems:
    @pytest.mark.parametrize(
        "field,values,kind,expected",
        [
            (
                "Status",
                ["abc", 1],
                "unparseable",
                "'Status': 1 value(s) can't be converted to Integer. Examples: ['abc']",
            ),
            (
                "Status",
                [5.7, 1],
                "fractional",
                "'Status': 1 value(s) have a fractional part. Examples: [5.7]",
            ),
            (
                "Name",
                ["x" * 11, "a"],
                "truncated",
                "'Name': 1 value(s) are longer than the field's 10 UTF-8 bytes. "
                f"Examples: ['{'x' * 11}']",
            ),
            (
                "EventDate",
                ["03/05/2024", "2024-03-06"],
                "non_iso",
                "'EventDate': 1 value(s) aren't ISO 8601 (convert them first, "
                "e.g. with pd.to_datetime). Examples: ['03/05/2024']",
            ),
        ],
        ids=["unparseable", "fractional", "too_long", "non_iso_date"],
    )
    def test_describes_the_issue_when_it_stops_a_key_matching(
        self, key_field_defs, field, values, kind, expected
    ):
        source = pd.Series(values, name=field)
        issue = CoercionIssue(field, kind, pd.Series([True, False]))

        problems = _column_problems(source, key_field_defs[field], [issue])

        assert [str(problem) for problem in problems] == [expected]

    def test_describes_nulls_when_a_key_is_null(self, key_field_defs):
        source = pd.Series([None, "a"], name="Name")

        problems = _column_problems(source, key_field_defs["Name"], [])

        assert [str(problem) for problem in problems] == [
            "'Name': 1 value(s) are null."
        ]

    def test_returns_no_problems_when_the_only_issue_is_a_naive_datetime(
        self, key_field_defs
    ):
        source = pd.Series(pd.to_datetime(["2024-03-05"]), name="EventDate")
        issue = CoercionIssue("EventDate", "naive", pd.Series([True]))

        problems = _column_problems(source, key_field_defs["EventDate"], [issue])

        assert problems == []


class TestDuplicateProblem:
    @pytest.mark.parametrize(
        "statuses",
        [[5, 5, 6], [5, 5, 5]],
        ids=["key_twice", "key_three_times"],
    )
    def test_counts_one_key_when_its_rows_share_it(self, statuses):
        keys = pd.DataFrame({"Status": statuses})

        problem = _duplicate_problem(keys, [])

        assert str(problem) == "['Status']: 1 key(s) are duplicated. Examples: [(5,)]"

    def test_returns_none_when_the_shared_rows_already_have_a_problem(self):
        keys = pd.DataFrame({"Name": [None, None]})
        nulls = _KeyProblem(
            "'Name'", pd.Series([True, True]), 2, "value(s) are null", []
        )

        problem = _duplicate_problem(keys, [nulls])

        assert problem is None

    def test_returns_none_when_joined_values_would_collide(self):
        keys = pd.DataFrame({"A": ["a||b", "a"], "B": ["c", "b||c"]})

        problem = _duplicate_problem(keys, [])

        assert problem is None

    def test_counts_distinct_keys_and_shows_five_when_more_are_shared(self):
        keys = pd.DataFrame({"Status": [1, 2, 3, 4, 5, 6, 7] * 2})

        problem = _duplicate_problem(keys, [])

        assert str(problem) == (
            "['Status']: 7 key(s) are duplicated. "
            "Examples: [(1,), (2,), (3,), (4,), (5,)]"
        )


class TestCanonicalizeHashes:
    def test_converts_to_strings_when_hashes_are_written_differently(
        self, key_field_defs
    ):
        source = pd.Series([123, "123", "a1"], index=[10, 20, 30])

        hashes, problems = canonicalize_hashes(source, key_field_defs["RowHash"])

        assert hashes.to_dict() == {10: "123", 20: "123", 30: "a1"}
        assert problems == []

    def test_keeps_nulls_without_problems_when_a_hash_is_null(self, key_field_defs):
        source = pd.Series([None, float("nan")])

        hashes, problems = canonicalize_hashes(source, key_field_defs["RowHash"])

        assert hashes.tolist() == [None, None]
        assert problems == []

    def test_describes_hashes_longer_than_the_field_when_they_would_be_cut(
        self, key_field_defs
    ):
        source = pd.Series(["a" * 9, "ok", "b" * 10])

        _, problems = canonicalize_hashes(source, key_field_defs["RowHash"])

        assert problems == [
            "'RowHash': 2 value(s) are longer than the field's 8 UTF-8 bytes. "
            "Examples: ['aaaaaaaaa', 'bbbbbbbbbb']"
        ]


class TestCanonicalizeKeys:
    def test_lists_problems_by_column_then_duplicates_when_keys_cannot_match(
        self, key_fields_result
    ):
        df = pd.DataFrame({"Status": ["5", 5, "abc"], "Name": ["a", "a", None]})

        keys, problems = canonicalize_keys(df, key_fields_result)

        assert keys.to_dict("list") == {
            "Status": [5, 5, None],
            "Name": ["a", "a", None],
        }
        assert problems == [
            "'Status': 1 value(s) can't be converted to Integer. Examples: ['abc']",
            "'Name': 1 value(s) are null.",
            "['Status', 'Name']: 1 key(s) are duplicated. Examples: [(5, 'a')]",
        ]

    def test_keeps_the_index_when_converting(self, key_fields_result):
        df = pd.DataFrame({"Status": ["5", "6"]}, index=[10, 20])

        keys, _ = canonicalize_keys(df, key_fields_result)

        assert keys["Status"].to_dict() == {10: 5, 20: 6}

    def test_returns_empty_keys_when_the_frame_is_empty(self, key_fields_result):
        columns = ["Status", "AssetID", "EventDate", "EventDay"]
        df = pd.DataFrame({name: pd.Series([], dtype=object) for name in columns})

        keys, problems = canonicalize_keys(df, key_fields_result)

        assert keys.empty
        assert list(keys.columns) == columns
        assert problems == []

    def test_does_not_warn_when_keys_have_problems(self, key_fields_result):
        df = pd.DataFrame(
            {
                "Status": ["abc", 5.7],
                "Name": ["x" * 11, None],
                "EventDate": pd.to_datetime(["2024-03-05", "2024-03-06"]),
            }
        )

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            _, problems = canonicalize_keys(df, key_fields_result)

        assert len(problems) == 4


class TestKeyWhereClause:
    @pytest.mark.parametrize(
        "field,values,expected",
        [
            ("OBJECTID", [5, 6], "OBJECTID IN (5, 6)"),
            ("Status", [5], "Status IN (5)"),
            ("Name", ["O'Brien"], "Name IN ('O''Brien')"),
            ("AssetID", ["{ABCD}"], "AssetID IN ('{ABCD}')"),
            ("EventDay", ["2024-03-05"], "EventDay IN (DATE '2024-03-05')"),
            (
                "EventDate",
                [1709646330000],
                "EventDate BETWEEN TIMESTAMP '2024-03-04 23:45:30'"
                " AND TIMESTAMP '2024-03-06 03:45:30'",
            ),
        ],
        ids=["oid", "integer", "string_with_quote", "guid", "date_only", "date"],
    )
    def test_renders_one_predicate_when_the_key_has_one_field(
        self, key_fields_result, field, values, expected
    ):
        keys = pd.DataFrame({field: pd.Series(values, dtype=object)})

        where = key_where_clause(keys, key_fields_result)

        assert where == expected

    def test_ands_one_predicate_per_field_when_the_key_is_composite(
        self, key_fields_result
    ):
        keys = pd.DataFrame({"Status": [5, 6], "Name": ["a", "b"]}, dtype=object)

        where = key_where_clause(keys, key_fields_result)

        assert where == "Status IN (5, 6) AND Name IN ('a', 'b')"

    def test_lists_a_value_once_when_rows_repeat_it(self, key_fields_result):
        keys = pd.DataFrame({"Status": [5, 5, 6]}, dtype=object)

        where = key_where_clause(keys, key_fields_result)

        assert where == "Status IN (5, 6)"

    @pytest.mark.parametrize(
        "field,values,expected",
        [
            (
                "EventDate",
                [1709646330000, 1709743530000],
                "EventDate BETWEEN TIMESTAMP '2024-03-04 23:45:30'"
                " AND TIMESTAMP '2024-03-07 06:45:30'",
            ),
            (
                "EventDate",
                [1709750730000, 1709646330000],
                "(EventDate BETWEEN TIMESTAMP '2024-03-04 23:45:30'"
                " AND TIMESTAMP '2024-03-06 03:45:30'"
                " OR EventDate BETWEEN TIMESTAMP '2024-03-06 04:45:30'"
                " AND TIMESTAMP '2024-03-07 08:45:30')",
            ),
            (
                "LoggedAt",
                [1709646330250],
                "LoggedAt BETWEEN TIMESTAMP '2024-03-04 23:45:30'"
                " AND TIMESTAMP '2024-03-06 03:45:31'",
            ),
            (
                "EventDate",
                [-2000],
                "EventDate BETWEEN TIMESTAMP '1969-12-31 09:59:58'"
                " AND TIMESTAMP '1970-01-01 13:59:58'",
            ),
        ],
        ids=[
            "within_28_hours_merge",
            "further_apart_or_in_time_order",
            "ms_key_floors_start_and_ceils_end",
            "before_1970",
        ],
    )
    def test_renders_ranges_14_hours_either_side_when_keys_are_dates(
        self, key_fields_result, field, values, expected
    ):
        keys = pd.DataFrame({field: pd.Series(values, dtype=object)})

        where = key_where_clause(keys, key_fields_result)

        assert where == expected

    def test_passes_date_literal_validation_when_the_key_mixes_types(
        self, key_fields_result
    ):
        keys = pd.DataFrame(
            {
                "Name": ["a", "b"],
                "EventDay": ["2024-03-05", "2024-03-06"],
                "EventDate": [1709646330000, 1709750730000],
                "LoggedAt": [1709646330250, 1709646331250],
            },
            dtype=object,
        )
        where = key_where_clause(keys, key_fields_result)

        validate_date_literals(where, key_fields_result)
