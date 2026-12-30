"""Tests for GeocodeOperation."""

import json

import httpx
import pandas as pd
import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import GeocodeParams
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    WORLD_LOCATOR_PROPERTIES,
    make_arcgis_error,
    make_batch_location,
    make_geocode_metadata,
    make_geocode_post,
    make_response,
)


class TestRequest:
    @pytest.mark.anyio
    async def test_posts_records_with_options_when_executed(
        self, geocode_operation, mock_client
    ):
        params = GeocodeParams(addresses=["1777 Broadway"], country_code="USA")

        await geocode_operation.execute(params)

        records = [{"attributes": {"OBJECTID": 0, "SingleLine": "1777 Broadway"}}]
        mock_client.post.assert_awaited_once_with(
            endpoint=f"{GEOCODE_SERVICE_PATH}/geocodeAddresses",
            data={
                "addresses": json.dumps({"records": records}),
                "outFields": "*",
                "sourceCountry": "USA",
            },
        )

    @pytest.mark.parametrize(
        "out_fields, expected",
        [
            (["City"], {"City": "Boulder"}),
            (["City", "Status"], {"City": "Boulder", "Status": "M"}),
        ],
        ids=["status-not-asked-for", "status-asked-for"],
    )
    @pytest.mark.anyio
    async def test_requests_status_but_returns_it_only_when_asked_for(
        self, geocode_operation, mock_client, out_fields, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(candidate_fields=("City", "Status"))
        )
        params = GeocodeParams(addresses=["1777 Broadway"], out_fields=out_fields)

        result = await geocode_operation.execute(params)

        assert mock_client.post.await_args.kwargs["data"]["outFields"] == "City,Status"
        assert result.items[0].attributes == expected

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_posting_when_field_unknown(
        self, geocode_operation, mock_client
    ):
        params = GeocodeParams(addresses=["1777 Broadway"], out_fields="Neighborhood")

        with pytest.raises(InvalidParameterError, match="Unknown field names"):
            await geocode_operation.execute(params)

        mock_client.post.assert_not_awaited()

    @pytest.mark.parametrize(
        "addresses, statuses",
        [([], []), (["", None], ["screened", "screened"])],
        ids=["no-rows", "every-row-screened"],
    )
    @pytest.mark.anyio
    async def test_returns_without_posting_when_nothing_is_left_to_send(
        self, geocode_operation, mock_client, addresses, statuses
    ):
        result = await geocode_operation.execute(GeocodeParams(addresses=addresses))

        mock_client.post.assert_not_awaited()
        assert [item.status for item in result.items] == statuses
        assert result.crs is None


class TestCreditsWarning:
    @pytest.mark.anyio
    async def test_counts_only_addresses_sent_when_rows_repeat_or_are_screened(
        self, geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=WORLD_LOCATOR_PROPERTIES)
        )
        params = GeocodeParams(
            addresses=["1777 Broadway", "1777 broadway", None, "1739 Broadway"],
            batch_size=1,
        )

        with pytest.warns(UserWarning, match="credits") as record:
            await geocode_operation.execute(params)

        [warning] = record
        assert "sending 2 addresses" in str(warning.message)

    @pytest.mark.filterwarnings("error:This may use ArcGIS Online credits")
    @pytest.mark.anyio
    async def test_raises_without_posting_when_warning_is_made_an_error(
        self, geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=WORLD_LOCATOR_PROPERTIES)
        )

        with pytest.raises(UserWarning, match="sending 1 address"):
            await geocode_operation.execute(GeocodeParams(addresses=["1777 Broadway"]))

        mock_client.post.assert_not_awaited()


