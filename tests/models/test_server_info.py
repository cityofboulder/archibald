"""Tests for ServerInfo."""

import pytest

from archibald.models import ServerInfo


class TestFromEsri:
    @pytest.mark.parametrize(
        "body,expected",
        [
            (
                {
                    "currentVersion": 12,
                    "fullVersion": "12.0.0",
                    "owningSystemUrl": "https://www.arcgis.com",
                    "owningTenant": "abc123",
                    "authInfo": {
                        "isTokenBasedSecurity": True,
                        "tokenServicesUrl": "https://www.arcgis.com/sharing/generateToken",
                    },
                },
                ServerInfo(
                    version="12.0.0",
                    owning_portal_url="https://www.arcgis.com",
                    owning_org_id="abc123",
                    token_service_url="https://www.arcgis.com/sharing/generateToken",
                    uses_tokens=True,
                ),
            ),
            (
                {
                    "fullVersion": "10.9.1",
                    "authInfo": {
                        "isTokenBasedSecurity": True,
                        "tokenServicesUrl": "https://example.com/arcgis/tokens/",
                    },
                },
                ServerInfo(
                    version="10.9.1",
                    owning_portal_url=None,
                    owning_org_id=None,
                    token_service_url="https://example.com/arcgis/tokens/",
                    uses_tokens=True,
                ),
            ),
            (
                {"fullVersion": "11.5.0", "authInfo": {"isTokenBasedSecurity": False}},
                ServerInfo(
                    version="11.5.0",
                    owning_portal_url=None,
                    owning_org_id=None,
                    token_service_url=None,
                    uses_tokens=False,
                ),
            ),
            (
                {},
                ServerInfo(
                    version=None,
                    owning_portal_url=None,
                    owning_org_id=None,
                    token_service_url=None,
                    uses_tokens=None,
                ),
            ),
        ],
        ids=["arcgis_online", "standalone", "unsecured", "empty"],
    )
    def test_returns_reported_values_when_others_are_missing(self, body, expected):
        result = ServerInfo._from_esri(body)

        assert result == expected
