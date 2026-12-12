import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureService, MapService
from archibald.services.geocode_service import GeocodeService
from archibald.services.layer import Layer
from archibald.services.service import Service
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    MAP_SERVICE_PATH,
    REST_SERVICES_URL,
    SERVICE_PATH,
    make_response,
)


class TestKind:
    @pytest.mark.parametrize(
        "path,expected_kind",
        [
            (SERVICE_PATH, "FeatureServer"),
            (MAP_SERVICE_PATH, "MapServer"),
            ("services/MyService/featureserver", "FeatureServer"),
            ("services/MyService/MAPSERVER", "MapServer"),
        ],
        ids=["feature_server", "map_server", "lowercase", "uppercase"],
    )
    def test_kind_is_canonical_type_when_path_ends_in_either_type(
        self, mock_client, path, expected_kind
    ):
        service = Service(client=mock_client, service_path=path)

        assert service.kind == expected_kind

    @pytest.mark.parametrize(
        "url,expected_kind",
        [
            (f"{REST_SERVICES_URL}/MyService/FeatureServer", "FeatureServer"),
            (f"{REST_SERVICES_URL}/MyService/MapServer", "MapServer"),
        ],
        ids=["feature_server", "map_server"],
    )
    def test_kind_is_url_type_when_built_from_url(
        self, mock_client, url, expected_kind
    ):
        service = Service.from_url(mock_client, url)

        assert service.kind == expected_kind

    @pytest.mark.parametrize(
        "service_cls,path,expected_kind",
        [
            (FeatureService, SERVICE_PATH, "FeatureServer"),
            (MapService, MAP_SERVICE_PATH, "MapServer"),
            (GeocodeService, GEOCODE_SERVICE_PATH, "GeocodeServer"),
        ],
        ids=["feature_service", "map_service", "geocode_service"],
    )
    def test_kind_is_class_type_when_class_accepts_one_type(
        self, mock_client, service_cls, path, expected_kind
    ):
        service = service_cls(client=mock_client, service_path=path)

        assert service.kind == expected_kind


class TestServiceTypes:
    @pytest.mark.parametrize(
        "path",
        [GEOCODE_SERVICE_PATH, "services/MyService/ImageServer"],
        ids=["geocode_server", "image_server"],
    )
    def test_init_raises_naming_both_types_when_path_is_another_type(
        self, mock_client, path
    ):
        with pytest.raises(
            InvalidServiceURL,
            match=f"Expected path ending in 'FeatureServer' or 'MapServer', got: {path}",
        ):
            Service(client=mock_client, service_path=path)


class TestLayer:
    @pytest.mark.parametrize(
        "path,layer_id",
        [(SERVICE_PATH, 0), (MAP_SERVICE_PATH, 3)],
        ids=["feature_server", "map_server"],
    )
    def test_layer_returns_layer_of_this_service_when_called(
        self, mock_client, path, layer_id
    ):
        service = Service(client=mock_client, service_path=path)

        layer = service.layer(layer_id)

        assert (type(layer), layer.service, layer._layer_path) == (
            Layer,
            service,
            f"{path}/{layer_id}",
        )

    def test_layer_sends_no_request_when_called(self, feature_service, mock_client):
        feature_service.layer(0)

        assert mock_client.method_calls == []

    @pytest.mark.anyio
    async def test_layers_share_service_metadata_when_built_with_layer(
        self, feature_service, mock_client
    ):
        mock_client.get.return_value = make_response({"maxRecordCount": 2000})
        layers = [feature_service.layer(0), feature_service.layer(1)]

        counts = [await layer.max_record_count() for layer in layers]

        assert (counts, mock_client.get.call_count) == ([2000, 2000], 1)
