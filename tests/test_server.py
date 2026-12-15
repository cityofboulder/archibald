"""Tests for Server."""

from dataclasses import replace

import pytest

from archibald.client import ArchieClient
from archibald.exceptions import ConfigurationError, InvalidServiceURL
from archibald.models import ServerInfo
from archibald.server import Server
from tests.helpers import (
    OTHER_SERVER_ROOT_URL,
    REST_SERVICES_URL,
    SERVER_ROOT_URL,
    StaticTokenAuth,
    make_service_info,
)


class TestInit:
    @pytest.mark.parametrize(
        "client_kwargs,server_url,expected",
        [
            (
                {"auth": StaticTokenAuth("t", server_url=OTHER_SERVER_ROOT_URL)},
                None,
                OTHER_SERVER_ROOT_URL,
            ),
            (
                {
                    "auth": StaticTokenAuth("t", server_url=OTHER_SERVER_ROOT_URL),
                    "base_url": REST_SERVICES_URL,
                },
                None,
                SERVER_ROOT_URL,
            ),
            (
                {"base_url": REST_SERVICES_URL},
                f"{OTHER_SERVER_ROOT_URL}/",
                OTHER_SERVER_ROOT_URL,
            ),
        ],
        ids=[
            "auth_server_url",
            "base_url_before_auth",
            "explicit_trailing_slash",
        ],
    )
    def test_resolves_server_root_when_urls_vary(
        self, client_kwargs, server_url, expected
    ):
        client = ArchieClient(**client_kwargs)

        server = Server(client, server_url=server_url)

        assert server._server_url == expected

    def test_raises_configuration_error_when_auth_names_only_a_portal(self):
        client = ArchieClient(StaticTokenAuth("t", portal_url=OTHER_SERVER_ROOT_URL))

        with pytest.raises(ConfigurationError, match="Server needs a server URL"):
            Server(client)

    @pytest.mark.parametrize(
        "suffix",
        ["/rest", "/rest/services"],
        ids=["rest", "rest_services"],
    )
    def test_raises_configuration_error_when_server_url_has_rest_segment(
        self, client, suffix
    ):
        with pytest.raises(ConfigurationError, match=r"Server\.from_url\(\)"):
            Server(client, server_url=f"{OTHER_SERVER_ROOT_URL}{suffix}")


class TestFromUrl:
    @pytest.mark.parametrize(
        "url,expected",
        [
            (
                "https://gis.example.org:6443/ags/rest/services/rest/Roads/MapServer/0?f=html#top",
                "https://gis.example.org:6443/ags",
            ),
            (f"{OTHER_SERVER_ROOT_URL}/rest", OTHER_SERVER_ROOT_URL),
            ("https://gis.example.org/rest/services", "https://gis.example.org"),
        ],
        ids=["layer_url", "ends_in_rest", "host_root"],
    )
    def test_returns_server_at_url_root_when_url_is_on_the_server(
        self, client, url, expected
    ):
        server = Server.from_url(client, url)

        assert server._server_url == expected

    @pytest.mark.parametrize(
        "url",
        ["Parks/rest/FeatureServer", OTHER_SERVER_ROOT_URL],
        ids=["relative", "no_rest_segment"],
    )
    def test_raises_invalid_service_url_when_url_names_no_server(self, client, url):
        with pytest.raises(InvalidServiceURL, match="full URL containing '/rest/'"):
            Server.from_url(client, url)


class TestInfo:
    @pytest.mark.anyio
    async def test_requests_rest_info_once_when_called(
        self, scoped_client, sent_requests
    ):
        await Server(scoped_client).info()

        assert [str(request.url) for request in sent_requests] == [
            "https://example.com/arcgis/rest/info?f=json"
        ]

    @pytest.mark.anyio
    async def test_sends_no_token_when_server_is_trusted(
        self, scoped_client, sent_requests
    ):
        await Server(scoped_client).info()

        assert "Authorization" not in sent_requests[0].headers

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [{"fullVersion": "11.5.0"}], ids=["version_only"]
    )
    async def test_returns_parsed_server_info_when_called(
        self, scoped_client, response_body
    ):
        result = await Server(scoped_client).info()

        assert result == ServerInfo._from_esri(response_body)


class TestFolders:
    @pytest.mark.anyio
    async def test_returns_root_folders_when_called(
        self, mocker, server, directory_listing
    ):
        execute = mocker.patch.object(
            server._directory_op,
            "execute",
            autospec=True,
            return_value=directory_listing,
        )

        result = await server.folders()

        execute.assert_awaited_once_with()
        assert result == directory_listing.folders


class TestService:
    @pytest.mark.parametrize(
        "service",
        [
            "osmp/Trails/FeatureServer",
            "/osmp/Trails/FeatureServer/",
            replace(
                make_service_info("osmp/Trails"),
                url="https://other.example.org/arcgis/rest/services/osmp/Trails/FeatureServer",
            ),
        ],
        ids=["path", "padded_path", "service_info_from_other_host"],
    )
    def test_returns_service_on_this_server_when_service_varies(self, server, service):
        result = server.service(service)

        assert result._service_path == f"{REST_SERVICES_URL}/osmp/Trails/FeatureServer"

    def test_returns_same_service_when_path_is_asked_again(self, server):
        first = server.service("osmp/Trails/FeatureServer")

        result = server.service("/osmp/Trails/FeatureServer/")

        assert result is first

    def test_links_service_back_to_server_when_built(self, server):
        result = server.service("osmp/Trails/FeatureServer")

        assert result.server is server

    def test_raises_invalid_service_url_when_type_has_no_service_class(self, server):
        with pytest.raises(InvalidServiceURL, match="'FeatureServer' or 'MapServer'"):
            server.service(make_service_info("osmp/Tools", "GPServer"))


class TestServices:
    @pytest.mark.anyio
    async def test_returns_folder_services_when_folder_is_given(
        self, mocker, server, directory_listing
    ):
        execute = mocker.patch.object(
            server._directory_op,
            "execute",
            autospec=True,
            return_value=directory_listing,
        )

        result = await server.services("osmp")

        execute.assert_awaited_once_with("osmp")
        assert result == directory_listing.services


class TestWalk:
    @pytest.mark.anyio
    async def test_returns_listing_of_all_folders_when_called(self, mocker, server):
        execute = mocker.patch.object(server._directory_op, "execute", autospec=True)

        result = await server.walk()

        execute.assert_awaited_once_with(all_folders=True)
        assert result is execute.return_value
