import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.models.capabilities import GeocodeCapabilities
from archibald.services.geocode_service import GeocodeService
from tests.helpers import GEOCODE_SERVICE_PATH, make_geocode_metadata, make_response


class TestGeocodeServicePath:
    def test_accepts_path_when_it_ends_in_geocode_server(self, mock_client):
        service = GeocodeService(client=mock_client, service_path=GEOCODE_SERVICE_PATH)

        assert service._service_path == GEOCODE_SERVICE_PATH

    def test_raises_when_path_is_not_a_geocode_server(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="GeocodeServer"):
            GeocodeService(
                client=mock_client, service_path="services/MyService/MapServer"
            )

    def test_kind_is_geocode_server_when_constructed(self, geocode_service):
        assert geocode_service.kind == "GeocodeServer"

    def test_has_no_layers_when_constructed(self, geocode_service):
        assert not hasattr(geocode_service, "layers")


class TestGeocodeServiceMaxBatchSize:
    @pytest.mark.parametrize(
        "locator_properties, expected",
        [
            ({"MaxBatchSize": 500}, 500),
            ({"MaxBatchSize": "1000"}, 1000),
            ({}, None),
            (None, None),
        ],
        ids=["int", "string", "key-absent", "no-locator-properties"],
    )
    @pytest.mark.anyio
    async def test_returns_expected_size_when_metadata_given(
        self, geocode_service, mock_client, locator_properties, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        result = await geocode_service.max_batch_size()

        assert result == expected


class TestGeocodeServiceCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_when_metadata_given(
        self, geocode_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(capabilities="Geocode,ReverseGeocode")
        )

        result = await geocode_service.geocode_capabilities()

        assert result == GeocodeCapabilities(
            batch_geocode=True, geocode=True, reverse_geocode=True, suggest=False
        )
