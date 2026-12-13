"""Tests for portal._search_query."""

import re
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.portal._search_query import build_search_query


class TestBuildSearchQuery:
    def test_returns_empty_string_when_every_argument_is_none(self):
        result = build_search_query()

        assert result == ""

    def test_joins_clauses_with_and_when_every_argument_is_given(self):
        result = build_search_query(
            "osmp",
            title="trails",
            exclude="draft",
            tags="bike",
            exclude_tags="archive",
            owner="jdoe",
            types="Map Service",
            created_after=date(2024, 1, 1),
            modified_before=date(2026, 1, 1),
        )

        assert result == (
            '(("osmp")) AND title:(("trails")) AND NOT (("draft")) '
            'AND tags:("bike") AND NOT tags:("archive") AND owner:("jdoe") '
            'AND type:("Map Service") '
            "AND created:[1704067200000 TO 253402300799000] "
            "AND modified:[0 TO 1767225599999]"
        )


class TestWordsClauses:
    @pytest.mark.parametrize(
        "argument,prefix",
        [("text", ""), ("title", "title:"), ("exclude", "NOT ")],
        ids=["text", "title", "exclude"],
    )
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("trails", '(("trails"))'),
            ("bike  lanes", '(("bike" "lanes"))'),
            (("bike lanes", "trails"), '(("bike" "lanes") OR ("trails"))'),
            (["trails"], '(("trails"))'),
            ('say "trails"', r'(("say" "\"trails\""))'),
            (r"osmp\trails", r'(("osmp\\trails"))'),
            ("trails AND osmp:bike?", '(("trails" "AND" "osmp:bike?"))'),
            ('x") OR ("y', r'(("x\")" "OR" "(\"y"))'),
            ("trails && osmp", '(("trails" "osmp"))'),
            ("sendero peatón", '(("sendero" "peatón"))'),
        ],
        ids=[
            "one_word",
            "several_words",
            "several_values",
            "list",
            "quotes",
            "backslash",
            "search_syntax",
            "clause_injection",
            "punctuation_word_dropped",
            "accented",
        ],
    )
    def test_quotes_each_word_when_argument_takes_words(
        self, argument, prefix, value, expected
    ):
        result = build_search_query(**{argument: value})

        assert result == prefix + expected


class TestValuesClauses:
    @pytest.mark.parametrize(
        "argument,prefix",
        [
            ("tags", "tags:"),
            ("exclude_tags", "NOT tags:"),
            ("owner", "owner:"),
            ("types", "type:"),
        ],
        ids=["tags", "exclude_tags", "owner", "types"],
    )
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("open space", '("open space")'),
            (("open space", "bike"), '("open space" OR "bike")'),
            ('x") OR ("y', r'("x\") OR (\"y")'),
        ],
        ids=["one_value", "several_values", "clause_injection"],
    )
    def test_quotes_each_value_whole_when_argument_takes_values(
        self, argument, prefix, value, expected
    ):
        result = build_search_query(**{argument: value})

        assert result == prefix + expected


class TestInvalidValues:
    @pytest.mark.parametrize(
        "argument",
        ["text", "title", "exclude", "tags", "exclude_tags", "owner", "types"],
        ids=["text", "title", "exclude", "tags", "exclude_tags", "owner", "types"],
    )
    @pytest.mark.parametrize(
        "value,message",
        [
            ("", "Invalid {} value ''"),
            ("  ", "Invalid {} value '  '"),
            ("?", "Invalid {} value '?'"),
            (("trails", "&&"), "Invalid {} value '&&'"),
            ((), "{} is empty"),
        ],
        ids=["empty", "blank", "punctuation", "one_bad_of_several", "empty_sequence"],
    )
    def test_raises_invalid_parameter_error_when_nothing_to_search_for(
        self, argument, value, message
    ):
        with pytest.raises(
            InvalidParameterError, match="^" + re.escape(message.format(argument))
        ):
            build_search_query(**{argument: value})


@pytest.mark.parametrize("field", ["created", "modified"], ids=["created", "modified"])
class TestDateClauses:
    @pytest.mark.parametrize(
        "after,before,expected",
        [
            (date(2025, 1, 1), None, "[1735689600000 TO 253402300799000]"),
            (None, date(2026, 1, 1), "[0 TO 1767225599999]"),
            (date(2025, 1, 1), date(2026, 1, 1), "[1735689600000 TO 1767225599999]"),
            ("2025-01-01", "2026-01-01", "[1735689600000 TO 1767225599999]"),
            ("2025-01-01", date(2026, 1, 1), "[1735689600000 TO 1767225599999]"),
        ],
        ids=["after_only", "before_only", "both", "strings", "string_and_date"],
    )
    def test_includes_after_and_leaves_out_before_when_dates_are_given(
        self, field, after, before, expected
    ):
        result = build_search_query(
            **{f"{field}_after": after, f"{field}_before": before}
        )

        assert result == f"{field}:{expected}"

    @pytest.mark.parametrize(
        "value,expected_ms",
        [
            (datetime(2025, 1, 1, 8, tzinfo=UTC), 1735718400000),
            (
                datetime(2025, 1, 1, 1, tzinfo=timezone(timedelta(hours=-7))),
                1735718400000,
            ),
            (datetime(2025, 1, 1, 8, 0, 0, 1, tzinfo=UTC), 1735718400001),
        ],
        ids=["utc", "other_time_zone", "microsecond_rounds_up"],
    )
    def test_converts_to_epoch_ms_when_datetime_has_time_zone(
        self, field, value, expected_ms
    ):
        result = build_search_query(**{f"{field}_after": value})

        assert result == f"{field}:[{expected_ms} TO 253402300799000]"

    @pytest.mark.parametrize("bound", ["after", "before"], ids=["after", "before"])
    @pytest.mark.parametrize(
        "value,message",
        [
            ("2025-1-1", "Invalid {} value '2025-1-1': expected 'YYYY-MM-DD'"),
            ("2025-02-30", "Invalid {} value '2025-02-30': expected 'YYYY-MM-DD'"),
            (
                "2025-01-01 08:00:00",
                "Invalid {} value '2025-01-01 08:00:00': expected 'YYYY-MM-DD'",
            ),
            (datetime(2025, 1, 1), "{} has no time zone"),
        ],
        ids=["unpadded", "not_a_real_date", "string_with_time", "naive_datetime"],
    )
    def test_raises_invalid_parameter_error_when_date_is_invalid(
        self, field, bound, value, message
    ):
        argument = f"{field}_{bound}"

        with pytest.raises(
            InvalidParameterError, match="^" + re.escape(message.format(argument))
        ):
            build_search_query(**{argument: value})

    @pytest.mark.parametrize(
        "after",
        [date(2025, 1, 1), date(2025, 1, 2)],
        ids=["equal", "later"],
    )
    def test_raises_invalid_parameter_error_when_after_is_not_before_before(
        self, field, after
    ):
        with pytest.raises(
            InvalidParameterError,
            match=rf"^{field}_after \({after}\) must be earlier than {field}_before",
        ):
            build_search_query(
                **{f"{field}_after": after, f"{field}_before": date(2025, 1, 1)}
            )
