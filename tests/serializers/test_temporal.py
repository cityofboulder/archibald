"""Tests for the temporal helpers in _temporal.py."""

from __future__ import annotations

import pandas as pd
import pytest

from archibald.serializers._temporal import round_epoch_ms, round_time_only


class TestRoundEpochMs:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (1_709_646_330_250, 1_709_646_330_000),
            (1_709_646_330_499, 1_709_646_330_000),
            (1_709_646_330_500, 1_709_646_331_000),
            (1_709_683_199_999, 1_709_683_200_000),
            (1_709_646_330_000, 1_709_646_330_000),
            (-1_500, -1_000),
            (None, None),
        ],
        ids=[
            "250-down",
            "499-down",
            "500-up",
            "999-next-day",
            "whole-second-unchanged",
            "pre-1970-half-toward-later",
            "none-kept",
        ],
    )
    def test_round_epoch_ms_rounds_half_up_when_value_given(self, value, expected):
        ms = pd.Series([value], dtype=object)

        result = round_epoch_ms(ms)

        assert result.tolist() == [expected]

    def test_round_epoch_ms_returns_python_ints_when_values_present(self):
        ms = pd.Series([1_709_646_330_500, None], dtype=object)

        result = round_epoch_ms(ms)

        assert result.dtype == object
        assert type(result.iloc[0]) is int

    def test_round_epoch_ms_keeps_index_when_index_is_not_default(self):
        ms = pd.Series([1_250, 1_500], index=[7, 3], dtype=object)

        result = round_epoch_ms(ms)

        assert result.index.tolist() == [7, 3]


class TestRoundTimeOnly:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("13:45:30.250", "13:45:30"),
            ("13:45:30.499", "13:45:30"),
            ("13:45:30.500", "13:45:31"),
            ("23:59:59.500", "00:00:00"),
            ("13:45:30", "13:45:30"),
        ],
        ids=[
            "250-down",
            "499-down",
            "500-up",
            "wraps-past-midnight",
            "whole-second-unchanged",
        ],
    )
    def test_round_time_only_rounds_half_up_when_value_given(self, value, expected):
        text = pd.Series([value], dtype=object)

        result = round_time_only(text)

        assert result.tolist() == [expected]

    def test_round_time_only_keeps_null_when_value_missing(self):
        text = pd.Series(["13:45:30.500", None], dtype=object)

        result = round_time_only(text)

        assert result.iloc[0] == "13:45:31"
        assert pd.isna(result.iloc[1])

    def test_round_time_only_keeps_index_when_index_is_not_default(self):
        text = pd.Series(["13:45:30.250", "13:45:30.500"], index=[7, 3], dtype=object)

        result = round_time_only(text)

        assert result.index.tolist() == [7, 3]
