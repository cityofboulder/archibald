# tests/auth/test_user_token.py
from __future__ import annotations

import re

import pytest

from archibald.auth import UserTokenAuth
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
        auth = UserTokenAuth("user", "pass", **kwargs)

        assert auth.portal_url == expected
        assert auth._token_url == f"{expected}/sharing/rest/generateToken"

    def test_uses_base_url_as_portal_url_and_warns_when_base_url_given(self):
        match = re.escape(
            "UserTokenAuth() kwargs are deprecated and will be removed in 2.0: base_url (use portal_url)."
        )

        with pytest.warns(DeprecationWarning, match=match) as record:
            auth = UserTokenAuth(
                "user",
                "pass",
                base_url="https://myportal.example.com/",  # type: ignore
            )

        assert auth.portal_url == "https://myportal.example.com"
        assert record[0].filename == __file__
