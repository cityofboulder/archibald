import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureService, MapService
from archibald.services.geocode_service import GeocodeService
from archibald.services.service import Service
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    MAP_SERVICE_PATH,
    REST_SERVICES_URL,
    SERVICE_PATH,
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
