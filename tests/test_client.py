from __future__ import annotations

import anyio
import httpx
import pytest
from unittest.mock import AsyncMock

from archibald.auth import NoAuth
from archibald.client import ArchieClient
from archibald.exceptions import (
    ConfigurationError,
    InvalidServiceURL,
    ServiceError,
    TokenExpiredError,
    TokenMissingError,
)
from archibald.models import ServerInfo
from archibald.serializers._features import DEFAULT_MAX_BATCH_BYTES, MAX_BATCH_BYTES
from tests.helpers import (
    REST_SERVICES_URL,
    SERVER_ROOT_URL,
    StaticTokenAuth,
    inject_mock_client,
    make_response,
)


class TestValidateBaseUrl:
    @pytest.mark.parametrize(
        "base_url",
        [
            "https://example.com/arcgis/rest/services",
            "https://example.com/arcgis/rest/services/",
        ],
        ids=["exact-match", "trailing-slash-stripped"],
    )
    def test_accepts_valid_base_url(self, base_url):
        client = ArchieClient(base_url=base_url, auth=StaticTokenAuth("token"))

        assert client._base_url == "https://example.com/arcgis/rest/services"

    @pytest.mark.parametrize(
        "base_url",
        [
            "https://example.com/arcgis",
            "https://example.com/arcgis/rest",
            "https://example.com/arcgis/rest/services/MyService/FeatureServer",
        ],
        ids=["missing-rest-services", "missing-services-segment", "too-specific"],
    )
    def test_raises_for_invalid_base_url(self, base_url):
        with pytest.raises(InvalidServiceURL, match="rest/services"):
            ArchieClient(base_url=base_url, auth=StaticTokenAuth("token"))


class TestBuildUrl:
    @pytest.mark.parametrize(
        "base_url, url, endpoint, expected",
        [
            (
                REST_SERVICES_URL,
                None,
                "FeatureServer/0/query",
                f"{REST_SERVICES_URL}/FeatureServer/0/query",
            ),
            (
                REST_SERVICES_URL,
                "https://other.com/service",
                "query",
                "https://other.com/service/query",
            ),
            (
                f"{REST_SERVICES_URL}/",
                None,
                "/FeatureServer/0",
                f"{REST_SERVICES_URL}/FeatureServer/0",
            ),
            (
                REST_SERVICES_URL,
                None,
                None,
                REST_SERVICES_URL,
            ),
            (
                None,
                "https://other.com/service",
                "query",
                "https://other.com/service/query",
            ),
            (
                REST_SERVICES_URL,
                None,
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
            ),
            (
                REST_SERVICES_URL,
                None,
                "https://other.com/arcgis/rest/services/X/FeatureServer/",
                "https://other.com/arcgis/rest/services/X/FeatureServer",
            ),
            (
                None,
                None,
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
            ),
            (
                REST_SERVICES_URL,
                "https://other.com/service",
                "https://third.com/arcgis/rest/services/X/FeatureServer/0",
                "https://third.com/arcgis/rest/services/X/FeatureServer/0",
            ),
        ],
        ids=[
            "endpoint-appended-to-base",
            "url-overrides-base",
            "slashes-normalised",
            "no-endpoint-returns-base",
            "url-without-base",
            "absolute-endpoint-ignores-base",
            "absolute-endpoint-trailing-slash-stripped",
            "absolute-endpoint-without-base",
            "absolute-endpoint-ignores-url",
        ],
    )
    def test_build_url(self, base_url, url, endpoint, expected):
        client = ArchieClient(base_url=base_url, auth=StaticTokenAuth("token"))

        result = client._build_url(url, endpoint)

        assert result == expected

    @pytest.mark.parametrize(
        "endpoint",
        ["FeatureServer/0/query", None],
        ids=["relative-endpoint", "no-endpoint"],
    )
    def test_build_url_raises_when_no_base_url_or_url(self, static_auth, endpoint):
        client = ArchieClient(static_auth)

        with pytest.raises(ConfigurationError, match="has no base_url"):
            client._build_url(None, endpoint)


class TestEnforceFormat:
    @pytest.mark.parametrize(
        "incoming, expected_f",
        [
            ({}, "json"),
            ({"f": "html"}, "json"),
            ({"f": "geojson"}, "geojson"),
        ],
        ids=["absent-gets-json", "other-overwritten-with-json", "geojson-preserved"],
    )
    def test_enforce_format_f_value(self, client, incoming, expected_f):
        result = client._enforce_format(incoming)

        assert result["f"] == expected_f

    def test_does_not_mutate_input(self, client):
        original = {"f": "html", "where": "1=1"}

        client._enforce_format(original)

        assert original == {"f": "html", "where": "1=1"}

    def test_preserves_other_params(self, client):
        result = client._enforce_format({"where": "1=1", "outFields": "*"})

        assert result["where"] == "1=1"
        assert result["outFields"] == "*"


