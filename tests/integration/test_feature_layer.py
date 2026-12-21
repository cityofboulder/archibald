"""Integration tests for FeatureLayer — full stack with mocked HTTP transport."""

from urllib.parse import parse_qsl

import httpx
import pandas as pd
import pytest

from archibald.exceptions import ArcGISError, LayerCapabilityError
from archibald.models import QueryResult
from tests.helpers import make_edited_query_route
from tests.integration.conftest import (
    FEATURES,
    LAYER_METADATA,
    LAYER_URL,
    QUERY_URL,
)

pytestmark = pytest.mark.integration


class TestQueryRoundTrip:
    @pytest.mark.anyio
    async def test_returns_query_result_with_correct_features(
        self, layer, standard_routes
    ):
        standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(200, json={"features": FEATURES})
        )

        result = await layer.query(where="1=1", return_geometry=False)

        assert isinstance(result, QueryResult)
        assert result.features == FEATURES

    @pytest.mark.anyio
    async def test_auth_token_injected_into_request(self, layer, standard_routes):
        query_route = standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(200, json={"features": []})
        )

        await layer.query(return_geometry=False)

        assert (
            query_route.calls[0].request.headers["authorization"] == "Bearer test-token"
        )

    @pytest.mark.anyio
    async def test_crs_set_from_layer_native_spatial_reference(
        self, layer, standard_routes
    ):
        # standard_routes provides SERVICE_URL → {"spatialReference": {"latestWkid": 4326}}
        # With no out_sr, execute() falls back to layer.crs() → 4326.
        standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(200, json={"features": []})
        )

        result = await layer.query(return_geometry=True)

        assert result.crs == 4326


class TestQueryPagination:
    @pytest.mark.anyio
    async def test_aggregates_features_across_pages(self, layer, standard_routes):
        def query_side_effect(request):
            params = dict(parse_qsl(request.content.decode()))
            if params.get("returnIdsOnly") == "true":
                return httpx.Response(200, json={"objectIds": [1, 2]})
            if "objectIds" in params:
                ids = {int(oid) for oid in params["objectIds"].split(",")}
                return httpx.Response(
                    200,
                    json={
                        "features": [
                            f for f in FEATURES if f["properties"]["OBJECTID"] in ids
                        ]
                    },
                )
            return httpx.Response(
                200, json={"features": [FEATURES[0]], "exceededTransferLimit": True}
            )

        standard_routes.post(QUERY_URL).mock(side_effect=query_side_effect)

        result = await layer.query(return_geometry=False)

        assert result.features == [FEATURES[0], FEATURES[1]]


class TestDiffWhileEdited:
    @pytest.mark.anyio
    async def test_makes_no_add_for_existing_row_when_layer_is_edited_while_paging(
        self, layer, standard_routes
    ):
        standard_routes.post(QUERY_URL).mock(
            side_effect=make_edited_query_route(
                ["Alpha", "Beta", "Gamma"], deleted_after_first=1
            )
        )
        input_df = pd.DataFrame({"Name": ["Beta", "Gamma"]})

        adds, updates, deletes = await layer._diff(
            input_df, ["Name"], hash_field=None, find_deletes=True
        )

        assert adds.empty
        assert updates["OBJECTID"].tolist() == [2, 3]
        assert deletes.empty


class TestDiffLookup:
    @pytest.mark.anyio
    async def test_sends_one_key_query_when_upserting_a_few_rows(
        self, layer, standard_routes
    ):
        query_route = standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(
                200,
                json={"features": [{"attributes": {"OBJECTID": 2, "Name": "Beta"}}]},
            )
        )
        input_df = pd.DataFrame({"Name": ["Alpha", "Beta", "Gamma"]})

        _, updates, _ = await layer._diff(
            input_df, ["Name"], hash_field=None, find_deletes=False
        )

        assert query_route.call_count == 1
        params = dict(parse_qsl(query_route.calls[0].request.content.decode()))
        assert params["where"] == "Name IN ('Alpha', 'Beta', 'Gamma')"
        assert updates["OBJECTID"].tolist() == [2]


class TestQueryErrors:
    @pytest.mark.anyio
    async def test_esri_error_propagates_as_arcgis_error(self, layer, standard_routes):
        standard_routes.post(QUERY_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "error": {"code": 400, "message": "Invalid query", "details": []}
                },
            )
        )

        with pytest.raises(ArcGISError):
            await layer.query(return_geometry=False)

    @pytest.mark.anyio
    async def test_raises_when_layer_does_not_support_query(self, layer, http):
        http.get(LAYER_URL).mock(
            return_value=httpx.Response(
                200,
                json={**LAYER_METADATA, "capabilities": "Create,Update,Delete"},
            )
        )
        query_route = http.post(QUERY_URL).mock(
            return_value=httpx.Response(200, json={"features": []})
        )

        with pytest.raises(LayerCapabilityError, match="does not support query"):
            await layer.query()

        assert not query_route.called
