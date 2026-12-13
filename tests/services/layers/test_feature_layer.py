"""Tests for FeatureLayer, the 1.x Layer of a FeatureServer."""

import re
import warnings

import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureLayer, FeatureService
from tests.helpers import (
    BASE_URL,
    ITEM_MAP_SERVER_URL,
    LAYERS_LISTING,
    MAP_SERVICE_PATH,
    REST_SERVICES_URL,
    SERVICE_PATH,
    make_item_info,
)


class TestInit:
    @pytest.mark.parametrize(
        "construct",
        [
            lambda client: FeatureLayer(client, SERVICE_PATH, 0),
            lambda client: FeatureLayer(
                client=client, service_path=SERVICE_PATH, layer_id=0
            ),
            lambda client: FeatureLayer(client, SERVICE_PATH, layer_id=0),
        ],
        ids=["positional", "keywords", "mixed"],
    )
    def test_legacy_args_build_feature_service_with_warning(
        self, mock_client, construct
    ):
        with pytest.warns(
            DeprecationWarning,
            match=re.escape(
                "Passing client and service_path to FeatureLayer() is deprecated"
            ),
        ):
            layer = construct(mock_client)

        assert (type(layer), type(layer.service), layer._layer_path) == (
            FeatureLayer,
            FeatureService,
            f"{SERVICE_PATH}/0",
        )

    def test_legacy_warning_points_at_caller(self, mock_client):
        with pytest.warns(DeprecationWarning) as record:
            FeatureLayer(mock_client, SERVICE_PATH, 0)

        assert record[0].filename == __file__

    def test_service_form_does_not_warn(self, feature_service):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            layer = FeatureLayer(feature_service, 0)

        assert layer.service is feature_service

    @pytest.mark.parametrize(
        "construct,match",
        [
            (
                lambda client: FeatureLayer(client, SERVICE_PATH, 0, 1),
                "too many positional arguments",
            ),
            (
                lambda client: FeatureLayer(client, SERVICE_PATH, 0, layer_id=0),
                "multiple values for argument 'layer_id'",
            ),
            (
                lambda client: FeatureLayer(client=client, service_path=SERVICE_PATH),
                "missing a required argument: 'layer_id'",
            ),
            (
                lambda client: FeatureLayer(
                    client=client, service_path=SERVICE_PATH, layer_id=0, extra=1
                ),
                "unexpected keyword argument 'extra'",
            ),
        ],
        ids=["too_many", "duplicate", "missing", "unexpected"],
    )
    def test_legacy_args_raise_when_they_do_not_bind(
        self, mock_client, construct, match
    ):
        with pytest.raises(
            TypeError, match=re.escape("FeatureLayer.__init__(): ") + f".*{match}"
        ):
            construct(mock_client)

    def test_init_raises_when_service_is_a_map_server(self, map_service):
        with pytest.raises(
            InvalidServiceURL,
            match=re.escape("Expected a service ending in 'FeatureServer', got: "),
        ):
            FeatureLayer(map_service, 0)

    def test_legacy_args_raise_when_path_is_a_map_server(self, mock_client):
        with (
            pytest.warns(DeprecationWarning),
            pytest.raises(
                InvalidServiceURL, match="Expected path ending in 'FeatureServer'"
            ),
        ):
            FeatureLayer(mock_client, MAP_SERVICE_PATH, 0)


class TestFromUrl:
    def test_from_url_returns_feature_layer_when_url_is_a_feature_server(
        self, mock_client
    ):
        layer = FeatureLayer.from_url(mock_client, f"{BASE_URL}/3")

        assert (type(layer), type(layer.service)) == (FeatureLayer, FeatureService)

    def test_from_url_raises_when_url_is_a_map_server(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="ending in 'FeatureServer'"):
            FeatureLayer.from_url(
                mock_client, f"{REST_SERVICES_URL}/MyService/MapServer/0"
            )


class TestFromItem:
    @pytest.mark.anyio
    async def test_from_item_returns_feature_layer_when_item_url_is_a_feature_server(
        self, scoped_client
    ):
        item = make_item_info(url=f"{REST_SERVICES_URL}/MyService/FeatureServer/4")

        layer = await FeatureLayer.from_item(scoped_client, item)

        assert (type(layer), type(layer.service)) == (FeatureLayer, FeatureService)

    @pytest.mark.anyio
    async def test_from_item_raises_when_item_url_is_a_map_server(self, scoped_client):
        item = make_item_info(type="Feature Service", url=f"{ITEM_MAP_SERVER_URL}/4")

        with pytest.raises(InvalidServiceURL, match="ending in 'FeatureServer'"):
            await FeatureLayer.from_item(scoped_client, item)

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [LAYERS_LISTING], ids=["listing"])
    async def test_from_item_returns_feature_layer_when_layer_name_matches(
        self, scoped_client
    ):
        item = make_item_info(url=f"{REST_SERVICES_URL}/MyService/FeatureServer")

        layer = await FeatureLayer.from_item(scoped_client, item, layer_name="Stops")

        assert (type(layer), type(layer.service)) == (FeatureLayer, FeatureService)
