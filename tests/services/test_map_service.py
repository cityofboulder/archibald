import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import MapLayer, MapService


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
