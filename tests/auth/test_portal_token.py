# tests/auth/test_portal_token.py
from __future__ import annotations

import pytest

from archibald.auth import PortalTokenAuth
from tests.helpers import ARCGIS_ONLINE_URL


class TestPortalUrl:
    @pytest.mark.parametrize(
        "kwargs,expected",
        [
            ({}, ARCGIS_ONLINE_URL),
            (
                {"portal_url": "https://myportal.example.com"},
                "https://myportal.example.com",
            ),
            (
                {"portal_url": "https://myportal.example.com/"},
                "https://myportal.example.com",
            ),
        ],
        ids=["arcgis_online_default", "no_trailing_slash", "trailing_slash"],
    )
    def test_sets_portal_and_token_urls(self, kwargs, expected):
        auth = PortalTokenAuth("user", "pass", **kwargs)

        assert auth.portal_url == expected
        assert auth._token_url == f"{expected}/sharing/rest/generateToken"
