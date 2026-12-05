"""Tests for QueryIdsOperation."""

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
                {"where": "Status = 1", "returnIdsOnly": "true"},
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                {
                    "where": "1=1",
                    "geometry": '{"x": 1, "y": 2}',
                    "geometryType": "esriGeometryPoint",
                    "returnIdsOnly": "true",
                },
            ),
        ],
        ids=["where_only", "with_geometry"],
    )
    async def test_posts_only_filter_and_ids_params(
        self, ids_op, mock_layer, query_filter, expected_data
    ):
        mock_layer._client.post.return_value = make_response(
            {"objectIdFieldName": "OBJECTID", "objectIds": [1]}
        )

        await ids_op.execute(query_filter)

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query", data=expected_data
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "object_ids,expected",
        [(None, []), ([], []), ([3, 1, 2], [1, 2, 3])],
        ids=["null", "empty", "unsorted"],
    )
    async def test_returns_sorted_ids_from_response(
        self, ids_op, mock_layer, query_filter, object_ids, expected
    ):
        mock_layer._client.post.return_value = make_response(
            {"objectIdFieldName": "OBJECTID", "objectIds": object_ids}
        )

        result = await ids_op.execute(query_filter)

        assert result == expected
