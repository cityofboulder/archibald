"""Tests for ReverseGeocodeOperation."""

import json

import httpx
import pandas as pd
import pytest
from shapely.geometry import Point

from archibald.exceptions import AddressNotFoundError, InvalidParameterError
from archibald.operations.geocode import ReverseGeocodeParams
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    WORLD_LOCATOR_PROPERTIES,
    make_arcgis_error,
    make_geocode_metadata,
    make_response,
    make_reverse_post,
)


class TestRequest:
    @pytest.mark.anyio
    async def test_posts_point_and_all_fields_when_no_options_given(
        self, reverse_geocode_operation, mock_client
    ):
        params = ReverseGeocodeParams(points=Point(1777, 20), in_sr=2876)

        await reverse_geocode_operation.execute(params)

        point = {"x": 1777.0, "y": 20.0, "spatialReference": {"wkid": 2876}}
        mock_client.post.assert_awaited_once_with(
            endpoint=f"{GEOCODE_SERVICE_PATH}/reverseGeocode",
            data={"location": json.dumps(point), "outFields": "*"},
        )

    @pytest.mark.anyio
    async def test_posts_esri_names_and_values_when_every_option_given(
        self, reverse_geocode_operation, mock_client
    ):
        params = ReverseGeocodeParams(
            points=Point(1777, 20),
            in_sr=2876,
            feature_types=["point_address", "street_intersection"],
            out_fields=["Match_addr", "City"],
            out_sr=4326,
            location_type="rooftop",
            preferred_label_values=["postal_city", "primary_street"],
            lang_code="en",
            for_storage=True,
        )

        await reverse_geocode_operation.execute(params)

        data = mock_client.post.await_args.kwargs["data"]
        assert {name: data[name] for name in data if name != "location"} == {
            "outFields": "Match_addr,City",
            "outSR": "4326",
            "featureTypes": "PointAddress,StreetInt",
            "locationType": "rooftop",
            "preferredLabelValues": "postalCity,primaryStreet",
            "langCode": "en",
            "forStorage": "true",
        }

    @pytest.mark.parametrize(
        "out_fields, sent, attributes",
        [
            (["City"], "City,Match_addr", {"City": "Boulder"}),
            (
                ["Match_addr", "City"],
                "Match_addr,City",
                {"Match_addr": "1777 Broadway", "City": "Boulder"},
            ),
        ],
        ids=["match-addr-not-asked-for", "match-addr-asked-for"],
    )
    @pytest.mark.anyio
    async def test_requests_match_addr_but_returns_it_only_when_asked_for(
        self, reverse_geocode_operation, mock_client, out_fields, sent, attributes
    ):
        params = ReverseGeocodeParams(
            points=Point(1777, 20), in_sr=2876, out_fields=out_fields
        )

        result = await reverse_geocode_operation.execute(params)

        assert mock_client.post.await_args.kwargs["data"]["outFields"] == sent
        assert result.items[0].address == "1777 Broadway"
        assert result.items[0].attributes == attributes

    @pytest.mark.parametrize(
        "out_field",
        ["Addr_type", "Address", "InputX", "InputY"],
        ids=["candidate-field", "address-field", "input-x", "input-y"],
    )
    @pytest.mark.anyio
    async def test_posts_out_field_when_locator_can_return_it(
        self, reverse_geocode_operation, mock_client, out_field
    ):
        params = ReverseGeocodeParams(
            points=Point(1777, 20), in_sr=2876, out_fields=out_field
        )

        await reverse_geocode_operation.execute(params)

        data = mock_client.post.await_args.kwargs["data"]
        assert data["outFields"] == f"{out_field},Match_addr"

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_posting_when_field_unknown(
        self, reverse_geocode_operation, mock_client
    ):
        params = ReverseGeocodeParams(
            points=Point(1777, 20), in_sr=2876, out_fields="Neighborhood"
        )

        with pytest.raises(
            InvalidParameterError, match="Unknown field names: Neighborhood"
        ):
            await reverse_geocode_operation.execute(params)

        mock_client.post.assert_not_awaited()

    @pytest.mark.parametrize(
        "points, statuses",
        [([], []), ([None, Point()], ["screened", "screened"])],
        ids=["no-rows", "every-point-missing"],
    )
    @pytest.mark.anyio
    async def test_returns_without_posting_when_nothing_is_left_to_send(
        self, reverse_geocode_operation, mock_client, points, statuses
    ):
        params = ReverseGeocodeParams(points=points)

        result = await reverse_geocode_operation.execute(params)

        mock_client.post.assert_not_awaited()
        assert [item.status for item in result.items] == statuses
        assert result.crs is None

    @pytest.mark.parametrize(
        "dedupe, expected", [(True, 2), (False, 3)], ids=["dedupe-on", "dedupe-off"]
    )
    @pytest.mark.anyio
    async def test_posts_repeated_point_once_only_when_dedupe_is_on(
        self, reverse_geocode_operation, mock_client, dedupe, expected
    ):
        params = ReverseGeocodeParams(
            points=[Point(1777, 20), Point(1739, 20), Point(1777, 20)],
            in_sr=2876,
            dedupe=dedupe,
        )

        await reverse_geocode_operation.execute(params)

        assert mock_client.post.await_count == expected

    @pytest.mark.anyio
    async def test_posts_both_when_same_coordinates_differ_in_spatial_reference(
        self, reverse_geocode_operation, mock_client
    ):
        params = ReverseGeocodeParams(
            points=[
                {"x": 1777, "y": 20, "spatialReference": {"wkid": 2876}},
                {"x": 1777, "y": 20, "spatialReference": {"wkid": 2231}},
            ]
        )

        await reverse_geocode_operation.execute(params)

        assert mock_client.post.await_count == 2


