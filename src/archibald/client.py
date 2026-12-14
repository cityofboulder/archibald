from __future__ import annotations

import anyio
import httpx

from archibald._deprecations import deprecate_legacy_client_args
from archibald.auth import ArcGISAuth, NoAuth
from archibald.errors import handle_esri_errors
from archibald.exceptions import (
    ConfigurationError,
    InvalidServiceURL,
    TokenExpiredError,
    TokenMissingError,
)
from archibald.models.server_info import ServerInfo
from archibald.serializers._features import DEFAULT_MAX_BATCH_BYTES, MAX_BATCH_BYTES


class ArchieClient:
    """Async HTTP client for ESRI REST APIs.

    Manages an internal httpx.AsyncClient with lazy initialization. Enforces
    f=json on all requests (preserving f=geojson when explicitly set), handles
    token refresh on 498/499 responses, and raises for HTTP-level errors before
    ESRI envelope errors are inspected. Bounds the number of concurrent
    in-flight requests so fan-out callers (batched applyEdits, paged query,
    bulk attachment operations) can't overrun the connection pool, and
    separately bounds concurrent server-side async jobs so a large applyEdits
    can't queue every batch on the server at once.

    Can be used as an async context manager or instantiated directly; in the
    latter case call aclose() manually when done.
    """

    @deprecate_legacy_client_args
    def __init__(
        self,
        auth: ArcGISAuth | None = None,
        *,
        base_url: str | None = None,
        timeout: float | httpx.Timeout | None = 60.0,
        max_concurrent_requests: int = 20,
        max_concurrent_jobs: int = 4,
        job_timeout: float = 300.0,
        use_server_async: bool | None = None,
        max_batch_bytes: int = DEFAULT_MAX_BATCH_BYTES,
    ) -> None:
        """Construct an ArchieClient.

        Args:
            auth: Authentication handler for token injection. None (the
                default) uses NoAuth, for public services.
            base_url: Base URL ending in 'rest/services', which relative
                endpoints are joined to. Optional when every request names an
                absolute URL.
            timeout: Default request timeout in seconds, an explicit
                httpx.Timeout for fine-grained control, or None for no timeout.
                Applied to all requests unless overridden per-request via kwargs.
            max_concurrent_requests: Maximum number of requests in flight at
                once, shared across all callers (query paging, attachment
                fan-out, applyEdits batching, ...). Defaults to 20, matching
                httpx's own max_keepalive_connections default — comfortably
                under its max_connections=100 pool ceiling, so this cannot
                reproduce a PoolTimeout regardless of how many batches/pages/
                attachments a caller fans out. Raise or lower it based on what
                the target ArcGIS Server instance's own service concurrency
                is known to tolerate.
            max_concurrent_jobs: Maximum number of async server-side jobs
                (e.g. async applyEdits batches) alive at once, shared across
                all callers and layers using this client. A job permit is held
                from the POST until the result is fetched, so this bounds the
                server's job queue rather than HTTP requests. Set it slightly
                above the number of jobs the target service runs in parallel;
                too high reintroduces queueing (and job_timeout expirations),
                too low leaves the server idle between jobs. Has no effect on
                batches sent synchronously (see use_server_async).
            job_timeout: Default maximum seconds to wait for one async job to
                complete once it holds a job permit. Queue time behind other
                jobs from this client is not counted. Individual operations
                may override it per call. Has no effect on batches sent
                synchronously.
            use_server_async: Default for whether applyEdits batches use
                server-side async processing. None (the default) auto-detects:
                async only when an edit spans more than one batch and the layer
                advertises supportsAsyncApplyEdits. True sends every batch
                async; False always sends synchronously, which trades async's
                resilience on slow commits for definite per-batch outcomes.
                Individual calls may override it.
            max_batch_bytes: Default soft upper bound, in bytes, for each
                applyEdits POST body. Smaller batches commit faster and put
                fewer edits at stake when one fails. Individual calls may
                override it.

        Raises:
            ConfigurationError: If max_batch_bytes is not positive or exceeds
                MAX_BATCH_BYTES.
            InvalidServiceURL: If base_url is given and doesn't end in
                'rest/services'.
        """
        if not 0 < max_batch_bytes <= MAX_BATCH_BYTES:
            raise ConfigurationError(
                f"max_batch_bytes must be between 1 and {MAX_BATCH_BYTES}; "
                f"got {max_batch_bytes}."
            )
        self._base_url = (
            None if base_url is None else self._validate_base_url(base_url.rstrip("/"))
        )
        self._auth = auth if auth is not None else NoAuth()
        self._request_timeout = timeout
        self._request_limiter = anyio.CapacityLimiter(max_concurrent_requests)
        self._job_timeout = job_timeout
        self._job_limiter = anyio.CapacityLimiter(max_concurrent_jobs)
        self._use_server_async = use_server_async
        self._max_batch_bytes = max_batch_bytes
        self._client: httpx.AsyncClient | None = None

        self._trusted_origins = self._resolve_trusted_origins()

    @property
    def auth(self) -> ArcGISAuth:
        """The authentication handler: the one passed in, or the default NoAuth."""
        return self._auth

    def _validate_base_url(self, url: str) -> str:
        """Validate that url ends with 'rest/services' and return it.

        Raises:
            InvalidServiceURL: If the url does not end with 'rest/services'.
        """
        if not url.endswith("rest/services"):
            raise InvalidServiceURL(
                f"Expected base_url ending in 'rest/services', got: {url}"
            )
        return url

    def _resolve_trusted_origins(self) -> frozenset[tuple[str, str]]:
        """Return the (scheme, hostname) pairs that receive the auth token.

        These come from the base_url and the auth's portal_url and server_url,
        whichever are set. Each host is trusted over https, and over http only if its
        configured URL uses http. Ports are ignored.
        """
        urls = (self._base_url, self._auth.portal_url, self._auth.server_url)
        parsed = [httpx.URL(url) for url in urls if url]
        return frozenset(
            (scheme, url.host) for url in parsed for scheme in (url.scheme, "https")
        )

    def _is_trusted_url(self, url: str) -> bool:
        """Return True if a request to *url* may carry the auth token.

        The URL's scheme and host must be in self._trusted_origins. An
        '*.arcgis.com' host is instead trusted if any ArcGIS Online host is
        (hosted services live on servicesN.arcgis.com, apart from the portal),
        and only over https.
        """
        parsed = httpx.URL(url)
        if parsed.host.endswith(".arcgis.com"):
            return parsed.scheme == "https" and any(
                host == "arcgis.com" or host.endswith(".arcgis.com")
                for _, host in self._trusted_origins
            )
        return (parsed.scheme, parsed.host) in self._trusted_origins

    def _explain_missing_token(self, url: str) -> str:
        """Return why a request to *url* carried no token.

        States the reason only. The server chose to answer with a token error,
        so the text must not advise trusting it.
        """
        if isinstance(self._auth, NoAuth):
            return "no token was sent, because the client has no credentials"
        parsed = httpx.URL(url)
        if self._is_trusted_url(str(parsed.copy_with(scheme="https"))):
            return f"no token was sent to {parsed.host!r}, because the URL isn't https"
        return (
            f"no token was sent to {parsed.host!r}, because it isn't the "
            "base_url or sign-in host"
        )

    def _resolve_server_info_url(self, url: str | None) -> str:
        """Return the ``rest/info`` URL of the server behind *url* or base_url.

        Raises:
            ConfigurationError: If neither *url* nor base_url is set.
            InvalidServiceURL: If *url* isn't an absolute URL with a 'rest'
                path segment.
        """
        target = url or self._base_url
        if target is None:
            raise ConfigurationError(
                "server_info() needs a server: pass a URL on it, or pass "
                "base_url to ArchieClient()."
            )
        parsed = httpx.URL(target)
        root, rest, _ = f"{parsed.path}/".partition("/rest/")
        if not (parsed.is_absolute_url and rest):
            raise InvalidServiceURL(
                f"Expected a full URL containing '/rest/', got: {target}"
            )
        return str(
            parsed.copy_with(path=f"{root}/rest/info", query=None, fragment=None)
        )

    async def _get_client(self) -> httpx.AsyncClient:
        """Return the shared httpx.AsyncClient, creating it lazily on first call."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                auth=self._auth, timeout=self._request_timeout
            )
        return self._client

    def _build_url(self, url: str | None, endpoint: str | None) -> str:
        """Construct the full request URL.

        An absolute *endpoint* (one with a URL scheme) is returned as-is, minus
        any trailing slash. Otherwise, if *url* is provided it is used as the
        base instead of self._base_url, and *endpoint* is appended to whichever
        base wins.

        Raises:
            ConfigurationError: If *endpoint* is relative and neither *url* nor
                base_url is set.
        """
        if endpoint and httpx.URL(endpoint).is_absolute_url:
            return endpoint.rstrip("/")
        base = url or self._base_url
        if base is None:
            raise ConfigurationError(
                f"ArchieClient has no base_url, so the relative path "
                f"{endpoint or ''!r} can't be resolved; pass base_url to "
                "ArchieClient() or use full service URLs."
            )
        base = base.rstrip("/")
        suffix = (endpoint or "").lstrip("/")
        return f"{base}/{suffix}" if suffix else base

    def _enforce_format(self, params: dict) -> dict:
        """Return a copy of *params* with f=json enforced.

        Preserves f=geojson if the caller explicitly set it; overwrites any
        other value.
        """
        result = dict(params)
        if result.get("f") != "geojson":
            result["f"] = "json"
        return result

    @handle_esri_errors
    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Execute an HTTP request and return the response.

        URL construction and format enforcement are the caller's responsibility.
        The network call is gated by self._request_limiter so no more than
        max_concurrent_requests are in flight at once, regardless of how many
        callers fan out concurrently. Raises for HTTP-level errors before
        returning; @handle_esri_errors then inspects the body for ESRI
        envelope errors.
        """
        client = await self._get_client()
        async with self._request_limiter:
            response = await client.request(method, url, **kwargs)
        response.raise_for_status()
        return response

    async def _request_with_refresh(
        self, method: str, url: str, **kwargs
    ) -> httpx.Response:
        """Delegate to _request, retrying once after a token refresh on 498/499.

        A request to a host other than the base_url or sign-in host (or,
        for ArcGIS Online, another '*.arcgis.com' host), or over http to a host
        configured as https, is sent without the auth token. A 498/499 from it
        is raised without a refresh, since a new token wouldn't be sent either.
        The same goes for any 498/499 under NoAuth, which has no token.
        """
        trusted = self._is_trusted_url(url)
        if not trusted:
            kwargs["auth"] = None
        try:
            return await self._request(method, url, **kwargs)
        except (TokenExpiredError, TokenMissingError) as exc:
            if not trusted or isinstance(self._auth, NoAuth):
                raise type(exc)(
                    exc.code,
                    f"{exc.message} ({self._explain_missing_token(url)})",
                    exc.details,
                    exc.raw_response,
                ) from exc
            await self._auth.force_refresh()
            return await self._request(method, url, **kwargs)

    async def get(
        self,
        endpoint: str | None = None,
        *,
        url: str | None = None,
        params: dict | None = None,
        **kwargs,
    ) -> httpx.Response:
        """Send a GET request.

        Args:
            endpoint: Path appended to the client's base_url (or *url*).
            url: Override base URL for this request only.
            params: Query parameters. f=json is enforced (f=geojson is preserved).
            **kwargs: Forwarded to httpx.AsyncClient.request().
        """
        full_url = self._build_url(url, endpoint)
        effective_params = self._enforce_format(params or {})
        return await self._request_with_refresh(
            "GET", full_url, params=effective_params, **kwargs
        )

    async def post(
        self,
        endpoint: str | None = None,
        *,
        url: str | None = None,
        params: dict | None = None,
        data: dict | None = None,
        **kwargs,
    ) -> httpx.Response:
        """Send a POST request with a form-encoded body.

        Args:
            endpoint: Path appended to the client's base_url (or *url*).
            url: Override base URL for this request only.
            params: Query parameters (not form data).
            data: Form body. f=json is enforced here (f=geojson is preserved).
            **kwargs: Forwarded to httpx.AsyncClient.request() (e.g. files=).
        """
        full_url = self._build_url(url, endpoint)
        effective_data = self._enforce_format(data or {})
        return await self._request_with_refresh(
            "POST", full_url, params=params or {}, data=effective_data, **kwargs
        )

    async def server_info(self, url: str | None = None) -> ServerInfo:
        """Fetch what an ArcGIS server reports about itself.

        Says which portal a server belongs to and where its tokens come from,
        for working out a 498/499. The values are the server's own unverified
        claims. Sent without the auth token, which the endpoint doesn't need,
        so it works before credentials do.

        Args:
            url: Any URL on the server, such as a service or layer URL.
                Defaults to the client's base_url.

        Returns:
            The server's description of itself.

        Raises:
            ConfigurationError: If neither *url* nor base_url is set.
            InvalidServiceURL: If *url* isn't a full URL containing '/rest/'.
        """
        response = await self._request(
            "GET",
            self._resolve_server_info_url(url),
            params=self._enforce_format({}),
            auth=None,
        )
        return ServerInfo._from_esri(response.json())

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if it was created."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> ArchieClient:
        """Enter the async context manager."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Exit the async context manager, closing the internal client."""
        await self.aclose()
