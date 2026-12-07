"""Tests for StatisticSpec."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.models.statistics import StatisticSpec


class TestStatisticSpec:
    @pytest.mark.parametrize(
        "args,expected_value,expected_order",
        [
            (("Score", "avg"), None, "asc"),
            (("Score", "percentile_continuous", 0.9), 0.9, "asc"),
            (("Name", "percentile_discrete", 0, "desc"), 0, "desc"),
            (("Score", "percentile_continuous", 1), 1, "asc"),
        ],
        ids=["basic", "percentile_default_order", "percentile_desc_at_0", "at_1"],
    )
    def test_builds_spec_when_args_are_valid(
        self, args, expected_value, expected_order
    ):
        spec = StatisticSpec("x", *args)

        assert (spec.value, spec.order) == (expected_value, expected_order)

    @pytest.mark.parametrize(
        "statistic,expected",
        [
            ("count", False),
            ("max", False),
            ("percentile_continuous", True),
            ("percentile_discrete", True),
        ],
        ids=["count", "max", "continuous", "discrete"],
    )
    def test_is_percentile_true_only_when_statistic_is_a_percentile(
        self, statistic, expected
    ):
        value = 0.5 if expected else None

        spec = StatisticSpec("x", "Score", statistic, value)

        assert spec.is_percentile is expected

    @pytest.mark.parametrize(
        "alias,expected",
        [
            ("mean", ("avg", None, "asc")),
            ("median", ("percentile_discrete", 0.5, "asc")),
        ],
        ids=["mean", "median"],
    )
    def test_resolves_when_statistic_is_an_alias(self, alias, expected):
        spec = StatisticSpec("x", "Score", alias)

        assert (spec.statistic, spec.value, spec.order) == expected

    @pytest.mark.parametrize(
        "args,match",
        [
            (
                ("Score", "percentile_cont", 0.5),
                "did you mean 'percentile_continuous' instead of 'percentile_cont'",
            ),
            (
                ("Score", "PERCENTILE_DISC", 0.5),
                "did you mean 'percentile_discrete' instead of 'PERCENTILE_DISC'",
            ),
            (("Score", "mode"), "Invalid statistic: mode"),
            (("Score", None), "Invalid statistic: None"),
            (("Score", "avg", 0.5), "'avg' takes no value; only percentiles do"),
            (("Score", "mean", 0.5), "'mean' takes no value"),
            (("Score", "median", 0.5), "'median' takes no value"),
            (("Score", "median", "desc"), "'median' takes no value"),
            (
                ("Score", "percentile_continuous"),
                r"needs a value in \[0, 1\], got None",
            ),
            (
                ("Score", "percentile_continuous", 1.5),
                r"needs a value in \[0, 1\], got 1.5",
            ),
            (
                ("Score", "percentile_continuous", -0.1),
                r"needs a value in \[0, 1\], got -0.1",
            ),
            (
                ("Score", "percentile_continuous", True),
                r"needs a value in \[0, 1\], got True",
            ),
            (
                ("Score", "percentile_continuous", "0.9"),
                r"needs a value in \[0, 1\], got '0.9'",
            ),
            (
                ("Score", "percentile_discrete", 0.5, "down"),
                "Invalid order: down",
            ),
        ],
        ids=[
            "esri_name",
            "esri_name_upper",
            "unknown_statistic",
            "none_statistic",
            "value_on_basic",
            "value_on_mean",
            "value_on_median",
            "order_on_median",
            "percentile_without_value",
            "value_above_1",
            "value_below_0",
            "value_bool",
            "value_str",
            "unknown_order",
        ],
    )
    def test_raises_when_args_are_invalid(self, args, match):
        with pytest.raises(InvalidParameterError, match=match):
            StatisticSpec("x", *args)
