"""Tests for query pagination."""

import pytest

from archibald.exceptions import LayerCapabilityError
from archibald.models.fields_result import FieldsResult
from archibald.operations.query._pagination import (
    _exceeded_transfer_limit,
    _remaining_pages,
    count_params,
    fetch_aggregate_pages,
    fetch_pages,
)
from tests.helpers import (
    get_count_request_params,
    make_aggregate_page,
    make_first_page,
    make_paging_side_effect,
    make_response,
)


class TestCountParams:
    @pytest.mark.parametrize(
        "key,value",
        [
            ("where", "Status = 'A'"),
            ("objectIds", "1,2,3"),
            ("geometry", '{"x": 1, "y": 2}'),
            ("geometryType", "esriGeometryPoint"),
            ("inSR", "2876"),
            ("spatialRel", "esriSpatialRelWithin"),
            ("distance", 50),
            ("units", "esriSRUnit_Meter"),
            ("time", "1700000000000"),
            ("datumTransformation", "1241"),
            ("returnDistinctValues", "true"),
            ("outFields", "OBJECTID,Name"),
        ],
        ids=[
            "where",
            "object_ids",
            "geometry",
            "geometry_type",
            "in_sr",
            "spatial_rel",
            "distance",
            "units",
            "time",
            "datum_transformation",
            "return_distinct_values",
            "out_fields",
        ],
    )
    def test_keeps_param_when_it_affects_matching(self, key, value):
        result = count_params({key: value})

        assert result[key] == value

    @pytest.mark.parametrize(
        "key",
        [
            "orderByFields",
            "resultOffset",
            "resultRecordCount",
            "resultType",
            "resultPaginationToken",
            "returnExceededLimitFeatures",
            "returnGeometry",
            "outSR",
            "maxAllowableOffset",
            "geometryPrecision",
            "returnZ",
            "returnM",
            "multipatchOption",
            "quantizationParameters",
            "returnCentroid",
            "returnTrueCurves",
            "returnEnvelope",
            "returnIdsOnly",
            "returnExtentOnly",
            "returnUniqueIdsOnly",
            "outStatistics",
            "groupByFieldsForStatistics",
            "havingClause",
        ],
        ids=lambda key: key,
    )
    def test_drops_param_when_it_only_shapes_output(self, key):
        result = count_params({"where": "1=1", key: 1500})

        assert key not in result

    def test_requests_json_count_when_params_use_geojson(self):
        result = count_params({"where": "1=1", "f": "geojson"})

        assert result["f"] == "json"
        assert result["returnCountOnly"] == "true"


class TestExceededTransferLimit:
    @pytest.mark.parametrize(
        "data,expected",
        [
            ({"exceededTransferLimit": True}, True),
            ({"properties": {"exceededTransferLimit": True}}, True),
            ({"exceededTransferLimit": False}, False),
            ({"properties": {"exceededTransferLimit": False}}, False),
            ({}, False),
        ],
        ids=[
            "top_level",
            "in_properties",
            "top_level_false",
            "in_properties_false",
            "absent",
        ],
    )
    def test_reads_flag_from_either_location(self, data, expected):
        result = _exceeded_transfer_limit(data)

        assert result is expected


class TestRemainingPages:
    @pytest.mark.parametrize(
        "start,limit,fetched,total_count,expected",
        [
            (0, None, 1000, 1000, []),
            (0, None, 1000, 2500, [(1000, 1000), (2000, 500)]),
            (0, None, 500, 1200, [(500, 500), (1000, 200)]),
            (0, None, 0, 1500, [(0, 1000), (1000, 500)]),
            (0, None, 2000, 4000, [(2000, 1000), (3000, 1000)]),
            (500, None, 1000, 2500, [(1500, 1000)]),
            (0, 1500, 1000, 2500, [(1000, 500)]),
            (2000, 1000, 400, 2500, [(2400, 100)]),
        ],
        ids=[
            "total_equals_first_page",
            "full_first_page",
            "short_first_page_sizes_later_pages",
            "empty_first_page_falls_back_to_max_record_count",
            "first_page_above_max_record_count_is_capped",
            "offset_pages_to_end",
            "record_count_above_max_trims_last_page",
            "offset_and_record_count_capped_by_total",
        ],
    )
    def test_plans_exactly_the_rest_of_the_window(
        self, start, limit, fetched, total_count, expected
    ):
        result = _remaining_pages(
            start=start,
            limit=limit,
            fetched=fetched,
            total_count=total_count,
            max_record_count=1000,
        )

        assert result == expected


