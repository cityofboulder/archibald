"""Tests for QueryExtentOperation."""

import json

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.models import ExtentResult
from archibald.operations.query import QueryFilter
from tests.helpers import SERVICE_PATH, make_response

WKT = 'PROJCS["NAD_1983_StatePlane_Colorado_North_FIPS_0501_Feet"]'
EXTENT_RESPONSE = {
    "count": 3,
    "extent": {
        "xmin": 1,
        "ymin": 2,
        "xmax": 3,
        "ymax": 4,
        "spatialReference": {"wkid": 102100, "latestWkid": 3857},
    },
}
NAN_BOUNDS = {"xmin": "NaN", "ymin": "NaN", "xmax": "NaN", "ymax": "NaN"}


class TestExecute:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "query_filter,out_sr,expected_data",
        [
            (
                QueryFilter(where="Status = 1"),
                None,
                {
                    "where": "Status = 1",
                    "returnExtentOnly": "true",
                    "returnCountOnly": "true",
                },
            ),
            (
                QueryFilter(geometry={"x": 1, "y": 2}),
                None,
                {
                    "where": "1=1",
                    "geometry": '{"x": 1, "y": 2}',
                    "geometryType": "esriGeometryPoint",
                    "returnExtentOnly": "true",
                    "returnCountOnly": "true",
                },
            ),
            (
                QueryFilter(),
                2876,
                {
                    "where": "1=1",
                    "returnExtentOnly": "true",
                    "returnCountOnly": "true",
                    "outSR": "2876",
                },
            ),
            (
                QueryFilter(),
                WKT,
                {
                    "where": "1=1",
                    "returnExtentOnly": "true",
                    "returnCountOnly": "true",
                    "outSR": json.dumps({"wkt": WKT}),
                },
            ),
        ],
        ids=["where_only", "with_geometry", "out_sr_wkid", "out_sr_wkt"],
    )
    async def test_posts_filter_and_extent_params(
        self, extent_op, mock_layer, query_filter, out_sr, expected_data
    ):
        mock_layer._client.post.return_value = make_response(EXTENT_RESPONSE)

        await extent_op.execute(query_filter, out_sr=out_sr)

        mock_layer._client.post.assert_called_once_with(
            endpoint=f"{SERVICE_PATH}/0/query", data=expected_data
        )

    @pytest.mark.anyio
    async def test_returns_bounds_crs_and_count_from_response(
        self, extent_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response(EXTENT_RESPONSE)

        result = await extent_op.execute(query_filter)

        assert result == ExtentResult(1.0, 2.0, 3.0, 4.0, crs=3857, count=3)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "extent,expected_crs",
        [
            (NAN_BOUNDS, 3857),
            ({**NAN_BOUNDS, "spatialReference": {"wkid": 2876}}, 2876),
            (None, 3857),
        ],
        ids=["nan_no_sr", "nan_with_sr", "null"],
    )
    async def test_returns_empty_extent_when_nothing_matches(
        self, extent_op, mock_layer, query_filter, extent, expected_crs
    ):
        mock_layer._client.post.return_value = make_response(
            {"count": 0, "extent": extent}
        )

        result = await extent_op.execute(query_filter)

        assert result == ExtentResult(None, None, None, None, crs=expected_crs, count=0)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "out_sr,expected_crs",
        [(None, 3857), (2876, 2876), ("2876", 2876), (WKT, WKT)],
        ids=["layer_crs", "out_sr_wkid", "out_sr_numeric_str", "out_sr_wkt"],
    )
    async def test_crs_falls_back_to_out_sr_then_layer_when_response_omits_sr(
        self, extent_op, mock_layer, query_filter, out_sr, expected_crs
    ):
        mock_layer._client.post.return_value = make_response(
            {"count": 0, "extent": NAN_BOUNDS}
        )

        result = await extent_op.execute(query_filter, out_sr=out_sr)

        assert result.crs == expected_crs

    @pytest.mark.anyio
    async def test_count_defaults_to_zero_when_response_omits_count(
        self, extent_op, mock_layer, query_filter
    ):
        mock_layer._client.post.return_value = make_response(
            {"extent": EXTENT_RESPONSE["extent"]}
        )

        result = await extent_op.execute(query_filter)

        assert result.count == 0

    @pytest.mark.anyio
    async def test_raises_before_posting_when_out_sr_is_invalid(
        self, extent_op, mock_layer, query_filter
    ):
        with pytest.raises(InvalidParameterError, match="Spatial reference must be"):
            await extent_op.execute(query_filter, out_sr="")

        mock_layer._client.post.assert_not_called()
