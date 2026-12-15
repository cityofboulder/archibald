"""Tests for ServerTokenAuth."""

import httpx
import pytest

from archibald.auth import ServerTokenAuth
from archibald.exceptions import ConfigurationError
from tests.helpers import SERVER_ROOT_URL, inject_mock_client, make_token_response


class TestServerUrl:
    @pytest.mark.parametrize(
        "server_url",
        [SERVER_ROOT_URL, f"{SERVER_ROOT_URL}/"],
        ids=["no_trailing_slash", "trailing_slash"],
    )
    def test_sets_server_and_token_urls(self, server_url):
        auth = ServerTokenAuth("user", "pass", server_url=server_url)

        assert auth.server_url == SERVER_ROOT_URL
        assert auth.portal_url is None
        assert auth._token_url == f"{SERVER_ROOT_URL}/tokens/generateToken"

    @pytest.mark.parametrize(
        "suffix",
        ["/rest", "/rest/services", "/rest/services/Roads/MapServer/0"],
        ids=["rest", "rest_services", "layer_url"],
    )
    def test_raises_configuration_error_when_url_includes_rest(self, suffix):
        with pytest.raises(ConfigurationError, match="must be the server's root"):
            ServerTokenAuth("user", "pass", server_url=f"{SERVER_ROOT_URL}{suffix}")


class TestAsyncAuthFlow:
    @pytest.mark.anyio
    async def test_sends_token_with_the_referer_it_was_issued_for(
        self, server_auth, mocker
    ):
        mock_client = inject_mock_client(
            server_auth, make_token_response(token="server-token"), mocker
        )
        request = httpx.Request("GET", f"{SERVER_ROOT_URL}/rest/services")

        yielded = await anext(server_auth.async_auth_flow(request))

        issued_for = mock_client.post.await_args.kwargs["data"]["referer"]
        assert yielded.headers["Authorization"] == "Bearer server-token"
        assert yielded.headers["Referer"] == issued_for == SERVER_ROOT_URL
