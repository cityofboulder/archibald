import pytest

from archibald.exceptions import InvalidServiceURL, ServiceError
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

    def test_layer_returns_same_object_when_called_again_with_same_id(
        self, feature_service
    ):
        first = feature_service.layer(0)

        again, other = feature_service.layer(0), feature_service.layer(1)

        assert (again is first, other is first) == (True, False)

    @pytest.mark.anyio
    async def test_layers_share_service_metadata_when_built_with_layer(
        self, feature_service, mock_client
    ):
        mock_client.get.return_value = make_response({"maxRecordCount": 2000})
        layers = [feature_service.layer(0), feature_service.layer(1)]

        counts = [await layer.max_record_count() for layer in layers]

        assert (counts, mock_client.get.call_count) == ([2000, 2000], 1)


class TestLayers:
    @pytest.mark.anyio
    async def test_layers_returns_layers_then_tables_in_server_order_when_listed(
        self, listed_service
    ):
        layers = await listed_service.layers()

        assert [layer.layer_id for layer in layers] == [5, 2, 0]

    @pytest.mark.anyio
    async def test_getters_send_no_request_when_layers_are_listed(
        self, listed_service, mock_client
    ):
        layers = await listed_service.layers()

        details = [
            (
                await layer.name(),
                await layer.layer_type(),
                await layer.geometry_type(),
                (await layer.fields()).names,
                (await layer.query_capabilities()).query,
            )
            for layer in layers
        ]

        assert details == [
            ("Transit", "Group Layer", None, [], False),
            ("Stops", "Feature Layer", "esriGeometryPoint", ["OBJECTID"], True),
            ("Riders", "Table", None, ["RiderID"], False),
        ]
        mock_client.get.assert_called_once_with(endpoint=f"{SERVICE_PATH}/layers")

    @pytest.mark.anyio
    async def test_layers_returns_cached_tuple_when_called_again(
        self, listed_service, mock_client
    ):
        first = await listed_service.layers()

        again = await listed_service.layers()

        assert (again is first, mock_client.get.call_count) == (True, 1)

    @pytest.mark.anyio
    async def test_layers_shares_objects_with_layer_when_called_before_or_after(
        self, listed_service
    ):
        before = listed_service.layer(2)

        layers = await listed_service.layers()

        assert layers[1] is before
        assert listed_service.layer(0) is layers[2]

    @pytest.mark.anyio
    async def test_layers_raises_with_entry_when_entry_has_no_id(
        self, feature_service, mock_client
    ):
        entry = {"name": "Stops", "type": "Feature Layer"}
        mock_client.get.return_value = make_response({"layers": [entry]})

        with pytest.raises(
            ServiceError, match=f"A layer entry of {SERVICE_PATH}/layers has no id"
        ) as exc_info:
            await feature_service.layers()

        assert (exc_info.value.code, exc_info.value.raw_response) == (-1, entry)