class TestGet:
    @pytest.mark.anyio
    async def test_sends_get_method(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.get()

        assert mock.request.call_args[0][0] == "GET"

    @pytest.mark.anyio
    async def test_enforces_f_json_in_params(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.get(params={"where": "1=1"})

        assert mock.request.call_args[1]["params"]["f"] == "json"

    @pytest.mark.anyio
    async def test_preserves_geojson_in_params(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.get(params={"f": "geojson"})

        assert mock.request.call_args[1]["params"]["f"] == "geojson"

    @pytest.mark.anyio
    async def test_forwards_kwargs_to_httpx(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.get(timeout=30)

        assert mock.request.call_args[1]["timeout"] == 30

    @pytest.mark.anyio
    async def test_sends_to_constructed_url(self, mocker):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
        )
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.get(endpoint="FeatureServer/0/query")

        assert (
            mock.request.call_args[0][1]
            == "https://example.com/arcgis/rest/services/FeatureServer/0/query"
        )


class TestPost:
    @pytest.mark.anyio
    async def test_sends_post_method(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.post()

        assert mock.request.call_args[0][0] == "POST"

    @pytest.mark.anyio
    async def test_enforces_f_json_in_data(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.post(data={"adds": "[]"})

        assert mock.request.call_args[1]["data"]["f"] == "json"

    @pytest.mark.anyio
    async def test_preserves_geojson_in_data(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.post(data={"f": "geojson"})

        assert mock.request.call_args[1]["data"]["f"] == "geojson"

    @pytest.mark.anyio
    async def test_query_params_are_separate_from_data(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.post(params={"token": "abc"}, data={"adds": "[]"})

        assert "token" in mock.request.call_args[1]["params"]
        assert "adds" in mock.request.call_args[1]["data"]

    @pytest.mark.anyio
    async def test_forwards_kwargs_to_httpx(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.post(timeout=30)

        assert mock.request.call_args[1]["timeout"] == 30


class TestRequest:
    @pytest.mark.anyio
    async def test_raises_on_http_error(self, client, mocker):
        inject_mock_client(client, make_response({}, status_code=404), mocker)

        with pytest.raises(httpx.HTTPStatusError):
            await client._request("GET", "https://example.com")

    @pytest.mark.anyio
    async def test_raises_esri_envelope_error(self, client, mocker):
        inject_mock_client(
            client,
            make_response(
                {"error": {"code": 500, "message": "Internal error", "details": []}}
            ),
            mocker,
        )

        with pytest.raises(ServiceError):
            await client._request("GET", "https://example.com")

    @pytest.mark.anyio
    async def test_returns_response_on_success(self, client, mocker):
        inject_mock_client(client, make_response({"result": "ok"}), mocker)

        response = await client._request("GET", "https://example.com")

        assert response.json() == {"result": "ok"}


class TestRequestWithRefresh:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "exc_class",
        [TokenExpiredError, TokenMissingError],
        ids=["498-token-expired", "499-token-missing"],
    )
    async def test_refreshes_and_retries_once_on_token_error(
        self, exc_class, client, mocker
    ):
        force_refresh = mocker.patch.object(
            client._auth, "force_refresh", new_callable=AsyncMock
        )
        request_mock = mocker.patch.object(
            client,
            "_request",
            new_callable=AsyncMock,
            side_effect=[exc_class(code=498, message="expired"), make_response({})],
        )

        await client._request_with_refresh("GET", "https://example.com")

        force_refresh.assert_awaited_once()
        assert request_mock.await_count == 2

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "exc_class",
        [TokenExpiredError, TokenMissingError],
        ids=["498-token-expired", "499-token-missing"],
    )
    async def test_propagates_if_retry_also_fails(self, exc_class, client, mocker):
        mocker.patch.object(client._auth, "force_refresh", new_callable=AsyncMock)
        mocker.patch.object(
            client,
            "_request",
            new_callable=AsyncMock,
            side_effect=exc_class(code=498, message="expired"),
        )

        with pytest.raises(exc_class):
            await client._request_with_refresh("GET", "https://example.com")


class TestTokenScoping:
    @pytest.mark.parametrize(
        "portal_url,base_url,expected",
        [
            (
                "https://www.arcgis.com",
                REST_SERVICES_URL,
                {("https", "www.arcgis.com"), ("https", "example.com")},
            ),
            (None, REST_SERVICES_URL, {("https", "example.com")}),
            (
                "https://portal.example.org/portal",
                None,
                {("https", "portal.example.org")},
            ),
            (None, None, set()),
            (
                None,
                "https://GIS.Example.com:6443/arcgis/rest/services",
                {("https", "gis.example.com")},
            ),
            (
                None,
                "http://gis.example.com/arcgis/rest/services",
                {("http", "gis.example.com"), ("https", "gis.example.com")},
            ),
        ],
        ids=[
            "base_and_portal",
            "base_only",
            "portal_only",
            "neither",
            "case_and_port",
            "configured_as_http",
        ],
    )
    def test_trusted_origins_come_from_base_url_and_portal_when_set(
        self, portal_url, base_url, expected
    ):
        client = ArchieClient(StaticTokenAuth("t", portal_url), base_url=base_url)

        assert client._trusted_origins == expected

    @pytest.mark.parametrize(
        "portal_url,base_url,url,expected",
        [
            (None, REST_SERVICES_URL, "https://EXAMPLE.com:8443/x", True),
            (
                "https://portal.example.org/portal",
                None,
                "https://portal.example.org/x",
                True,
            ),
            ("https://www.arcgis.com", None, "https://services3.arcgis.com/x", True),
            (
                None,
                "https://services1.arcgis.com/org/arcgis/rest/services",
                "https://tiles.arcgis.com/x",
                True,
            ),
            (
                "https://portal.example.org/portal",
                None,
                "https://services3.arcgis.com/x",
                False,
            ),
            ("https://www.arcgis.com", None, "https://arcgis.com.evil.com/x", False),
            ("https://www.arcgis.com", REST_SERVICES_URL, "https://evil.com/x", False),
            (None, None, "https://example.com/x", False),
            (None, REST_SERVICES_URL, "http://example.com/x", False),
            (
                None,
                "http://gis.example.com/arcgis/rest/services",
                "http://gis.example.com/x",
                True,
            ),
            (
                None,
                "http://gis.example.com/arcgis/rest/services",
                "https://gis.example.com/x",
                True,
            ),
            ("https://www.arcgis.com", None, "http://services3.arcgis.com/x", False),
            ("http://www.arcgis.com", None, "http://www.arcgis.com/x", False),
        ],
        ids=[
            "base_host_any_case_and_port",
            "portal_host",
            "arcgis_online_subdomain_via_portal",
            "arcgis_online_subdomain_via_base_url",
            "arcgis_online_subdomain_with_enterprise_portal",
            "lookalike_domain",
            "other_host",
            "nothing_trusted",
            "http_to_https_host",
            "http_to_http_host",
            "https_to_http_host",
            "http_to_arcgis_online_subdomain",
            "http_to_arcgis_online_configured_as_http",
        ],
    )
    def test_is_trusted_url(self, portal_url, base_url, url, expected):
        client = ArchieClient(StaticTokenAuth("t", portal_url), base_url=base_url)

        assert client._is_trusted_url(url) is expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "url,expected",
        [
            (f"{REST_SERVICES_URL}/MyService/FeatureServer", "Bearer test-token"),
            ("https://www.arcgis.com/sharing/rest/portals/self", "Bearer test-token"),
            (
                "https://services3.arcgis.com/org/arcgis/rest/services",
                "Bearer test-token",
            ),
            ("https://evil.com/arcgis/rest/services", None),
            ("http://example.com/arcgis/rest/services", None),
        ],
        ids=[
            "base_url_host",
            "portal_host",
            "arcgis_online_subdomain",
            "other_host",
            "http_to_https_host",
        ],
    )
    async def test_sends_token_only_when_url_is_trusted(
        self, scoped_client, sent_requests, url, expected
    ):
        await scoped_client.get(url)

        assert sent_requests[0].headers.get("Authorization") == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,exc_class",
        [
            ({"error": {"code": 498, "message": "Invalid Token"}}, TokenExpiredError),
            ({"error": {"code": 499, "message": "Token Required"}}, TokenMissingError),
        ],
        ids=["498-token-expired", "499-token-missing"],
    )
    async def test_raises_without_refresh_when_untrusted_host_returns_token_error(
        self, scoped_client, sent_requests, response_body, exc_class, mocker
    ):
        force_refresh = mocker.patch.object(
            scoped_client.auth, "force_refresh", new_callable=AsyncMock
        )
        match = (
            "no token was sent to 'evil.com', because it isn't the base_url or "
            "sign-in host"
        )

        with pytest.raises(exc_class, match=match) as excinfo:
            await scoped_client.get("https://evil.com/arcgis/rest/services")

        force_refresh.assert_not_awaited()
        assert len(sent_requests) == 1
        assert excinfo.value.code == response_body["error"]["code"]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [{"error": {"code": 499, "message": "Token Required"}}],
        ids=["499-token-missing"],
    )
    @pytest.mark.parametrize(
        "url,host",
        [
            ("http://example.com/arcgis/rest/services", "example.com"),
            ("http://services3.arcgis.com/x", "services3.arcgis.com"),
        ],
        ids=["base_url_host", "arcgis_online_subdomain"],
    )
    async def test_error_blames_scheme_when_trusted_host_is_requested_over_http(
        self, scoped_client, url, host
    ):
        match = f"no token was sent to '{host}', because the URL isn't https"

        with pytest.raises(TokenMissingError, match=match):
            await scoped_client.get(url)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [{"error": {"code": 499, "message": "Token Required"}}],
        ids=["499-token-missing"],
    )
    @pytest.mark.parametrize(
        "url",
        [REST_SERVICES_URL, "https://other.com/arcgis/rest/services"],
        ids=["base_url_host", "other_host"],
    )
    async def test_raises_without_retry_when_client_has_no_credentials(
        self, anonymous_client, sent_requests, url
    ):
        match = "no token was sent, because the client has no credentials"

        with pytest.raises(TokenMissingError, match=match):
            await anonymous_client.get(url)

        assert len(sent_requests) == 1

    def test_trusts_server_url_when_auth_signs_in_to_a_server(self):
        client = ArchieClient(StaticTokenAuth("t", server_url=SERVER_ROOT_URL))

        assert client._trusted_origins == {("https", "example.com")}


class TestServerInfo:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "url,expected",
        [
            (None, "https://example.com/arcgis/rest/info?f=json"),
            (
                "https://gis.example.org:6443/ags/rest/services/rest/Roads/MapServer/0?f=html#top",
                "https://gis.example.org:6443/ags/rest/info?f=json",
            ),
            (
                "https://gis.example.org/portal/sharing/rest",
                "https://gis.example.org/portal/sharing/rest/info?f=json",
            ),
        ],
        ids=["base_url_by_default", "layer_url", "ends_in_rest"],
    )
    async def test_requests_rest_info_of_the_server_behind_the_url(
        self, scoped_client, sent_requests, url, expected
    ):
        await scoped_client.server_info(url)

        assert [str(request.url) for request in sent_requests] == [expected]

    @pytest.mark.anyio
    async def test_sends_no_token_when_server_is_trusted(
        self, scoped_client, sent_requests
    ):
        await scoped_client.server_info()

        assert "Authorization" not in sent_requests[0].headers

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [{"fullVersion": "11.5.0"}], ids=["version_only"]
    )
    async def test_returns_parsed_response(self, scoped_client, response_body):
        result = await scoped_client.server_info()

        assert result == ServerInfo._from_esri(response_body)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "url",
        ["Parks/rest/FeatureServer", "https://gis.example.org/portal"],
        ids=["relative", "no_rest_segment"],
    )
    async def test_raises_invalid_service_url_when_url_names_no_server(
        self, scoped_client, sent_requests, url
    ):
        with pytest.raises(InvalidServiceURL, match="full URL containing '/rest/'"):
            await scoped_client.server_info(url)

        assert sent_requests == []

    @pytest.mark.anyio
    async def test_raises_configuration_error_when_no_url_or_base_url(self):
        client = ArchieClient()

        with pytest.raises(ConfigurationError, match="needs a server"):
            await client.server_info()


