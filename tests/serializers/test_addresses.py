import numpy as np
import pandas as pd
import pytest

from archibald.exceptions import InvalidParameterError
from archibald.serializers._addresses import (
    _is_alpha_only,
    _is_empty,
    _is_intersection,
    _is_numeric_only,
    _is_po_box,
    clean_text,
    normalize_address,
    screen_address,
)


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


class TestScreenAddress:
    @pytest.mark.parametrize(
        "address, rule, reason",
        [
            ("", "empty", "Address is blank."),
            (
                "PO Box 791",
                "po_box",
                "Address is a PO box or other mail-only address.",
            ),
            ("1777", "numeric_only", "Address is only a number."),
            (
                "Broadway, Boulder",
                "alpha_only",
                "Address has no number and isn't an intersection.",
            ),
        ],
        ids=["empty", "po-box", "numeric-only", "alpha-only"],
    )
    def test_returns_rule_and_reason_when_rule_applies(self, address, rule, reason):
        result = screen_address(
            address, [rule], street_field="Address", connectors=["&", "and"]
        )

        assert result == (rule, reason)

    def test_returns_first_rule_in_fixed_order_when_two_apply(self):
        result = screen_address(
            "General Delivery, Boulder",
            ["alpha_only", "po_box"],
            street_field="Address",
            connectors=["&", "and"],
        )

        assert result is not None
        assert result[0] == "po_box"

    @pytest.mark.parametrize(
        "rules", [(), ("empty",)], ids=["no-rules", "another-rule"]
    )
    def test_returns_none_when_matching_rule_is_not_chosen(self, rules):
        result = screen_address(
            "PO Box 791", rules, street_field="Address", connectors=["&", "and"]
        )

        assert result is None

    @pytest.mark.parametrize(
        "address, expected",
        [
            ({"Street": "Broadway", "ZIP": "80302"}, "alpha_only"),
            ({"Street": "1777 Broadway", "City": "Boulder"}, None),
            ({"City": "Boulder"}, None),
            ({}, "empty"),
        ],
        ids=["street-applies", "only-city-applies", "no-street", "no-fields"],
    )
    def test_screens_only_the_street_when_address_is_fields(self, address, expected):
        result = screen_address(
            address,
            ["empty", "po_box", "numeric_only", "alpha_only"],
            street_field="Street",
            connectors=["&", "and"],
        )

        assert (result and result[0]) == expected


class TestIsAlphaOnly:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("Broadway, Boulder, CO", True),
            ("1777 Broadway", False),
            ("Broadway, Boulder, CO 80302", False),
            ("Broadway and Pearl St", False),  # Intersection but should not count
            ("", False),
        ],
        ids=["street", "house-number", "street-with-zip", "intersection", "blank"],
    )
    def test_returns_whether_text_lacks_a_number_when_checked(self, text, expected):
        result = _is_alpha_only(text, ["&", "and"])

        assert result is expected


class TestIsEmpty:
    @pytest.mark.parametrize(
        "address, expected",
        [
            ("", True),
            ({}, True),
            ("1777 Broadway", False),
            ({"City": "Boulder"}, False),
        ],
        ids=["blank-text", "no-fields", "text", "fields"],
    )
    def test_returns_whether_address_is_blank_when_checked(self, address, expected):
        result = _is_empty(address)

        assert result is expected


class TestIsIntersection:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("Broadway & Pearl St", True),
            ("Broadway&Pearl St", True),
            ("Broadway | Pearl St", True),
            ("Broadway AND Pearl St", True),
            ("Broadway at Pearl St", True),
            ("Flatiron Pkwy", False),
            ("Grand Ave", False),
        ],
        ids=[
            "symbol",
            "symbol-without-spaces",
            "regex-symbol",
            "word-in-capitals",
            "word",
            "at-inside-a-word",
            "and-inside-a-word",
        ],
    )
    def test_returns_whether_text_has_a_connector_when_checked(self, text, expected):
        result = _is_intersection(text, ["&", "@", "|", "and", "at"])

        assert result is expected

    def test_returns_false_when_locator_does_not_list_the_connector(self):
        result = _is_intersection("Broadway at Pearl St", ["&", "and"])

        assert result is False


class TestIsNumericOnly:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("1777", True),
            ("303441", True),
            ("80302", False),
            ("803021234", False),
            ("80302-1234", False),
            ("1777 Broadway", False),
            ("", False),
        ],
        ids=[
            "house-number",
            "six-digits",
            "zip",
            "zip-plus-4",
            "zip-plus-4-hyphen",
            "address",
            "blank",
        ],
    )
    def test_returns_whether_text_is_a_bare_number_when_checked(self, text, expected):
        result = _is_numeric_only(text)

        assert result is expected


class TestIsPoBox:
    @pytest.mark.parametrize(
        "text",
        [
            "PO Box 791, Boulder, CO",
            "p.o. box 791",
            "P. O. Box 791",
            "POBox791",
            "PO Box A",
            "POB 791",
            "P.O.B. 791",
            "Post Office Box A",
            "Box #12",
            "Box No. 12",
            "1777 Broadway PMB 12",
            "RR 2 Box 15",
            "HC 1 Box 3",
            "General Delivery, Boulder",
        ],
        ids=[
            "po-box",
            "lower-case-dots",
            "dots-and-spaces",
            "no-spaces",
            "lettered-box",
            "pob",
            "pob-dots",
            "post-office-box",
            "numbered-box",
            "box-no",
            "pmb-with-street",
            "rural-route",
            "highway-contract",
            "general-delivery",
        ],
    )
    def test_returns_true_when_text_is_mail_only(self, text):
        result = _is_po_box(text)

        assert result is True

    @pytest.mark.parametrize(
        "text",
        [
            "1777 Broadway",
            "1777 Boxelder St",
            "100 Box Canyon Rd",
            "12 Pobst Ave",
            "123 Rural Rd",
            "",
        ],
        ids=[
            "street",
            "box-starts-a-word",
            "box-in-a-street-name",
            "pob-starts-a-word",
            "rural-in-a-street-name",
            "blank",
        ],
    )
    def test_returns_false_when_text_is_a_street_address(self, text):
        result = _is_po_box(text)

        assert result is False
