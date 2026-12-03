"""Tests for StatisticsResult."""

import dataclasses

import pandas as pd


class TestToFrame:
    def test_orders_columns_by_fields_when_row_keys_differ(
        self, grouped_statistics_result
    ):
        result = grouped_statistics_result.to_frame()

        assert list(result.columns) == ["Status", "n"]
        assert result.to_dict("records") == [
            {"Status": 1, "n": 2},
            {"Status": 0, "n": 3},
        ]

    def test_returns_empty_frame_with_field_columns_when_no_rows(
        self, grouped_statistics_result
    ):
        empty = dataclasses.replace(grouped_statistics_result, rows=[])

        result = empty.to_frame(parse_dtypes=True)

        assert result.empty
        assert list(result.columns) == ["Status", "n"]

    def test_parses_dtypes_when_parse_dtypes_true(self, grouped_statistics_result):
        result = grouped_statistics_result.to_frame(parse_dtypes=True)

        assert result["Status"].dtype == pd.Int32Dtype()
        assert result["n"].dtype == pd.Int32Dtype()

    def test_replaces_group_codes_with_names_when_apply_coded_values_true(
        self, grouped_statistics_result
    ):
        coded = dataclasses.replace(grouped_statistics_result, apply_coded_values=True)

        result = coded.to_frame()

        assert result["Status"].tolist() == ["Active", "Inactive"]