class TestResponse:
    @pytest.mark.anyio
    async def test_returns_each_row_its_own_match_when_sent_in_several_batches(
        self, geocode_operation, mock_client
    ):
        params = GeocodeParams(
            addresses=[
                "1777 Broadway",
                None,
                "1739 Broadway",
                "1777 broadway",
                "1300 Canyon Blvd",
            ],
            batch_size=2,
        )

        result = await geocode_operation.execute(params)

        assert mock_client.post.await_count == 2
        assert [(item.position, item.address) for item in result.items] == [
            (0, "1777 BROADWAY"),
            (1, None),
            (2, "1739 BROADWAY"),
            (3, "1777 BROADWAY"),
            (4, "1300 CANYON BLVD"),
        ]
        assert result.crs == 4326

    @pytest.mark.anyio
    async def test_applies_min_score_when_given(self, geocode_operation, mock_client):
        mock_client.post.side_effect = None
        mock_client.post.return_value = make_response(
            {
                "spatialReference": {"wkid": 4326},
                "locations": [
                    make_batch_location(0, score=95),
                    make_batch_location(1, score=80),
                ],
            }
        )
        params = GeocodeParams(
            addresses=["1777 Broadway", "1739 Brodway"], min_score=90
        )

        result = await geocode_operation.execute(params)

        assert [item.status for item in result.items] == ["matched", "low_score"]

    @pytest.mark.anyio
    async def test_keeps_input_rows_when_given_a_dataframe(self, geocode_operation):
        frame = pd.DataFrame(
            {"site": [" 1777  Broadway", None], "permit": [12, 15]}, index=[40, 41]
        )
        params = GeocodeParams(addresses=frame, address_column="site")

        result = await geocode_operation.execute(params)

        pd.testing.assert_frame_equal(result.to_frame(include_metadata=False), frame)


class TestFailures:
    @pytest.mark.anyio
    async def test_fails_only_the_rows_of_a_batch_when_its_request_fails(
        self, geocode_operation, mock_client
    ):
        mock_client.post.side_effect = make_geocode_post(
            failing={0: httpx.ReadTimeout("Timed out")}
        )
        params = GeocodeParams(
            addresses=["1777 Broadway", "1739 Broadway", "1777 BROADWAY"],
            batch_size=1,
        )

        result = await geocode_operation.execute(params)

        error = {
            "code": -1,
            "description": "Timed out",
            "exception": "ReadTimeout",
            "outcome_unknown": False,
        }
        assert [(item.status, item.error) for item in result.items] == [
            ("failed", error),
            ("matched", None),
            ("failed", error),
        ]
        assert result.crs == 4326

    @pytest.mark.anyio
    async def test_returns_failed_items_without_raising_when_every_request_fails(
        self, geocode_operation, mock_client
    ):
        mock_client.post.side_effect = make_arcgis_error(message="Access denied.")
        params = GeocodeParams(
            addresses=["1777 Broadway", "1739 Broadway"], batch_size=1
        )

        result = await geocode_operation.execute(params)

        error = {"code": 403, "message": "Access denied."}
        assert [(item.position, item.status, item.error) for item in result.items] == [
            (0, "failed", error),
            (1, "failed", error),
        ]
        assert result.crs is None

    @pytest.mark.anyio
    async def test_fails_only_the_missing_row_when_response_leaves_it_out(
        self, geocode_operation, mock_client
    ):
        mock_client.post.side_effect = make_geocode_post(missing=[1])
        params = GeocodeParams(addresses=["1777 Broadway", "1739 Broadway"])

        result = await geocode_operation.execute(params)

        matched, missing = result.items
        assert matched.status == "matched"
        assert missing.status == "failed"
        assert "no result for this address" in str(missing.error)

    @pytest.mark.anyio
    async def test_fails_rows_when_response_has_no_status(
        self, geocode_operation, mock_client
    ):
        location = make_batch_location(0)
        del location["attributes"]["Status"]
        mock_client.post.side_effect = None
        mock_client.post.return_value = make_response(
            {"spatialReference": {"wkid": 4326}, "locations": [location]}
        )

        result = await geocode_operation.execute(
            GeocodeParams(addresses=["1777 Broadway"])
        )

        assert [item.status for item in result.items] == ["failed"]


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
