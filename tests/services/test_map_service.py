import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import MapLayer, MapService
from tests.helpers import LAYERS_LISTING, make_response


class TestMapService:
    def test_accepts_map_server_path(self, mock_client):
        service = MapService(
            client=mock_client, service_path="services/MyService/MapServer"
        )

        assert service._service_path == "services/MyService/MapServer"

    def test_rejects_non_map_server_path(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="MapServer"):
            MapService(
                client=mock_client, service_path="services/MyService/FeatureServer"
            )

    def test_layer_returns_map_layer_when_called(self, mock_client):
        service = MapService(
            client=mock_client, service_path="services/MyService/MapServer"
        )

        layer = service.layer(0)

        assert type(layer) is MapLayer

    def test_layer_returns_same_object_when_called_again_with_same_id(
        self, mock_client
    ):
        service = MapService(
            client=mock_client, service_path="services/MyService/MapServer"
        )

        first, again = service.layer(0), service.layer(0)

        assert again is first

    @pytest.mark.anyio
    async def test_layers_returns_map_layers_when_listed(self, mock_client):
        mock_client.get.return_value = make_response(LAYERS_LISTING)
        service = MapService(
            client=mock_client, service_path="services/MyService/MapServer"
        )

        layers = await service.layers()

        assert [type(layer) for layer in layers] == [MapLayer] * 3

    def test_kind_is_map_server_when_constructed(self, mock_client):
        service = MapService(
            client=mock_client, service_path="services/MyService/MapServer"
        )

        assert service.kind == "MapServer"
