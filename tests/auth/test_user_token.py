"""Tests for UserTokenAuth, the deprecated 1.x form of PortalTokenAuth."""

import pytest

from archibald.auth import PortalTokenAuth, UserTokenAuth
from tests.helpers import ARCGIS_ONLINE_URL


class TestUserTokenAuth:
    @pytest.mark.parametrize(
        "args,kwargs,portal_url,expiration",
        [
            ((), {}, ARCGIS_ONLINE_URL, 60),
            (
                ("https://myportal.example.com/", 30),
                {},
                "https://myportal.example.com",
                30,
            ),
            (
                (),
                {"base_url": "https://myportal.example.com", "expiration": 30},
                "https://myportal.example.com",
                30,
            ),
        ],
        ids=["defaults", "positional", "keywords"],
    )
    def test_builds_portal_auth_and_warns_once_when_called_as_in_1x(
        self, args, kwargs, portal_url, expiration
    ):
        with pytest.warns(DeprecationWarning, match="use PortalTokenAuth") as record:
            auth = UserTokenAuth("user", "pass", *args, **kwargs)

        assert isinstance(auth, PortalTokenAuth)
        assert auth.portal_url == portal_url
        assert auth._expiration == expiration
        assert [warning.filename for warning in record] == [__file__]
