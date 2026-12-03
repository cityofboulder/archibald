"""Tests for QueryCountOperation."""

import pytest

from archibald.operations.query import QueryFilter
from tests.helpers import SERVICE_PATH, make_response


class TestExecute:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "query_filter,expected_data",
        [
            (
                QueryFilter(where="Status = 1"),
                {"where": "Status = 1", "returnCountOnly": "true"},
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {
                    "where": "1=1",
                    "geometry": '{"x": 1, "y": 2}',
                    "geometryType": "esriGeometryPoint",
                    "returnCountOnly": "true",
                },
            ),
        ],
        ids=["where_only", "with_geometry"],
    )
    async def test_posts_only_filter_and_count_params(
        self, count_op, mock_layer, query_filter, expected_data
    ):
        mock_layer._client.post.return_value = make_response({"count": 3})

        await count_op.execute(query_filter)

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query", data=expected_data
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("count", [0, 42], ids=["no_match", "matches"])
    async def test_returns_count_from_response(
        self, count_op, mock_layer, query_filter, count
    ):
        mock_layer._client.post.return_value = make_response({"count": count})

        result = await count_op.execute(query_filter)

        assert result == count
