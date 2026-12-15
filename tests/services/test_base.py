import pytest

from archibald.exceptions import InvalidServiceURL
from archibald.services import FeatureService, MapService
from archibald.services.geocode_service import GeocodeService
from tests.helpers import (
    AGOL_ITEM_PAGE_URL,
    BASE_URL,
    ITEM_ID,
    ITEM_MAP_SERVER_URL,
    ITEM_PAGE_URL,
    REST_SERVICES_URL,
    SERVER_ROOT_URL,
    SERVICE_PATH,
    TRANSPORTATION_WKT,
    MinimalService,
    make_item_info,
    make_item_json,
    make_response,
)


class TestValidatePath:
    @pytest.mark.parametrize(
        "path,expected_path",
        [
            (SERVICE_PATH, SERVICE_PATH),
            (SERVICE_PATH + "/", SERVICE_PATH),
        ],
        ids=["valid_path", "trailing_slash_stripped"],
    )
    def test_valid_path(self, mock_client, path, expected_path):
        service = MinimalService(client=mock_client, service_path=path)

        assert service._service_path == expected_path

    @pytest.mark.parametrize(
        "service_type",
        ["featureserver", "FEATURESERVER", "featureServer"],
        ids=["lower", "upper", "mixed"],
    )
    def test_valid_path_keeps_casing_when_service_type_case_differs(
        self, mock_client, service_type
    ):
        path = f"services/MyService/{service_type}"

        service = MinimalService(client=mock_client, service_path=path)

        assert service._service_path == path

    @pytest.mark.parametrize(
        "path,match",
        [
            (
                "services/MyService/MapServer",
                "FeatureServer",
            ),
            (
                "services/MyService/MapServer",
                "MapServer",
            ),
        ],
        ids=["error_contains_expected_type", "error_contains_provided_path"],
    )
    def test_invalid_path_raises(self, mock_client, path, match):
        with pytest.raises(InvalidServiceURL, match=match):
            MinimalService(client=mock_client, service_path=path)


class TestFromUrl:
    @pytest.mark.parametrize(
        "suffix",
        ["", "/", "?f=pjson", "#layers", "/?token=abc#layers"],
        ids=["bare", "trailing_slash", "query", "fragment", "all"],
    )
    @pytest.mark.parametrize(
        "service_cls",
        [FeatureService, MapService, GeocodeService],
        ids=["feature_service", "map_service", "geocode_service"],
    )
    def test_from_url_returns_service_with_cleaned_url_when_url_is_absolute(
        self, mock_client, service_cls, suffix
    ):
        url = f"{REST_SERVICES_URL}/MyService/{service_cls._service_types[0]}"

        service = service_cls.from_url(mock_client, url + suffix)

        assert (type(service), service._service_path) == (service_cls, url)

    def test_from_url_raises_when_url_is_relative(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="Expected an absolute URL"):
            FeatureService.from_url(mock_client, SERVICE_PATH)

    @pytest.mark.parametrize(
        "url",
        [
            AGOL_ITEM_PAGE_URL,
            ITEM_PAGE_URL,
            f"https://gis.example.com/Portal/Home/Item.html?id={ITEM_ID}",
        ],
        ids=["agol_page", "enterprise_page", "mixed_case_page"],
    )
    def test_from_url_raises_when_url_is_item_page(self, mock_client, url):
        with pytest.raises(InvalidServiceURL, match="is a portal item page"):
            FeatureService.from_url(mock_client, url)

    def test_from_url_raises_when_service_type_does_not_match(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="ending in 'FeatureServer'"):
            FeatureService.from_url(
                mock_client, f"{REST_SERVICES_URL}/MyService/MapServer"
            )

    @pytest.mark.anyio
    async def test_metadata_request_uses_absolute_url_when_built_from_url(
        self, feature_service_from_url, mock_client
    ):
        mock_client.get.return_value = make_response({"type": "FeatureServer"})

        await feature_service_from_url._get_service_metadata()

        mock_client.get.assert_called_once_with(endpoint=BASE_URL)


class TestFromItem:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "service_cls,item",
        [
            (
                FeatureService,
                make_item_info(url=f"{REST_SERVICES_URL}/Svc/FeatureServer"),
            ),
            (MapService, make_item_info(url=f"{REST_SERVICES_URL}/Svc/MapServer")),
            (
                GeocodeService,
                make_item_info(url=f"{REST_SERVICES_URL}/Svc/GeocodeServer"),
            ),
            (MapService, make_item_info(url=f"{REST_SERVICES_URL}/Svc/mapserver/")),
        ],
        ids=["feature_service", "map_service", "geocode_service", "cleaned_lowercase"],
    )
    async def test_from_item_returns_service_at_item_url_when_given_item_info(
        self, scoped_client, sent_requests, service_cls, item
    ):
        service = await service_cls.from_item(scoped_client, item)

        assert (type(service), service._service_path, sent_requests) == (
            service_cls,
            item.url.rstrip("/"),
            [],
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    @pytest.mark.parametrize(
        "item",
        [ITEM_ID, ITEM_PAGE_URL],
        ids=["item_id", "item_page_url"],
    )
    async def test_from_item_looks_up_item_once_when_given_id_or_page_url(
        self, scoped_client, sent_requests, item
    ):
        service = await MapService.from_item(scoped_client, item)

        assert (service._service_path, len(sent_requests)) == (
            ITEM_MAP_SERVER_URL,
            1,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "item",
        [
            make_item_info(type="Feature Service", url=ITEM_MAP_SERVER_URL),
            make_item_info(url=f"{REST_SERVICES_URL}/Svc/ImageServer"),
        ],
        ids=["feature_service_item_on_map_server", "image_server"],
    )
    async def test_from_item_raises_when_item_url_is_not_expected_type(
        self, scoped_client, item
    ):
        with pytest.raises(InvalidServiceURL, match="ending in 'FeatureServer'"):
            await FeatureService.from_item(scoped_client, item)

    @pytest.mark.anyio
    async def test_from_item_raises_when_item_has_no_url(self, scoped_client):
        item = make_item_info(type="Web Map", url=None)

        with pytest.raises(InvalidServiceURL, match="'Web Map'.*has no URL"):
            await MapService.from_item(scoped_client, item)

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_item_json()], ids=["item"])
    @pytest.mark.parametrize(
        "item",
        [
            make_item_info(url=f"{ITEM_MAP_SERVER_URL}/2"),
            f"{ITEM_PAGE_URL}&sublayer=2",
        ],
        ids=["url_layer_id", "page_sublayer"],
    )
    async def test_from_item_raises_when_item_names_a_layer(self, scoped_client, item):
        with pytest.raises(
            InvalidServiceURL, match="names layer 2.* use Layer.from_item"
        ):
            await MapService.from_item(scoped_client, item)


