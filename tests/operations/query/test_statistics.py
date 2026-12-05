"""Tests for QueryStatisticsOperation."""

import json

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.query import QueryFilter
from tests.helpers import (
    SERVICE_PATH,
    make_response,
    make_specs,
    make_statistics_page,
)


class TestExecute:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "query_filter,group_by,having,expected_extra",
        [
            (QueryFilter(), None, None, {}),
            (
                QueryFilter(where="Score > 1"),
                "Status",
                "COUNT(OBJECTID) > 1",
                {
                    "groupByFieldsForStatistics": "Status",
                    "orderByFields": "Status",
                    "having": "COUNT(OBJECTID) > 1",
                    "havingClause": "COUNT(OBJECTID) > 1",
                },
            ),
        ],
        ids=["ungrouped", "grouped_with_having_and_where"],
    )
    async def test_posts_filter_and_statistics_params(
        self, statistics_op, mock_layer, query_filter, group_by, having, expected_extra
    ):
        mock_layer._client.post.return_value = make_response(
            make_statistics_page([{"n": 1}])
        )

        await statistics_op.execute(
            query_filter,
            specs=make_specs({"n": ("OBJECTID", "count")}),
            group_by=group_by,
            having=having,
        )

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query",
            data={
                "where": query_filter.where,
                "outStatistics": json.dumps(
                    [
                        {
                            "statisticType": "count",
                            "onStatisticField": "OBJECTID",
                            "outStatisticFieldName": "n",
                        }
                    ]
                ),
                **expected_extra,
            },
        )

    @pytest.mark.anyio
    async def test_returns_rows_and_fields_when_grouped(
        self, statistics_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response(
            make_statistics_page(
                [{"n": 2, "Status": 1}],
                fields=[
                    {"name": "n", "type": "esriFieldTypeInteger"},
                    {"name": "Status", "type": "esriFieldTypeInteger"},
                ],
            )
        )

        result = await statistics_op.execute(
            query_filter,
            specs=make_specs({"n": ("OBJECTID", "count")}),
            group_by="Status",
            having=None,
        )

        assert result.rows == [{"n": 2, "Status": 1}]
        assert result.fields.names == ["Status", "n"]
        assert result.apply_coded_values is False

    @pytest.mark.anyio
    async def test_restores_requested_names_when_server_renames_group_by_fields(
        self, joined_statistics_op, joined_fields_result, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response(
            make_statistics_page(
                [{"b_HANDSHAKE": "Y", "n": 4}],
                fields=[
                    {"name": "b_HANDSHAKE", "type": "esriFieldTypeString"},
                    {"name": "n", "type": "esriFieldTypeInteger"},
                ],
            )
        )

        result = await joined_statistics_op.execute(
            query_filter,
            specs=make_specs({"n": ("UTIL.Area.OBJECTID", "count")}),
            group_by=["UTIL.Area.HANDSHAKE"],
            having=None,
        )

        assert result.rows == [{"UTIL.Area.HANDSHAKE": "Y", "n": 4}]
        assert result.fields.fields[0] == joined_fields_result.fields[1]


class TestResolveStats:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "group_by,expected",
        [
            (None, []),
            ("", []),
            ("Status", ["Status"]),
            (["Status", "Name"], ["Status", "Name"]),
        ],
        ids=["none", "empty_string", "string", "list"],
    )
    async def test_returns_group_fields_when_valid(
        self, statistics_op, group_by, expected
    ):
        specs = make_specs({"n": ("OBJECTID", "count")})

        result = await statistics_op._resolve_stats(specs, group_by, None)

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "stats,group_by,having,match",
        [
            ({"n": ("Ghost", "count")}, None, None, "Unknown field names: Ghost"),
            (
                {"p": ("Ghost", "percentile_discrete", 0.5)},
                None,
                None,
                "Unknown field names: Ghost",
            ),
            ({"n": ("OBJECTID", "count")}, "Ghost", None, "Unknown field names: Ghost"),
            ({"n": ("OBJECTID", "count")}, "*", None, r"group_by can't be '\*'"),
            (
                {"n": ("OBJECTID", "count")},
                "Status,Status",
                None,
                "Duplicate field names: Status",
            ),
            (
                {"Status": ("OBJECTID", "count")},
                "Status",
                None,
                "is also a group_by field",
            ),
            (
                {"n": ("OBJECTID", "count")},
                None,
                "COUNT(OBJECTID) > 1",
                "having needs group_by",
            ),
            (
                {
                    "n": ("OBJECTID", "count"),
                    "p": ("Score", "percentile_discrete", 0.5),
                },
                "Status",
                "COUNT(OBJECTID) > 1",
                "having can't be combined with percentile statistics",
            ),
        ],
        ids=[
            "unknown_stat_field",
            "unknown_percentile_field",
            "unknown_group_by_field",
            "group_by_wildcard",
            "duplicate_group_by_field",
            "output_name_is_group_by",
            "having_without_group_by",
            "having_with_percentile",
        ],
    )
    async def test_raises_when_stats_are_invalid(
        self, statistics_op, stats, group_by, having, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await statistics_op._resolve_stats(make_specs(stats), group_by, having)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "spec,alternatives",
        [
            (("avg",), "'count', 'min' or 'max'"),
            (("stddev",), "'count', 'min' or 'max'"),
            (("sum",), "'count', 'min' or 'max'"),
            (("var",), "'count', 'min' or 'max'"),
            (("percentile_continuous", 0.5), "'percentile_discrete'"),
        ],
        ids=["avg", "stddev", "sum", "var", "percentile_continuous"],
    )
    @pytest.mark.parametrize(
        "field,field_type",
        [
            ("Name", "esriFieldTypeString"),
            ("EventDate", "esriFieldTypeDate"),
            ("SiteGuid", "esriFieldTypeGUID"),
        ],
        ids=["string", "date", "guid"],
    )
    async def test_raises_when_numeric_statistic_is_on_non_numeric_field(
        self, statistics_op, spec, alternatives, field, field_type
    ):
        specs = make_specs({"x": (field, *spec)})

        with pytest.raises(
            InvalidParameterError,
            match=(
                f"'{spec[0]}' needs a numeric field, but '{field}' is {field_type}. "
                f"Use {alternatives} on non-numeric fields"
            ),
        ):
            await statistics_op._resolve_stats(specs, None, None)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "spec",
        [("count",), ("min",), ("max",), ("percentile_discrete", 0.5)],
        ids=["count", "min", "max", "percentile_discrete"],
    )
    @pytest.mark.parametrize(
        "field", ["Name", "EventDate", "SiteGuid"], ids=["string", "date", "guid"]
    )
    async def test_accepts_value_statistic_when_field_is_non_numeric(
        self, statistics_op, spec, field
    ):
        specs = make_specs({"x": (field, *spec)})

        result = await statistics_op._resolve_stats(specs, None, None)

        assert result == []

    @pytest.mark.anyio
    async def test_accepts_specs_when_they_share_a_field(self, statistics_op):
        specs = make_specs({"lo": ("Score", "min"), "hi": ("Score", "max")})

        result = await statistics_op._resolve_stats(specs, "Status", None)

        assert result == ["Status"]

    @pytest.mark.anyio
    async def test_raises_when_output_name_matches_renamed_group_by_field(
        self, joined_statistics_op
    ):
        specs = make_specs({"b_HANDSHAKE": ("UTIL.Area.OBJECTID", "count")})

        with pytest.raises(
            InvalidParameterError,
            match="'b_HANDSHAKE' can clash with group_by field 'UTIL.Area.HANDSHAKE'",
        ):
            await joined_statistics_op._resolve_stats(
                specs, "UTIL.Area.HANDSHAKE", None
            )