class TestFetchPages:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "window,first_page",
        [
            ({}, make_first_page(0, 1000, exceeded=False)),
            ({}, make_first_page(0, 1000, exceeded=False, in_properties=True)),
            ({"resultRecordCount": 1}, make_first_page(0, 1)),
            ({"resultOffset": 500, "resultRecordCount": 1}, make_first_page(500, 1)),
        ],
        ids=[
            "flag_not_set",
            "flag_not_set_in_properties",
            "record_count_met_by_first_page",
            "offset_and_record_count_met_by_first_page",
        ],
    )
    async def test_returns_first_page_only_when_nothing_remains(
        self, base_query_op, mock_layer, window, first_page
    ):
        mock_layer._client.post.return_value = make_response(first_page)

        result = await fetch_pages(base_query_op, {"where": "1=1", **window})

        assert result == first_page["features"]
        mock_layer._client.post.assert_called_once()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "window,first_page,total,expected_oids",
        [
            ({}, make_first_page(0, 1000), 2500, range(0, 2500)),
            ({}, make_first_page(0, 1000, in_properties=True), 1500, range(0, 1500)),
            (
                {"resultOffset": 2000, "resultRecordCount": 1000},
                make_first_page(2000, 400),
                2500,
                range(2000, 2500),
            ),
        ],
        ids=["full_first_page", "flag_in_properties", "offset_and_record_count"],
    )
    async def test_returns_every_feature_in_the_window_in_order(
        self, base_query_op, mock_layer, window, first_page, total, expected_oids
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            total, first_page=first_page
        )

        result = await fetch_pages(base_query_op, {"where": "1=1", **window})

        assert [f["properties"]["OBJECTID"] for f in result] == list(expected_oids)

    @pytest.mark.anyio
    async def test_counts_rows_with_count_params_when_pages_remain(
        self, base_query_op, mock_layer
    ):
        params = {"where": "Status = 1", "f": "geojson", "orderByFields": "Name"}
        mock_layer._client.post.side_effect = make_paging_side_effect(
            1500, first_page=make_first_page(0, 1000)
        )

        await fetch_pages(base_query_op, params)

        assert get_count_request_params(mock_layer._client.post) == count_params(params)


class TestFetchAggregatePages:
    @pytest.mark.anyio
    async def test_returns_first_page_only_when_not_truncated(
        self, base_query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response(
            make_aggregate_page(["A", "B"])
        )

        _, features = await fetch_aggregate_pages(base_query_op, {"where": "1=1"})

        assert features == make_aggregate_page(["A", "B"])["features"]
        mock_layer._client.post.assert_called_once()
        mock_layer.supports_pagination_on_aggregated_queries.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "pages,expected_names,expected_offsets",
        [
            (
                [
                    make_aggregate_page(["A", "B"], exceeded=True),
                    make_aggregate_page(["C", "D"], exceeded=True),
                    make_aggregate_page(["E"]),
                ],
                ["A", "B", "C", "D", "E"],
                [None, 2, 4],
            ),
            (
                [
                    make_aggregate_page(["A"], exceeded=True),
                    make_aggregate_page([], exceeded=True),
                ],
                ["A"],
                [None, 1],
            ),
        ],
        ids=["until_flag_clears", "until_empty_page"],
    )
    async def test_pages_sequentially_from_rows_fetched_when_layer_can_page(
        self,
        base_query_op,
        mock_layer,
        pages,
        expected_names,
        expected_offsets,
    ):
        mock_layer._client.post.side_effect = [make_response(p) for p in pages]

        _, features = await fetch_aggregate_pages(base_query_op, {"where": "1=1"})

        assert [f["attributes"]["Name"] for f in features] == expected_names
        assert [
            call.kwargs["data"].get("resultOffset")
            for call in mock_layer._client.post.call_args_list
        ] == expected_offsets

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "page_fields,expected",
        [
            (
                [{"name": "Name", "type": "esriFieldTypeString"}],
                [{"name": "Name", "type": "esriFieldTypeString"}],
            ),
            (None, []),
        ],
        ids=["present", "missing"],
    )
    async def test_returns_first_page_fields_when_fetched(
        self, base_query_op, mock_layer, page_fields, expected
    ):
        mock_layer._client.post.return_value = make_response(
            make_aggregate_page(["A"], fields=page_fields)
        )

        fields, _ = await fetch_aggregate_pages(base_query_op, {"where": "1=1"})

        assert fields == FieldsResult(fields=expected)

    @pytest.mark.anyio
    async def test_raises_when_truncated_and_layer_cannot_page(
        self, base_query_op, mock_layer
    ):
        mock_layer.supports_pagination_on_aggregated_queries.return_value = False
        mock_layer._client.post.return_value = make_response(
            make_aggregate_page(["A"], exceeded=True)
        )

        with pytest.raises(LayerCapabilityError, match="would be truncated"):
            await fetch_aggregate_pages(base_query_op, {"where": "1=1"})

        mock_layer._client.post.assert_called_once()
