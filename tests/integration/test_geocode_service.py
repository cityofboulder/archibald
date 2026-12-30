"""Integration tests for GeocodeService — full stack with mocked HTTP transport."""

import json
from urllib.parse import parse_qsl

import httpx
import pytest

from tests.helpers import make_batch_location
from tests.integration.conftest import LOCATOR_URL, QUERY_URL

pytestmark = pytest.mark.integration


class TestReverseGeocode:
    @pytest.mark.anyio
    async def test_returns_unmatched_item_when_server_finds_no_address(
        self, locator, http
    ):
        http.post(f"{LOCATOR_URL}/reverseGeocode").mock(
            return_value=httpx.Response(
                200,
                json={
                    "error": {
                        "code": 400,
                        "message": "Unable to complete operation.",
                        "details": [
                            "Unable to find address for the specified location."
                        ],
                    }
                },
            )
        )

        result = await locator.reverse_geocode("-105.2255,40.0750", in_sr=4326)

        assert [(item.status, item.error) for item in result.items] == [
            ("unmatched", None)
        ]


class TestGeocode:
    @pytest.mark.anyio
    async def test_returns_failed_items_when_server_wants_a_token(self, locator, http):
        http.post(f"{LOCATOR_URL}/geocodeAddresses").mock(
            return_value=httpx.Response(
                200,
                json={"error": {"code": 499, "message": "Token Required"}},
            )
        )

        result = await locator.geocode(["1777 Broadway", "3065 Center Green Dr"])

        assert [(item.status, item.error["code"]) for item in result.items] == [
            ("failed", 499),
            ("failed", 499),
        ]

    @pytest.mark.anyio
    async def test_layer_query_sends_location_of_matched_item(
        self, locator, layer, standard_routes
    ):
        standard_routes.post(f"{LOCATOR_URL}/geocodeAddresses").mock(
            return_value=httpx.Response(
                200,
                json={
                    "spatialReference": {"wkid": 4326},
                    "locations": [make_batch_location(0)],
                },
            )
        )
        query_route = standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(200, json={"features": []})
        )

        result = await locator.geocode(["1777 Broadway"], out_sr=4326)
        [item] = result.items
        await layer.query(geometry=item.to_shapely(), in_sr=item.crs)

        params = dict(parse_qsl(query_route.calls[0].request.content.decode()))
        geometry = json.loads(params["geometry"])
        assert (geometry["x"], geometry["y"]) == (-105.28, 40.02)
        assert params["geometryType"] == "esriGeometryPoint"
        assert params["inSR"] == "4326"
