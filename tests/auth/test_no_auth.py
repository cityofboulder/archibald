import pytest
import httpx

from archibald.auth import NoAuth


@pytest.fixture
def auth():
    return NoAuth()


class TestPortalUrl:
    @pytest.mark.parametrize(
        "portal_url,expected",
        [
            (None, None),
            ("https://myportal.example.com", "https://myportal.example.com"),
            ("https://myportal.example.com/", "https://myportal.example.com"),
        ],
        ids=["none", "no_trailing_slash", "trailing_slash"],
    )
    def test_returns_given_url_without_trailing_slash(self, portal_url, expected):
        auth = NoAuth(portal_url=portal_url)

        assert auth.portal_url == expected

    def test_defaults_to_none_when_not_given(self, auth):
        assert auth.portal_url is None


class TestAsyncAuthFlow:
    @pytest.mark.anyio
    async def test_does_not_inject_authorization_header(self, auth):
        request = httpx.Request("GET", "https://example.com")

        flow = auth.async_auth_flow(request)
        await flow.asend(None)  # type: ignore

        assert "Authorization" not in request.headers

    @pytest.mark.anyio
    async def test_yields_the_request(self, auth):
        request = httpx.Request("GET", "https://example.com")

        flow = auth.async_auth_flow(request)
        yielded = await flow.asend(None)  # type: ignore

        assert yielded is request


class TestGetToken:
    @pytest.mark.anyio
    async def test_returns_empty_string(self, auth):
        result = await auth.get_token()

        assert result == ""


class TestForceRefresh:
    @pytest.mark.anyio
    async def test_is_noop(self, auth):
        await auth.force_refresh()


class TestContextManager:
    @pytest.mark.anyio
    async def test_yields_self(self):
        async with NoAuth() as auth:
            assert isinstance(auth, NoAuth)
