import time
import traceback
from unittest.mock import AsyncMock

import anyio
import httpx
import pytest
from pydantic import SecretStr

from archibald.auth import ArcGISAuth, PortalTokenAuth
from archibald.auth.base import GenerateTokenAuth
from archibald.exceptions import ConfigurationError, TokenRefreshError
from tests.helpers import (
    ARCGIS_ONLINE_URL,
    StaticTokenAuth,
    inject_mock_client,
    make_response,
    make_token_response,
)

EXPIRY_BUFFER_SECONDS = GenerateTokenAuth._EXPIRY_BUFFER_SECONDS


class TestArcGISAuthContract:
    def test_cannot_instantiate_without_get_token(self):
        class IncompleteAuth(ArcGISAuth):
            async def force_refresh(self) -> None:
                pass

        with pytest.raises(TypeError):
            IncompleteAuth()  # type: ignore

    def test_cannot_instantiate_without_force_refresh(self):
        class IncompleteAuth(ArcGISAuth):
            async def get_token(self) -> str:
                return "token"

        with pytest.raises(TypeError):
            IncompleteAuth()  # type: ignore


@pytest.mark.parametrize("name", ["portal_url", "server_url"], ids=["portal", "server"])
class TestSignInUrls:
    def test_returns_none_when_subclass_does_not_override(self, static_auth, name):
        assert getattr(static_auth, name) is None

    def test_raises_when_assigned(self, static_auth, name):
        with pytest.raises(AttributeError, match=name):
            setattr(static_auth, name, "https://example.com")


class TestAsyncAuthFlow:
    @pytest.mark.anyio
    async def test_injects_bearer_token_header(self):
        auth = StaticTokenAuth(token="test-token")
        request = httpx.Request("GET", "https://example.com")

        flow = auth.async_auth_flow(request)
        await flow.asend(None)  # type: ignore

        assert request.headers["Authorization"] == "Bearer test-token"

    @pytest.mark.anyio
    async def test_yields_the_request(self):
        auth = StaticTokenAuth(token="test-token")
        request = httpx.Request("GET", "https://example.com")

        flow = auth.async_auth_flow(request)
        yielded = await flow.asend(None)  # type: ignore

        assert yielded is request


class TestContextManager:
    @pytest.mark.anyio
    async def test_aenter_returns_self(self):
        auth = StaticTokenAuth(token="test-token")

        result = await auth.__aenter__()

        assert result is auth

    @pytest.mark.anyio
    async def test_aexit_calls_aclose(self, mocker):
        auth = StaticTokenAuth(token="test-token")
        mock_aclose = mocker.patch.object(auth, "aclose")

        await auth.__aexit__(None, None, None)

        mock_aclose.assert_awaited_once()

    @pytest.mark.anyio
    async def test_aclose_is_noop(self):
        auth = StaticTokenAuth(token="test-token")

        await auth.aclose()

    @pytest.mark.anyio
    async def test_context_manager_yields_self(self):
        async with StaticTokenAuth(token="test-token") as auth:
            assert isinstance(auth, StaticTokenAuth)


class TestGenerateTokenAuthInit:
    @pytest.mark.parametrize(
        "kwargs,match",
        [
            ({"username": "", "password": "pass"}, "username"),
            ({"username": "user", "password": ""}, "password"),
            ({"username": "user", "password": "pass", "expiration": 0}, "expiration"),
        ],
        ids=["empty_username", "empty_password", "invalid_expiration"],
    )
    def test_raises_on_invalid_init(self, kwargs, match):
        with pytest.raises(ConfigurationError, match=match):
            PortalTokenAuth(**kwargs)

    def test_password_stored_as_secret(self):
        auth = PortalTokenAuth("user", "supersecret")

        assert "supersecret" not in repr(auth._password)
        assert auth._password.get_secret_value() == "supersecret"

    def test_initial_token_is_none(self, auth):
        assert auth._token is None

    def test_initial_client_is_none(self, auth):
        assert auth._client is None

    def test_initial_lock_is_none(self, auth):
        assert auth._lock is None


class TestIsValid:
    def test_returns_false_when_token_is_none(self, auth):
        assert auth._is_valid() is False

    @pytest.mark.parametrize(
        "offset,expected",
        [
            (-1, False),
            (EXPIRY_BUFFER_SECONDS - 1, False),
            (EXPIRY_BUFFER_SECONDS + 60, True),
        ],
        ids=["expired", "within_buffer", "valid"],
    )
    def test_validity_based_on_expiry(self, auth, offset, expected):
        auth._token = SecretStr("test-token")
        auth._expires_at = time.time() + offset

        assert auth._is_valid() is expected


class TestGetClient:
    @pytest.mark.anyio
    async def test_creates_client_on_first_call(self, auth):
        client = await auth._get_client()

        assert isinstance(client, httpx.AsyncClient)

    @pytest.mark.anyio
    async def test_returns_same_client_on_subsequent_calls(self, auth):
        first = await auth._get_client()
        second = await auth._get_client()

        assert first is second


class TestGetLock:
    @pytest.mark.anyio
    async def test_creates_lock_on_first_call(self, auth):
        lock = await auth._get_lock()

        assert lock is not None

    @pytest.mark.anyio
    async def test_returns_same_lock_on_subsequent_calls(self, auth):
        first = await auth._get_lock()
        second = await auth._get_lock()

        assert first is second


