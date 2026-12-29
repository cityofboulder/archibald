"""Tests for GeocodeOperation."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import GeocodeParams
from tests.helpers import make_geocode_metadata, make_response


class TestPrepareBatches:
    @pytest.mark.anyio
    async def test_numbers_records_by_row_position_when_a_row_is_screened(
        self, geocode_operation
    ):
        params = GeocodeParams(addresses=["1777 Broadway", None, "1739 Broadway"])

        batches, rows, screened = await geocode_operation._prepare_batches(params)

        assert batches == [
            [
                {"attributes": {"OBJECTID": 0, "SingleLine": "1777 Broadway"}},
                {"attributes": {"OBJECTID": 2, "SingleLine": "1739 Broadway"}},
            ]
        ]
        assert rows == {0: [0], 2: [2]}
        assert [
            (item.position, item.status, item.screen_rule, item.screen_reason)
            for item in screened
        ] == [(1, "screened", "empty", "Address is blank.")]

    @pytest.mark.parametrize(
        "addresses",
        [
            ["1777 Broadway", "1739 Broadway", " 1777  BROADWAY"],
            [
                {"Address": "1777 Broadway", "City": "Boulder"},
                {"Address": "1739 Broadway", "City": "Boulder"},
                {"city": "boulder", "address": "1777 Broadway"},
            ],
        ],
        ids=["case-and-spacing", "field-order-and-case"],
    )
    @pytest.mark.anyio
    async def test_sends_repeated_address_once_when_dedupe_is_on(
        self, geocode_operation, addresses
    ):
        params = GeocodeParams(addresses=addresses)

        batches, rows, _ = await geocode_operation._prepare_batches(params)

        assert [r["attributes"]["OBJECTID"] for r in batches[0]] == [0, 1]
        assert rows == {0: [0, 2], 1: [1]}

    @pytest.mark.anyio
    async def test_sends_both_when_same_street_is_in_two_cities(
        self, geocode_operation
    ):
        params = GeocodeParams(
            addresses=[
                {"Address": "100 Main St", "City": "Lyons"},
                {"Address": "100 Main St", "City": "Longmont"},
            ]
        )

        _, rows, _ = await geocode_operation._prepare_batches(params)

        assert rows == {0: [0], 1: [1]}

    @pytest.mark.anyio
    async def test_sends_every_row_when_dedupe_is_off(self, geocode_operation):
        params = GeocodeParams(
            addresses=["1777 Broadway", "1777 Broadway"], dedupe=False
        )

        batches, rows, _ = await geocode_operation._prepare_batches(params)

        assert [r["attributes"]["OBJECTID"] for r in batches[0]] == [0, 1]
        assert rows == {0: [0], 1: [1]}

    @pytest.mark.anyio
    async def test_keeps_the_partial_last_batch_when_rows_do_not_divide_evenly(
        self, geocode_operation
    ):
        params = GeocodeParams(
            addresses=[f"{number} Broadway" for number in range(1, 6)], batch_size=2
        )

        batches, _, _ = await geocode_operation._prepare_batches(params)

        assert [[r["attributes"]["OBJECTID"] for r in batch] for batch in batches] == [
            [0, 1],
            [2, 3],
            [4],
        ]

    @pytest.mark.parametrize(
        "addresses, screened_positions",
        [([], []), (["", None], [0, 1])],
        ids=["no-rows", "every-row-screened"],
    )
    @pytest.mark.anyio
    async def test_returns_no_batches_when_nothing_is_left_to_send(
        self, geocode_operation, addresses, screened_positions
    ):
        params = GeocodeParams(addresses=addresses)

        batches, rows, screened = await geocode_operation._prepare_batches(params)

        assert batches == []
        assert rows == {}
        assert [item.position for item in screened] == screened_positions


class TestResolveBatchSize:
    @pytest.mark.parametrize(
        "properties, batch_size, expected",
        [
            ({"MaxBatchSize": 500, "SuggestedBatchSize": 150}, None, 150),
            ({"MaxBatchSize": 500}, None, 500),
            ({"MaxBatchSize": 500, "SuggestedBatchSize": 150}, 500, 500),
        ],
        ids=["suggested", "none-suggested", "at-limit"],
    )
    @pytest.mark.anyio
    async def test_returns_size_when_within_limit(
        self, geocode_operation, mock_client, properties, batch_size, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=properties)
        )

        result = await geocode_operation._resolve_batch_size(batch_size)

        assert result == expected

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_over_limit(
        self, geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties={"MaxBatchSize": 500})
        )

        with pytest.raises(
            InvalidParameterError, match="batch_size can't be more than 500.*got 501"
        ):
            await geocode_operation._resolve_batch_size(501)
