import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureLayer, FeatureService


class TestFeatureService:
    def test_accepts_feature_server_path(self, mock_client):
        service = FeatureService(
            client=mock_client, service_path="services/MyService/FeatureServer"
        )

        assert service._service_path == "services/MyService/FeatureServer"

    def test_rejects_non_feature_server_path(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="FeatureServer"):
            FeatureService(
                client=mock_client, service_path="services/MyService/MapServer"
            )

    def test_layer_returns_feature_layer_when_called(self, mock_client):
        service = FeatureService(
            client=mock_client, service_path="services/MyService/FeatureServer"
        )

        layer = service.layer(0)

        assert type(layer) is FeatureLayer
