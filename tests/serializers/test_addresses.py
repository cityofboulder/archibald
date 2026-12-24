import numpy as np
import pandas as pd
import pytest

from archibald.exceptions import InvalidParameterError
from archibald.serializers._addresses import clean_text, normalize_address


class TestCleanText:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("1777 Broadway, Boulder, CO", "1777 Broadway, Boulder, CO"),
            ("  1777  Broadway ", "1777 Broadway"),
            ("1777 Broadway\r\nBoulder, CO", "1777 Broadway Boulder, CO"),
            ("1777\u00a0Broadway", "1777 Broadway"),
            ("1777\u200b Broadway", "1777 Broadway"),
            ("1777 Broad\u00adway", "1777 Broadway"),
            ("\ufeff1777 Broadway", "1777 Broadway"),
            ("1777\x08Broadway", "1777 Broadway"),
            ("1777 Broadway\x00", "1777 Broadway"),
            ("\u200b\x00 ", ""),
        ],
        ids=[
            "already-clean",
            "extra-spaces",
            "line-break",
            "non-breaking-space",
            "zero-width-space",
            "soft-hyphen",
            "byte-order-mark",
            "control-between-words",
            "control-at-end",
            "only-invisible",
        ],
    )
    def test_removes_invisible_characters_when_present(self, text, expected):
        result = clean_text(text)

        assert result == expected

    @pytest.mark.parametrize(
        "text",
        [
            "\u201c1777 Broadway\u201d",
            "1777 Broad\ufffdway",
            "1777 Ca\u00f1on Blvd",
            "\u0646\u06cc\u200c\u0627",
        ],
        ids=["curly-quotes", "replacement-character", "accent", "joiner"],
    )
    def test_keeps_text_unchanged_when_characters_are_meaningful(self, text):
        result = clean_text(text)

        assert result == text


class TestNormalizeAddress:
    @pytest.mark.parametrize(
        "address, expected",
        [
            ("1777\u200b  Broadway, Boulder ", "1777 Broadway, Boulder"),
            ("   ", ""),
        ],
        ids=["stray-characters", "blank"],
    )
    def test_returns_cleaned_text_when_address_is_one_line(self, address, expected):
        result = normalize_address(address)

        assert result == expected

    @pytest.mark.parametrize(
        "value, expected",
        [
            ("1777\u200b  Broadway ", "1777 Broadway"),
            ("02134", "02134"),
            (80302, "80302"),
            (np.int64(80302), "80302"),
            (80302.0, "80302"),
            (np.float64(80302.0), "80302"),
            (1777.5, "1777.5"),
        ],
        ids=[
            "stray-characters",
            "leading-zero",
            "int",
            "numpy-int",
            "whole-float",
            "numpy-whole-float",
            "fractional-float",
        ],
    )
    def test_returns_field_as_text_when_value_is_given(self, value, expected):
        result = normalize_address({"Address": value})

        assert result == {"Address": expected}

    @pytest.mark.parametrize(
        "value",
        [None, float("nan"), pd.NA, "", "  "],
        ids=["none", "nan", "pandas-na", "empty", "whitespace"],
    )
    def test_drops_field_when_value_is_missing(self, value):
        result = normalize_address({"Address": "1777 Broadway", "City": value})

        assert result == {"Address": "1777 Broadway"}

    @pytest.mark.parametrize(
        "address, message",
        [
            (None, "must be a str or a mapping of address fields, got NoneType"),
            (
                ["1777 Broadway"],
                "must be a str or a mapping of address fields, got list",
            ),
            ({0: "1777 Broadway"}, "field names must be str, got 0"),
            ({"City": True}, "'City' must be a str or a number, got True"),
            ({"City": ["Boulder"]}, "'City' must be a str or a number, got"),
        ],
        ids=["none", "list", "int-field-name", "bool-value", "list-value"],
    )
    def test_raises_when_address_is_not_usable(self, address, message):
        with pytest.raises(InvalidParameterError, match=message):
            normalize_address(address)
