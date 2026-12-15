import re

import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureLayer, FeatureService
from tests.helpers import (
    BASE_URL,
    LAYERS_LISTING,
    LEGACY_CLASS_WARNINGS,
    make_response,
)

pytestmark = pytest.mark.filterwarnings(LEGACY_CLASS_WARNINGS)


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

    def test_layer_returns_same_object_when_called_again_with_same_id(
        self, mock_client
    ):
        service = FeatureService(
            client=mock_client, service_path="services/MyService/FeatureServer"
        )

        first, again = service.layer(0), service.layer(0)

        assert again is first

    @pytest.mark.anyio
    async def test_layers_returns_feature_layers_when_listed(self, mock_client):
        mock_client.get.return_value = make_response(LAYERS_LISTING)
        service = FeatureService(
            client=mock_client, service_path="services/MyService/FeatureServer"
        )

        layers = await service.layers()

        assert [type(layer) for layer in layers] == [FeatureLayer] * 3

    def test_kind_is_feature_server_when_constructed(self, mock_client):
        service = FeatureService(
            client=mock_client, service_path="services/MyService/FeatureServer"
        )

        assert service.kind == "FeatureServer"


class TestDeprecation:
    def test_warns_with_class_message_when_constructed(self, mock_client):
        with pytest.warns(
            DeprecationWarning, match=re.escape(FeatureService._deprecation_message)
        ):
            FeatureService(mock_client, BASE_URL)

    def test_warns_at_class_line_when_subclassed(self):
        with pytest.warns(DeprecationWarning) as record:

            class Subclass(FeatureService):
                pass

        assert [(str(w.message), w.filename) for w in record] == [
            (FeatureService._deprecation_message, __file__)
        ]