class TestFetchToken:
    @pytest.mark.anyio
    async def test_stores_token_as_secret(self, auth, mocker):
        inject_mock_client(auth, make_token_response(token="fresh-token"), mocker)

        await auth._fetch_token()

        assert auth._token == SecretStr("fresh-token")
        assert "fresh-token" not in str(vars(auth))

    @pytest.mark.anyio
    async def test_stores_expiry_from_response(self, auth, mocker):
        expires_ms = int((time.time() + 3600) * 1000)
        inject_mock_client(auth, make_token_response(expires=expires_ms), mocker)

        await auth._fetch_token()

        assert auth._expires_at == pytest.approx(expires_ms / 1000.0)

    @pytest.mark.anyio
    async def test_raises_when_token_missing_from_response(self, auth, mocker):
        inject_mock_client(auth, make_response({"expires": 9999999999000}), mocker)

        with pytest.raises(TokenRefreshError, match="token"):
            await auth._fetch_token()

    @pytest.mark.anyio
    async def test_raises_when_expiry_missing_from_response(self, auth, mocker):
        inject_mock_client(auth, make_response({"token": "test-token"}), mocker)

        with pytest.raises(TokenRefreshError, match="expiry"):
            await auth._fetch_token()

    @pytest.mark.anyio
    async def test_raises_on_esri_error_envelope(self, auth, mocker):
        inject_mock_client(
            auth,
            make_response(
                {
                    "error": {
                        "code": 400,
                        "message": "Invalid credentials.",
                        "details": [],
                    }
                }
            ),
            mocker,
        )

        with pytest.raises(Exception):
            await auth._fetch_token()

    @pytest.mark.anyio
    async def test_raises_on_http_error(self, auth, mocker):
        mock_client: AsyncMock = mocker.AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.side_effect = httpx.ConnectTimeout("")
        auth._client = mock_client

        with pytest.raises(
            TokenRefreshError, match=r"Token request failed \(ConnectTimeout\)"
        ):
            await auth._fetch_token()

    @pytest.mark.anyio
    async def test_traceback_with_locals_hides_password_when_request_fails(
        self, unreachable_auth
    ):
        with pytest.raises(TokenRefreshError) as excinfo:
            await unreachable_auth._fetch_token()

        report = traceback.TracebackException.from_exception(
            excinfo.value, capture_locals=True
        )
        assert "hunter2" not in "".join(report.format())

    @pytest.mark.anyio
    async def test_posts_correct_parameters(self, mocker):
        auth = PortalTokenAuth("testuser", "pass", expiration=120)
        mock_client = inject_mock_client(auth, make_token_response(), mocker)

        await auth._fetch_token()

        mock_client.post.assert_awaited_once_with(
            auth._token_url,
            data={
                "username": "testuser",
                "password": "pass",
                "client": "referer",
                "referer": ARCGIS_ONLINE_URL,
                "expiration": 120,
                "f": "json",
            },
        )


class TestGetToken:
    @pytest.mark.anyio
    async def test_fetches_token_when_none_cached(self, auth, mocker):
        inject_mock_client(auth, make_token_response(token="new-token"), mocker)

        token = await auth.get_token()

        assert token == "new-token"

    @pytest.mark.anyio
    async def test_returns_cached_token_when_valid(self, auth, mocker):
        auth._token = SecretStr("cached-token")
        auth._expires_at = time.time() + EXPIRY_BUFFER_SECONDS + 60
        mock_client = inject_mock_client(auth, make_token_response(), mocker)

        token = await auth.get_token()

        assert token == "cached-token"
        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_refreshes_token_when_expired(self, auth, mocker):
        auth._token = SecretStr("old-token")
        auth._expires_at = time.time() - 1
        inject_mock_client(auth, make_token_response(token="refreshed-token"), mocker)

        token = await auth.get_token()

        assert token == "refreshed-token"

    @pytest.mark.anyio
    async def test_fetch_called_once_under_concurrent_requests(self, auth, mocker):
        inject_mock_client(auth, make_token_response(token="concurrent-token"), mocker)

        tokens = []

        async def call_get_token():
            token = await auth.get_token()
            tokens.append(token)

        async with anyio.create_task_group() as tg:
            for _ in range(10):
                tg.start_soon(call_get_token)

        assert all(t == "concurrent-token" for t in tokens)
        assert auth._client.post.await_count == 1


class TestForceRefresh:
    @pytest.mark.anyio
    async def test_fetches_new_token_even_when_valid(self, auth, mocker):
        auth._token = SecretStr("old-token")
        auth._expires_at = time.time() + EXPIRY_BUFFER_SECONDS + 60
        mock_client = inject_mock_client(
            auth, make_token_response(token="forced-token"), mocker
        )

        await auth.force_refresh()

        assert auth._token == SecretStr("forced-token")
        mock_client.post.assert_awaited_once()

    @pytest.mark.anyio
    async def test_resets_token_before_refresh(self, auth, mocker):
        auth._token = SecretStr("old-token")
        auth._expires_at = time.time() + EXPIRY_BUFFER_SECONDS + 60
        inject_mock_client(auth, make_token_response(), mocker)

        await auth.force_refresh()

        assert auth._token != SecretStr("old-token")


class TestAclose:
    @pytest.mark.anyio
    async def test_closes_and_nullifies_client(self, auth, mocker):
        mock_client = inject_mock_client(auth, make_token_response(), mocker)

        await auth.aclose()

        mock_client.aclose.assert_awaited_once()
        assert auth._client is None

    @pytest.mark.anyio
    async def test_context_manager_closes_client(self, auth, mocker):
        async with auth:
            mock_client = inject_mock_client(auth, make_token_response(), mocker)

        mock_client.aclose.assert_awaited_once()
