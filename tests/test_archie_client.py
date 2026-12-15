from __future__ import annotations

import pytest

from archibald.client import ArchieClient, Client
from archibald.exceptions import InvalidServiceURL
from tests.helpers import REST_SERVICES_URL, StaticTokenAuth

pytestmark = pytest.mark.filterwarnings("ignore:ArchieClient is deprecated")


class TestInit:
    def test_warns_at_callers_line_when_constructed(self, static_auth):
        with pytest.warns(
            DeprecationWarning, match="ArchieClient is deprecated"
        ) as record:
            ArchieClient(REST_SERVICES_URL, static_auth)

        assert record[0].filename == __file__

    def test_accepts_1x_arguments_when_given_positionally(self, static_auth):
        client = ArchieClient(
            REST_SERVICES_URL, static_auth, 30.0, 5, 2, 120.0, False, 1000
        )

        assert (
            client._base_url,
            client.auth,
            client._request_timeout,
            client._request_limiter.total_tokens,
            client._job_limiter.total_tokens,
            client._job_timeout,
            client._use_server_async,
            client._max_batch_bytes,
        ) == (REST_SERVICES_URL, static_auth, 30.0, 5, 2, 120.0, False, 1000)

    def test_is_a_client_when_constructed(self, archie_client):
        assert isinstance(archie_client, Client)

    @pytest.mark.parametrize(
        "base_url",
        [REST_SERVICES_URL, f"{REST_SERVICES_URL}/"],
        ids=["exact-match", "trailing-slash-stripped"],
    )
    def test_keeps_base_url_without_trailing_slash_when_valid(
        self, static_auth, base_url
    ):
        client = ArchieClient(base_url, static_auth)

        assert client._base_url == REST_SERVICES_URL

    @pytest.mark.parametrize(
        "base_url",
        [
            "https://example.com/arcgis",
            "https://example.com/arcgis/rest",
            "https://example.com/arcgis/rest/services/MyService/FeatureServer",
        ],
        ids=["missing-rest-services", "missing-services-segment", "too-specific"],
    )
    def test_raises_when_base_url_does_not_end_in_rest_services(
        self, static_auth, base_url
    ):
        with pytest.raises(InvalidServiceURL, match="rest/services"):
            ArchieClient(base_url, static_auth)


class TestBuildUrl:
    @pytest.mark.parametrize(
        "url, endpoint, expected",
        [
            (
                None,
                "FeatureServer/0/query",
                f"{REST_SERVICES_URL}/FeatureServer/0/query",
            ),
            (None, "/FeatureServer/0", f"{REST_SERVICES_URL}/FeatureServer/0"),
            (None, None, REST_SERVICES_URL),
            ("https://other.com/service", "query", "https://other.com/service/query"),
            (
                None,
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
                "https://other.com/arcgis/rest/services/X/FeatureServer/0",
            ),
        ],
        ids=[
            "endpoint-appended-to-base",
            "slashes-normalised",
            "no-endpoint-returns-base",
            "url-overrides-base",
            "absolute-endpoint-ignores-base",
        ],
    )
    def test_joins_relative_endpoint_to_base_url_when_url_is_unset(
        self, archie_client, url, endpoint, expected
    ):
        result = archie_client._build_url(url, endpoint)

        assert result == expected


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
        ids=["base_and_portal", "base_only", "case_and_port", "configured_as_http"],
    )
    def test_trusts_base_url_host_when_constructed(
        self, portal_url, base_url, expected
    ):
        client = ArchieClient(base_url, StaticTokenAuth("t", portal_url))

        assert client._trusted_origins == expected
