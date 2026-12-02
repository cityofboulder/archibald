"""Tests for serializers._date_literals."""

from __future__ import annotations

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.models import FieldsResult
from archibald.serializers._date_literals import (
    ESRI_DATE_TYPE_KEYWORDS,
    matches_literal_format,
    validate_date_literals,
)


class TestAllowedKeywordsPerType:
    @pytest.mark.parametrize(
        "esri_type, expected_keywords",
        [
            ("esriFieldTypeDate", {"DATE", "TIMESTAMP"}),
            ("esriFieldTypeDateOnly", {"DATE"}),
            ("esriFieldTypeTimeOnly", {"TIME"}),
            ("esriFieldTypeTimestampOffset", {"TIMESTAMP"}),
        ],
        ids=["date", "date-only", "time-only", "timestamp-offset"],
    )
    def test_type_allows_expected_keywords(self, esri_type, expected_keywords):
        assert set(ESRI_DATE_TYPE_KEYWORDS[esri_type]) == expected_keywords


class TestMatchesLiteralFormat:
    @pytest.mark.parametrize(
        "esri_type, keyword, value",
        [
            ("esriFieldTypeDate", "DATE", "2018-06-05"),
            ("esriFieldTypeDate", "TIMESTAMP", "2018-06-05 14:35:00"),
            ("esriFieldTypeDateOnly", "DATE", "2018-06-05"),
            ("esriFieldTypeTimeOnly", "TIME", "14:35:00"),
            ("esriFieldTypeTimestampOffset", "TIMESTAMP", "2018-06-05 14:35:00 -08:00"),
            ("esriFieldTypeTimestampOffset", "TIMESTAMP", "2018-06-05 14:35:00 +05:30"),
        ],
        ids=[
            "date-value",
            "timestamp-value",
            "date-only-value",
            "time-only-value",
            "timestamp-offset-negative",
            "timestamp-offset-positive",
        ],
    )
    def test_accepts_valid_value(self, esri_type, keyword, value):
        assert matches_literal_format(value, esri_type, keyword)

    @pytest.mark.parametrize(
        "esri_type, keyword, value",
        [
            ("esriFieldTypeDate", "DATE", "06/05/2018"),
            ("esriFieldTypeDate", "TIMESTAMP", "2018-06-05"),
            ("esriFieldTypeDateOnly", "DATE", "2018-6-5"),
            ("esriFieldTypeTimeOnly", "TIME", "2:35 PM"),
            ("esriFieldTypeTimestampOffset", "TIMESTAMP", "2018-06-05 14:35:00"),
        ],
        ids=[
            "date-wrong-format",
            "timestamp-missing-time",
            "date-only-unpadded",
            "time-only-not-24h",
            "timestamp-offset-missing-offset",
        ],
    )
    def test_rejects_wrong_shape(self, esri_type, keyword, value):
        assert not matches_literal_format(value, esri_type, keyword)

    @pytest.mark.parametrize(
        "esri_type, keyword, value",
        [
            ("esriFieldTypeDate", "DATE", "2020-13-01"),
            ("esriFieldTypeDate", "DATE", "2020-01-32"),
            ("esriFieldTypeTimeOnly", "TIME", "25:00:00"),
            ("esriFieldTypeTimeOnly", "TIME", "10:61:00"),
        ],
        ids=[
            "month-out-of-range",
            "day-out-of-range",
            "hour-out-of-range",
            "minute-out-of-range",
        ],
    )
    def test_rejects_correctly_shaped_but_invalid_calendar_value(
        self, esri_type, keyword, value
    ):
        assert not matches_literal_format(value, esri_type, keyword)


class TestValidateDateLiterals:
    @pytest.mark.parametrize(
        "where",
        [
            "Status = 1",
            "EventDate = DATE '2020-01-01'",
            "EventDate = TIMESTAMP '2020-01-01 10:00:00'",
            "EventDate BETWEEN DATE '2020-01-01' AND DATE '2020-01-05'",
            "EventDate NOT BETWEEN DATE '2020-01-01' AND DATE '2020-01-05'",
            "EventDate IN (DATE '2020-01-01', DATE '2020-01-02')",
            "EventDate NOT IN (DATE '2020-01-01')",
            "Name = '2020-01-01'",
        ],
        ids=[
            "no_date_field_referenced",
            "date_keyword",
            "timestamp_keyword",
            "between_valid",
            "not_between_valid",
            "in_list_valid",
            "not_in_list_valid",
            "string_field_resembling_date_ignored",
        ],
    )
    def test_passes_for_valid_where_clauses(self, fields_result, where):
        result = validate_date_literals(where, fields_result)

        assert result is None

    @pytest.mark.parametrize(
        "where, match",
        [
            ("EventDate = '2020-01-01'", "bare string literal"),
            ("EventDate = DATE '01/01/2020'", "malformed DATE literal"),
            ("EventDate = TIMESTAMP '2020-01-01'", "malformed TIMESTAMP literal"),
            (
                "EventDate BETWEEN DATE '2020/01/01' AND DATE '2020-01-05'",
                "malformed DATE literal",
            ),
            (
                "EventDate BETWEEN '2020-01-01' AND DATE '2020-01-05'",
                "bare string literal",
            ),
            (
                "EventDate NOT BETWEEN DATE '2020-01-01' AND DATE '2020/01/05'",
                "malformed DATE literal",
            ),
            (
                "EventDate IN (DATE '2020-01-01', DATE '2020/01/02')",
                "malformed DATE literal",
            ),
            (
                "EventDate IN (DATE '2020-01-01', '2020-01-02')",
                "bare string literal",
            ),
            (
                "EventDate NOT IN (DATE '2020/01/01')",
                "malformed DATE literal",
            ),
            ("EventDate = TIME '14:35:00'", "does not support the 'TIME' keyword"),
        ],
        ids=[
            "bare_literal",
            "malformed_date_format",
            "timestamp_missing_time",
            "between_first_literal_malformed",
            "between_first_literal_bare",
            "not_between_second_literal_malformed",
            "in_list_contains_malformed_literal",
            "in_list_contains_bare_literal",
            "not_in_list_contains_malformed_literal",
            "wrong_keyword_for_field_type",
        ],
    )
    def test_raises_for_invalid_where_clauses(self, fields_result, where, match):
        with pytest.raises(InvalidParameterError, match=match):
            validate_date_literals(where, fields_result)

    @pytest.mark.parametrize(
        "fields, where, match",
        [
            (
                FieldsResult(
                    fields=[{"name": "EventDateOnly", "type": "esriFieldTypeDateOnly"}]
                ),
                "EventDateOnly = TIMESTAMP '2020-01-01 10:00:00'",
                "does not support the 'TIMESTAMP' keyword",
            ),
            (
                FieldsResult(
                    fields=[{"name": "EventTimeOnly", "type": "esriFieldTypeTimeOnly"}]
                ),
                "EventTimeOnly = DATE '2020-01-01'",
                "does not support the 'DATE' keyword",
            ),
            (
                FieldsResult(
                    fields=[
                        {
                            "name": "EventTsOffset",
                            "type": "esriFieldTypeTimestampOffset",
                        }
                    ]
                ),
                "EventTsOffset = TIMESTAMP '2020-01-01 10:00:00'",
                "malformed TIMESTAMP literal",
            ),
        ],
        ids=[
            "dateonly_given_timestamp_keyword",
            "timeonly_given_date_keyword",
            "timestamp_offset_missing_offset",
        ],
    )
    def test_raises_for_invalid_literal_when_field_has_other_date_type(
        self, fields, where, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            validate_date_literals(where, fields)
