"""Tests for query pagination."""

import httpx
import pytest

from archibald.exceptions import (
    AuthorizationError,
    NotFoundError,
    ServiceError,
    TruncatedResponseError,
)
from archibald.models.capabilities import QueryCapabilities
from archibald.models.fields_result import FieldsResult
from archibald.operations.query._pagination import (
    _exceeded_transfer_limit,
    fetch_aggregate_pages,
    fetch_ids,
    fetch_pages,
    ids_params,
)
from tests.helpers import (
    get_request_bodies,
    make_aggregate_page,
    make_first_page,
    make_layer_metadata,
    make_paging_side_effect,
    make_response,
)


class TestIdsParams:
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
            ("orderByFields", "Name DESC"),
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
            "order_by_fields",
        ],
    )
    def test_keeps_param_when_it_affects_matching_or_order(self, key, value):
        result = ids_params({key: value})

        assert result[key] == value

    @pytest.mark.parametrize(
        "key",
        [
            "resultOffset",
            "resultRecordCount",
            "resultType",
            "resultPaginationToken",
            "returnExceededLimitFeatures",
            "outFields",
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
        ],
        ids=lambda key: key,
    )
    def test_drops_param_when_it_only_pages_or_shapes_output(self, key):
        result = ids_params({"where": "1=1", key: 1500})

        assert key not in result

    def test_requests_json_ids_when_params_use_geojson(self):
        result = ids_params({"where": "1=1", "f": "geojson"})

        assert result["f"] == "json"
        assert result["returnIdsOnly"] == "true"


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


