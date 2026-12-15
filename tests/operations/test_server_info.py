"""Tests for ServerInfoOperation."""

import pytest

from archibald.models import ServerInfo


class TestServerInfoOperation:
    @pytest.mark.anyio
    async def test_requests_rest_info_once_when_executed(
        self, server_info_operation, sent_requests
    ):
        await server_info_operation.execute()

        assert [str(request.url) for request in sent_requests] == [
            "https://example.com/arcgis/rest/info?f=json"
        ]

    @pytest.mark.anyio
    async def test_sends_no_token_when_server_is_trusted(
        self, server_info_operation, sent_requests
    ):
        await server_info_operation.execute()

        assert "Authorization" not in sent_requests[0].headers

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [{"fullVersion": "11.5.0"}], ids=["version_only"]
    )
    async def test_returns_parsed_server_info_when_executed(
        self, server_info_operation, response_body
    ):
        result = await server_info_operation.execute()

        assert result == ServerInfo._from_esri(response_body)