class TestSplitLayerId:
    @pytest.mark.parametrize(
        "url,expected",
        [
            (f"{BASE_URL}/3", (BASE_URL, 3)),
            (f"{BASE_URL}/28", (BASE_URL, 28)),
            (f"{SERVICE_PATH}/0", (SERVICE_PATH, 0)),
            (BASE_URL, (BASE_URL, None)),
            (f"{BASE_URL}/query", (f"{BASE_URL}/query", None)),
            (f"{BASE_URL}/3a", (f"{BASE_URL}/3a", None)),
            (f"{BASE_URL}/٣", (f"{BASE_URL}/٣", None)),
        ],
        ids=[
            "layer_id",
            "multi_digit_layer_id",
            "relative_path",
            "no_layer_id",
            "trailing_operation",
            "alphanumeric_segment",
            "non_ascii_digit",
        ],
    )
    def test_split_layer_id_returns_url_and_id(self, url, expected):
        result = MinimalService._split_layer_id(url)

        assert result == expected


class TestGetServiceMetadata:
    @pytest.mark.anyio
    async def test_returns_response_json(self, service, mock_client):
        metadata = {"type": "FeatureServer", "layers": []}
        mock_client.get.return_value = make_response(metadata)

        result = await service._get_service_metadata()

        assert result == metadata

    @pytest.mark.anyio
    async def test_caches_result_on_first_call(self, service, mock_client):
        mock_client.get.return_value = make_response({"type": "FeatureServer"})

        await service._get_service_metadata()
        await service._get_service_metadata()

        mock_client.get.assert_called_once()

    @pytest.mark.anyio
    async def test_calls_client_with_service_path(self, service, mock_client):
        mock_client.get.return_value = make_response({"type": "FeatureServer"})

        await service._get_service_metadata()

        mock_client.get.assert_called_once_with(endpoint=SERVICE_PATH)


class TestServer:
    def test_returns_server_at_base_url_root_when_no_server_built_the_service(
        self, unmocked_service
    ):
        result = unmocked_service.server

        assert result._server_url == SERVER_ROOT_URL

    def test_returns_same_server_when_accessed_again(self, unmocked_service):
        first = unmocked_service.server

        result = unmocked_service.server

        assert result is first


class TestServicePropertyDefaults:
    @pytest.mark.parametrize(
        "method_name,expected_default",
        [
            ("crs", None),
            ("description", ""),
            ("max_record_count", 1000),
        ],
        ids=[
            "crs_defaults_to_none",
            "description_defaults_to_empty",
            "max_record_count_defaults_to_1000",
        ],
    )
    @pytest.mark.anyio
    async def test_property_returns_default_when_missing(
        self, service, mock_client, method_name, expected_default
    ):
        mock_client.get.return_value = make_response({})

        result = await getattr(service, method_name)()

        assert result == expected_default


class TestRetrieveServiceProperties:
    @pytest.mark.anyio
    async def test_returns_max_record_count(self, service, mock_client):
        mock_client.get.return_value = make_response({"maxRecordCount": 2000})

        result = await service.max_record_count()

        assert result == 2000

    @pytest.mark.anyio
    async def test_returns_service_description(self, service, mock_client):
        mock_client.get.return_value = make_response(
            {"serviceDescription": "My service"}
        )

        result = await service.description()

        assert result == "My service"

    @pytest.mark.parametrize(
        "spatial_reference,expected",
        [
            ({"latestWkid": 2876}, 2876),
            ({"wkid": 2876}, 2876),
            ({"wkid": 102100, "latestWkid": 3857}, 3857),
            ({"wkt": TRANSPORTATION_WKT}, TRANSPORTATION_WKT),
        ],
        ids=[
            "latest_wkid_only",
            "wkid_only",
            "latest_wkid_preferred_over_wkid",
            "wkt_only",
        ],
    )
    @pytest.mark.anyio
    async def test_crs_returns_declared_spatial_reference_when_present(
        self, service, mock_client, spatial_reference, expected
    ):
        mock_client.get.return_value = make_response(
            {"spatialReference": spatial_reference}
        )

        result = await service.crs()

        assert result == expected