class TestLifecycle:
    def test_client_starts_as_none(self, client):
        assert client._client is None

    @pytest.mark.anyio
    async def test_client_created_on_first_request(self, client, mocker):
        inject_mock_client(client, make_response({}), mocker)

        await client.get()

        assert client._client is not None

    @pytest.mark.anyio
    async def test_aclose_closes_internal_client(self, client, mocker):
        mock = inject_mock_client(client, make_response({}), mocker)

        await client.aclose()

        mock.aclose.assert_awaited_once()

    @pytest.mark.anyio
    async def test_aclose_is_idempotent(self, client, mocker):
        inject_mock_client(client, make_response({}), mocker)

        await client.aclose()
        await client.aclose()

    @pytest.mark.anyio
    async def test_context_manager_closes_on_exit(self, mocker):
        async with ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
        ) as client:
            mock = inject_mock_client(client, make_response({}), mocker)

        mock.aclose.assert_awaited_once()


class TestInit:
    @pytest.mark.anyio
    async def test_default_timeout_is_60(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
        )

        inner = await client._get_client()

        assert inner.timeout.read == 60.0
        await client.aclose()

    @pytest.mark.anyio
    async def test_custom_timeout_forwarded(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            timeout=120.0,
        )

        inner = await client._get_client()

        assert inner.timeout.read == 120.0
        await client.aclose()

    @pytest.mark.anyio
    async def test_no_timeout_accepted(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            timeout=None,
        )

        inner = await client._get_client()

        assert inner.timeout == httpx.Timeout(None)
        await client.aclose()

    def test_default_max_concurrent_requests_is_20(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
        )

        assert client._request_limiter.total_tokens == 20

    def test_custom_max_concurrent_requests_forwarded(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            max_concurrent_requests=2,
        )

        assert client._request_limiter.total_tokens == 2

    def test_default_max_concurrent_jobs_is_4(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
        )

        assert client._job_limiter.total_tokens == 4

    def test_custom_max_concurrent_jobs_forwarded(self):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            max_concurrent_jobs=8,
        )

        assert client._job_limiter.total_tokens == 8

    @pytest.mark.parametrize(
        "kwargs, expected",
        [({}, 300.0), ({"job_timeout": 900.0}, 900.0)],
        ids=["default", "custom"],
    )
    def test_job_timeout(self, kwargs, expected):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            **kwargs,
        )

        assert client._job_timeout == expected

    @pytest.mark.parametrize(
        "kwargs, expected",
        [
            ({}, None),
            ({"use_server_async": True}, True),
            ({"use_server_async": False}, False),
        ],
        ids=["default-auto", "true", "false"],
    )
    def test_use_server_async(self, kwargs, expected):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            **kwargs,
        )

        assert client._use_server_async is expected

    @pytest.mark.parametrize(
        "kwargs, expected",
        [
            ({}, DEFAULT_MAX_BATCH_BYTES),
            ({"max_batch_bytes": 1}, 1),
            ({"max_batch_bytes": MAX_BATCH_BYTES}, MAX_BATCH_BYTES),
        ],
        ids=["default", "minimum", "ceiling"],
    )
    def test_max_batch_bytes(self, kwargs, expected):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            **kwargs,
        )

        assert client._max_batch_bytes == expected

    @pytest.mark.parametrize(
        "max_batch_bytes",
        [0, -1, MAX_BATCH_BYTES + 1],
        ids=["zero", "negative", "above-ceiling"],
    )
    def test_raises_for_out_of_range_max_batch_bytes(self, max_batch_bytes):
        with pytest.raises(ConfigurationError, match="max_batch_bytes"):
            ArchieClient(
                base_url="https://example.com/arcgis/rest/services",
                auth=StaticTokenAuth("token"),
                max_batch_bytes=max_batch_bytes,
            )

    def test_auth_defaults_to_no_auth_when_omitted(self):
        client = ArchieClient(base_url=REST_SERVICES_URL)

        assert isinstance(client.auth, NoAuth)

    def test_auth_is_the_given_instance_when_passed(self, static_auth):
        client = ArchieClient(static_auth)

        assert client.auth is static_auth

    def test_auth_raises_when_assigned(self, client, static_auth):
        with pytest.raises(AttributeError, match="auth"):
            client.auth = static_auth  # type: ignore

    def test_base_url_is_none_when_omitted(self, static_auth):
        client = ArchieClient(static_auth)

        assert client._base_url is None

    def test_job_limiter_is_separate_from_request_limiter(self, client):
        assert client._job_limiter is not client._request_limiter


class TestRequestConcurrencyLimit:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "max_concurrent_requests,num_requests",
        [(1, 5), (3, 8)],
        ids=["cap-of-1", "cap-of-3"],
    )
    async def test_concurrent_requests_never_exceed_cap(
        self, mocker, max_concurrent_requests, num_requests
    ):
        client = ArchieClient(
            base_url="https://example.com/arcgis/rest/services",
            auth=StaticTokenAuth("token"),
            max_concurrent_requests=max_concurrent_requests,
        )
        in_flight = 0
        max_observed = 0

        async def tracking_request(*args, **kwargs):
            nonlocal in_flight, max_observed
            in_flight += 1
            max_observed = max(max_observed, in_flight)
            await anyio.sleep(0.01)
            in_flight -= 1
            return make_response({})

        mock_client = mocker.AsyncMock(spec=httpx.AsyncClient)
        mock_client.request.side_effect = tracking_request
        client._client = mock_client

        async with anyio.create_task_group() as tg:
            for _ in range(num_requests):
                tg.start_soon(client._request, "GET", "https://example.com")

        assert max_observed == max_concurrent_requests
