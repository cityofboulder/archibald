"""Tests for MapLayer, the 1.x Layer of a MapServer."""

# These tests call the 1.x constructor, which type checkers don't know.
# pyright: reportCallIssue=false

import re

import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import MapLayer, MapService
from tests.helpers import (
    LEGACY_CLASS_WARNINGS,
    LAYERS_LISTING,
    MAP_SERVICE_PATH,
    REST_SERVICES_URL,
    SERVICE_PATH,
    make_item_info,
)

pytestmark = pytest.mark.filterwarnings(LEGACY_CLASS_WARNINGS)


class TestInit:
    def test_legacy_args_build_map_service_with_warning(self, mock_client):
        with pytest.warns(
            DeprecationWarning,
            match=re.escape(MapLayer._deprecation_message),
        ):
            layer = MapLayer(
                client=mock_client, service_path=MAP_SERVICE_PATH, layer_id=0
            )

        assert (type(layer), type(layer.service), layer._layer_path) == (
            MapLayer,
            MapService,
            f"{MAP_SERVICE_PATH}/0",
        )

    def test_init_raises_when_service_is_a_feature_server(self, feature_service):
        with pytest.raises(
            InvalidServiceURL,
            match=re.escape("Expected a service ending in 'MapServer', got: "),
        ):
            MapLayer(feature_service, 0)

    def test_legacy_args_raise_when_path_is_a_feature_server(self, mock_client):
        with (
            pytest.warns(DeprecationWarning),
            pytest.raises(
                InvalidServiceURL, match="Expected path ending in 'MapServer'"
            ),
        ):
            MapLayer(mock_client, SERVICE_PATH, 0)


class TestFromUrl:
    def test_from_url_returns_map_layer_when_url_is_a_map_server(self, mock_client):
        layer = MapLayer.from_url(
            mock_client, f"{REST_SERVICES_URL}/MyService/MapServer/3"
        )

        assert (type(layer), type(layer.service)) == (MapLayer, MapService)

    def test_from_url_raises_when_url_is_a_feature_server(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="ending in 'MapServer'"):
            MapLayer.from_url(
                mock_client, f"{REST_SERVICES_URL}/MyService/FeatureServer/0"
            )


class TestFromItem:
    @pytest.mark.anyio
    async def test_from_item_returns_map_layer_when_item_url_is_a_map_server(
        self, scoped_client
    ):
        item = make_item_info(url=f"{REST_SERVICES_URL}/MyService/MapServer/4")

        layer = await MapLayer.from_item(scoped_client, item)

        assert (type(layer), type(layer.service)) == (MapLayer, MapService)

    @pytest.mark.anyio
    async def test_from_item_raises_when_item_url_is_a_feature_server(
        self, scoped_client
    ):
        item = make_item_info(url=f"{REST_SERVICES_URL}/MyService/FeatureServer/4")

        with pytest.raises(InvalidServiceURL, match="ending in 'MapServer'"):
            await MapLayer.from_item(scoped_client, item)

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [LAYERS_LISTING], ids=["listing"])
    async def test_from_item_returns_map_layer_when_layer_name_matches(
        self, scoped_client
    ):
        item = make_item_info(url=f"{REST_SERVICES_URL}/MyService/MapServer")

        layer = await MapLayer.from_item(scoped_client, item, layer_name="Stops")

        assert (type(layer), type(layer.service)) == (MapLayer, MapService)
