"""Tests for QueryDistinctOperation."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.query import QueryFilter
from tests.helpers import SERVICE_PATH, make_aggregate_page, make_response


class TestExecute:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "query_filter,fields,expected_data",
        [
            (
                QueryFilter(),
                ["Name"],
                {
                    "where": "1=1",
                    "outFields": "Name",
                    "returnGeometry": "false",
                    "returnDistinctValues": "true",
                    "orderByFields": "Name",
                },
            ),
            (
                QueryFilter(where="Status = 1"),
                "Name,Status",
                {
                    "where": "Status = 1",
                    "outFields": "Name,Status",
                    "returnGeometry": "false",
                    "returnDistinctValues": "true",
                    "orderByFields": "Name,Status",
                },
            ),
        ],
        ids=["single_field", "fields_with_where"],
    )
    async def test_posts_filter_and_distinct_params_ordered_by_fields(
        self, distinct_op, mock_layer, query_filter, fields, expected_data
    ):
        mock_layer._client.post.return_value = make_response(make_aggregate_page(["A"]))

        await distinct_op.execute(query_filter, fields=fields)

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query", data=expected_data
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "names",
        [["A", "B"], []],
        ids=["matches", "no_match"],
    )
    async def test_returns_attribute_rows_with_layer_fields_when_response_omits_fields(
        self, distinct_op, mock_layer, query_filter, names
    ):
        page = make_aggregate_page(names)
        mock_layer._client.post.return_value = make_response(page)

        result = await distinct_op.execute(query_filter, fields=["Name"])

        assert result.features == page["features"]
        assert result.fields.names == ["Name"]
        assert result.geojson is False


class TestResolveDistinctFields:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields,expected",
        [
            (["Name", "Status"], "Name,Status"),
            (" Name,Status ", "Name,Status"),
        ],
        ids=["list", "string"],
    )
    async def test_returns_comma_joined_fields_when_valid(
        self, distinct_op, fields, expected
    ):
        result = await distinct_op._resolve_distinct_fields(fields)

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields,match",
        [
            ("*", "includes the object ID, so every row is distinct"),
            ("Name,Ghost", "Unknown field names: Ghost"),
            (["Name", "OBJECTID"], "object ID field 'OBJECTID'"),
        ],
        ids=["wildcard", "unknown_field", "objectid_field"],
    )
    async def test_raises_when_fields_cannot_be_distinct(
        self, distinct_op, fields, match
    ):
        with pytest.raises(InvalidParameterError, match=match):
            await distinct_op._resolve_distinct_fields(fields)