class TestFetchIds:
    @pytest.mark.anyio
    async def test_raises_truncated_response_error_when_response_is_truncated(
        self, base_query_op, mock_layer
    ):
        mock_layer._client.post.return_value = make_response(
            {
                "objectIdFieldName": "OBJECTID",
                "objectIds": [1, 2],
                "exceededTransferLimit": True,
            }
        )

        with pytest.raises(
            TruncatedResponseError,
            match=(
                f"Layer {mock_layer._layer_path} returned only 2 of the "
                "matching object ids"
            ),
        ):
            await fetch_ids(base_query_op, {"where": "1=1", "returnIdsOnly": "true"})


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
            ({"resultOffset": 500}, make_first_page(500, 1000), 2500, range(500, 2500)),
            (
                {"resultOffset": 2000, "resultRecordCount": 1000},
                make_first_page(2000, 400),
                2500,
                range(2000, 2500),
            ),
            (
                {"resultRecordCount": 1500},
                make_first_page(0, 1000),
                2500,
                range(0, 1500),
            ),
        ],
        ids=[
            "full_first_page",
            "flag_in_properties",
            "offset_only",
            "offset_and_record_count",
            "record_count_above_first_page",
        ],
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
    async def test_returns_features_in_snapshot_order_when_ids_are_not_ascending(
        self, base_query_op, mock_layer
    ):
        ids = list(reversed(range(2500)))
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500, first_page=make_first_page(0, 1000), ids=ids
        )

        result = await fetch_pages(
            base_query_op, {"where": "1=1", "orderByFields": "OBJECTID DESC"}
        )

        assert [f["properties"]["OBJECTID"] for f in result] == ids

    @pytest.mark.anyio
    async def test_requests_ids_with_ids_params_when_first_page_overflows(
        self, base_query_op, mock_layer
    ):
        params = {"where": "Status = 1", "f": "geojson", "orderByFields": "Name"}
        mock_layer._client.post.side_effect = make_paging_side_effect(
            1500, first_page=make_first_page(0, 1000)
        )

        await fetch_pages(base_query_op, params)

        assert get_request_bodies(mock_layer._client.post, "returnIdsOnly") == [
            ids_params(params)
        ]

    @pytest.mark.anyio
    async def test_sends_page_params_without_window_on_every_chunk(
        self, base_query_op, mock_layer
    ):
        params = {
            "where": "Status = 1",
            "f": "geojson",
            "orderByFields": "Name",
            "resultOffset": 0,
            "resultRecordCount": 2500,
        }
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500, first_page=make_first_page(0, 1000)
        )

        await fetch_pages(base_query_op, params)

        chunks = get_request_bodies(mock_layer._client.post, "objectIds")
        assert [{k: v for k, v in c.items() if k != "objectIds"} for c in chunks] == [
            {"where": "Status = 1", "f": "geojson", "orderByFields": "Name"}
        ] * 3

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "first_page_size,expected_sizes",
        [
            (1000, [1000, 1000, 500]),
            (400, [400] * 6 + [100]),
            (2000, [1000, 1000, 500]),
            (0, [1000, 1000, 500]),
        ],
        ids=[
            "full_first_page",
            "short_first_page",
            "first_page_above_max_record_count",
            "empty_first_page",
        ],
    )
    async def test_chunks_ids_by_first_page_size_capped_at_max_record_count(
        self, base_query_op, mock_layer, first_page_size, expected_sizes
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500, first_page=make_first_page(0, first_page_size)
        )

        await fetch_pages(base_query_op, {"where": "1=1"})

        chunks = get_request_bodies(mock_layer._client.post, "objectIds")
        assert sorted(len(c["objectIds"].split(",")) for c in chunks) == sorted(
            expected_sizes
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "ids,deleted,expected_oids",
        [
            (
                [oid for oid in range(1500) if oid != 5],
                frozenset(),
                [oid for oid in range(1500) if oid != 5],
            ),
            ([-1, *range(1500)], frozenset(), [-1, *range(1500)]),
            (
                list(range(1500)),
                frozenset({1200}),
                [oid for oid in range(1500) if oid != 1200],
            ),
        ],
        ids=[
            "first_page_row_deleted_before_snapshot",
            "row_inserted_below_page_boundary",
            "row_deleted_after_snapshot",
        ],
    )
    async def test_returns_each_snapshot_row_once_when_layer_is_edited_while_paging(
        self, base_query_op, mock_layer, ids, deleted, expected_oids
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            1500, first_page=make_first_page(0, 1000), ids=ids, deleted=deleted
        )

        result = await fetch_pages(base_query_op, {"where": "1=1"})

        assert [f["properties"]["OBJECTID"] for f in result] == expected_oids

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "make_error,expected_type,expected_message",
        [
            (lambda: ServiceError(500, "boom"), ServiceError, "boom"),
            (lambda: NotFoundError(404, "gone"), NotFoundError, "gone"),
            (
                lambda: AuthorizationError(403, "denied"),
                AuthorizationError,
                "denied",
            ),
            (lambda: httpx.ReadTimeout("timed out"), httpx.ReadTimeout, "timed out"),
        ],
        ids=["service_error", "not_found", "authorization", "httpx_timeout"],
    )
    async def test_raises_original_error_when_a_chunk_fails(
        self,
        base_query_op,
        mock_layer,
        make_error,
        expected_type,
        expected_message,
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500, first_page=make_first_page(0, 1000), failing={1500: make_error()}
        )

        with pytest.raises(expected_type, match=expected_message):
            await fetch_pages(base_query_op, {"where": "1=1"})

    @pytest.mark.anyio
    async def test_notes_failed_chunk_when_a_chunk_fails(
        self, base_query_op, mock_layer
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500,
            first_page=make_first_page(0, 1000),
            failing={1500: ServiceError(500, "boom")},
        )

        with pytest.raises(ServiceError) as exc_info:
            await fetch_pages(base_query_op, {"where": "1=1"})

        assert exc_info.value.__notes__ == [
            "While fetching chunk 2 of 3 (object ids 1000-1999) from "
            f"{base_query_op._endpoint}"
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "transfer_limit,in_properties",
        [(999, False), (300, False), (999, True)],
        ids=["split_once", "split_recursively", "flag_in_properties"],
    )
    async def test_returns_every_feature_in_order_when_a_chunk_is_truncated(
        self, base_query_op, mock_layer, transfer_limit, in_properties
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            2500,
            first_page=make_first_page(0, 1000),
            transfer_limit=transfer_limit,
            in_properties=in_properties,
        )

        result = await fetch_pages(base_query_op, {"where": "1=1"})

        assert [f["properties"]["OBJECTID"] for f in result] == list(range(2500))

    @pytest.mark.anyio
    async def test_raises_truncated_response_error_when_a_single_id_is_truncated(
        self, base_query_op, mock_layer
    ):
        mock_layer._client.post.side_effect = make_paging_side_effect(
            1000, first_page=make_first_page(0, 1000), transfer_limit=0
        )

        with pytest.raises(
            TruncatedResponseError,
            match=(
                f"Layer {mock_layer._layer_path} truncated the response for object id 0"
            ),
        ):
            await fetch_pages(base_query_op, {"where": "1=1"})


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
        mock_layer.query_capabilities.assert_not_called()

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
    async def test_raises_truncated_response_error_when_layer_cannot_page(
        self, base_query_op, mock_layer
    ):
        mock_layer.query_capabilities.return_value = QueryCapabilities.from_metadata(
            make_layer_metadata(supports_pagination_on_aggregated_queries=False)
        )
        mock_layer._client.post.return_value = make_response(
            make_aggregate_page(["A"], exceeded=True)
        )

        with pytest.raises(
            TruncatedResponseError,
            match=(
                f"Layer {mock_layer._layer_path} can't page aggregated queries, "
                "so the results would be truncated"
            ),
        ):
            await fetch_aggregate_pages(base_query_op, {"where": "1=1"})

        mock_layer._client.post.assert_called_once()