class TestCreditsWarning:
    @pytest.mark.parametrize(
        "for_storage",
        [True, False],
        ids=["for-storage", "not-for-storage"],
    )
    @pytest.mark.anyio
    async def test_warns_with_or_without_for_storage_when_locator_is_world(
        self, reverse_geocode_operation, mock_client, for_storage
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=WORLD_LOCATOR_PROPERTIES)
        )
        params = ReverseGeocodeParams(
            points=[Point(1777, 20), Point(1777, 20), None, Point(1739, 20)],
            in_sr=2876,
            for_storage=for_storage,
        )

        with pytest.warns(UserWarning, match="sending 2 points"):
            await reverse_geocode_operation.execute(params)


class TestResponse:
    @pytest.mark.parametrize("dedupe", [True, False], ids=["dedupe-on", "dedupe-off"])
    @pytest.mark.anyio
    async def test_returns_each_row_its_own_address_when_points_repeat_or_are_missing(
        self, reverse_geocode_operation, dedupe
    ):
        params = ReverseGeocodeParams(
            points=[Point(1777, 20), None, Point(1739, 20), Point(1777, 20)],
            in_sr=2876,
            dedupe=dedupe,
        )

        result = await reverse_geocode_operation.execute(params)

        assert [
            (item.position, item.status, item.address) for item in result.items
        ] == [
            (0, "matched", "1777 Broadway"),
            (1, "screened", None),
            (2, "matched", "1739 Broadway"),
            (3, "matched", "1777 Broadway"),
        ]
        assert result.crs == 2231

    @pytest.mark.anyio
    async def test_keeps_input_rows_when_given_a_geodataframe(
        self, reverse_geocode_operation, point_frame
    ):
        params = ReverseGeocodeParams(points=point_frame)

        result = await reverse_geocode_operation.execute(params)

        rows = result.to_frame(include_metadata=False)
        pd.testing.assert_frame_equal(rows, pd.DataFrame(point_frame))


class TestFailures:
    @pytest.mark.anyio
    async def test_marks_only_the_rows_of_a_point_when_it_misses_or_fails(
        self, reverse_geocode_operation, mock_client
    ):
        mock_client.post.side_effect = make_reverse_post(
            failing={
                1: make_arcgis_error(AddressNotFoundError, code=400),
                2: httpx.ReadTimeout("Timed out"),
            }
        )
        params = ReverseGeocodeParams(
            points=[Point(1, 20), Point(2, 20), Point(1777, 20), Point(2, 20)],
            in_sr=2876,
        )

        result = await reverse_geocode_operation.execute(params)

        error = {
            "code": -1,
            "description": "Timed out",
            "exception": "ReadTimeout",
            "outcome_unknown": False,
        }
        assert [(item.status, item.error) for item in result.items] == [
            ("unmatched", None),
            ("failed", error),
            ("matched", None),
            ("failed", error),
        ]
        assert result.crs == 2231

    @pytest.mark.anyio
    async def test_returns_failed_items_without_raising_when_every_request_fails(
        self, reverse_geocode_operation, mock_client
    ):
        mock_client.post.side_effect = make_arcgis_error(message="Access denied.")
        params = ReverseGeocodeParams(
            points=[Point(1777, 20), Point(1739, 20)], in_sr=2876
        )

        result = await reverse_geocode_operation.execute(params)

        error = {"code": 403, "message": "Access denied."}
        assert [(item.position, item.status, item.error) for item in result.items] == [
            (0, "failed", error),
            (1, "failed", error),
        ]
        assert result.crs is None

    @pytest.mark.anyio
    async def test_fails_row_when_response_has_no_match_addr(
        self, reverse_geocode_operation, mock_client
    ):
        mock_client.post.side_effect = None
        mock_client.post.return_value = make_response(
            {"address": {"City": "Boulder"}, "location": {"x": 1777, "y": 20}}
        )
        params = ReverseGeocodeParams(points=Point(1777, 20), in_sr=2876)

        result = await reverse_geocode_operation.execute(params)

        assert [item.status for item in result.items] == ["failed"]
        assert "Match_addr" in result.items[0].error["description"]
