from __future__ import annotations

import warnings
from typing import Any, Self

import anyio
import httpx

from archibald.auth import ArcGISAuth, NoAuth
from archibald.errors import handle_esri_errors
from archibald.exceptions import (
    ConfigurationError,
    InvalidServiceURL,
    TokenExpiredError,
    TokenMissingError,
)
from archibald.serializers._features import DEFAULT_MAX_BATCH_BYTES, MAX_BATCH_BYTES


class Client:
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

    def __init__(
        self,
        auth: ArcGISAuth | None = None,
        *,
        timeout: float | httpx.Timeout | None = 60.0,
        max_concurrent_requests: int = 20,
        max_concurrent_jobs: int = 4,
        job_timeout: float = 300.0,
        use_server_async: bool | None = None,
        max_batch_bytes: int = DEFAULT_MAX_BATCH_BYTES,
    ) -> None:
        """Construct a Client.

        Args:
            auth: Authentication handler for token injection. None (the
                default) uses NoAuth, for public services.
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
        """
        if not 0 < max_batch_bytes <= MAX_BATCH_BYTES:
            raise ConfigurationError(
                f"max_batch_bytes must be between 1 and {MAX_BATCH_BYTES}; "
                f"got {max_batch_bytes}."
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

    def _resolve_trusted_origins(self) -> frozenset[tuple[str, str]]:
        """Return the (scheme, hostname) pairs that receive the auth token.

        These come from the auth's portal_url and server_url, whichever are
        set. Each host is trusted over https, and over http only if its
        configured URL uses http. Ports are ignored.
        """
        urls = (self._auth.portal_url, self._auth.server_url)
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
            f"no token was sent to {parsed.host!r}, because it isn't a host "
            "the client sends the token to"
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
        any trailing slash. Otherwise *endpoint* is appended to *url*.

        Raises:
            ConfigurationError: If *endpoint* is relative and *url* isn't set.
        """
        if endpoint and httpx.URL(endpoint).is_absolute_url:
            return endpoint.rstrip("/")
        if url is None:
            raise ConfigurationError(
                f"The relative path {endpoint or ''!r} can't be resolved; "
                "use full service URLs, such as Service.from_url()."
            )
        base = url.rstrip("/")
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

        A request to a host other than the sign-in host (or,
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
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a GET request.

        Args:
            endpoint: Absolute URL, or a path appended to *url*.
            url: Base URL that a relative *endpoint* is appended to.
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
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a POST request with a form-encoded body.

        Args:
            endpoint: Absolute URL, or a path appended to *url*.
            url: Base URL that a relative *endpoint* is appended to.
            params: Query parameters (not form data).
            data: Form body. f=json is enforced here (f=geojson is preserved).
            **kwargs: Forwarded to httpx.AsyncClient.request() (e.g. files=).
        """
        full_url = self._build_url(url, endpoint)
        effective_data = self._enforce_format(data or {})
        return await self._request_with_refresh(
            "POST", full_url, params=params or {}, data=effective_data, **kwargs
        )

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if it was created."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> Self:
        """Enter the async context manager."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Exit the async context manager, closing the internal client."""
        await self.aclose()


class ArchieClient(Client):
    """The 1.x client, which joins relative service paths to a base_url.

    Deprecated: use Client, with full service URLs. 2.0 removes it.
    """

    def __init__(
        self,
        base_url: str,
        auth: ArcGISAuth,
        timeout: float | httpx.Timeout | None = 60.0,
        max_concurrent_requests: int = 20,
        max_concurrent_jobs: int = 4,
        job_timeout: float = 300.0,
        use_server_async: bool | None = None,
        max_batch_bytes: int = DEFAULT_MAX_BATCH_BYTES,
    ) -> None:
        """Construct an ArchieClient, with a DeprecationWarning.

        Args:
            base_url: Base URL ending in 'rest/services', which relative
                service paths are joined to. Its host also gets the token.
            auth: Authentication handler for token injection.
            timeout: See Client.
            max_concurrent_requests: See Client.
            max_concurrent_jobs: See Client.
            job_timeout: See Client.
            use_server_async: See Client.
            max_batch_bytes: See Client.

        Raises:
            InvalidServiceURL: If base_url doesn't end in 'rest/services'.
            ConfigurationError: If max_batch_bytes is not positive or exceeds
                MAX_BATCH_BYTES.
        """
        warnings.warn(
            "ArchieClient is deprecated and will be removed in 2.0; use "
            "Client(auth) with full service URLs, such as Service.from_url().",
            DeprecationWarning,
            stacklevel=2,
        )
        self._base_url = self._validate_base_url(base_url.rstrip("/"))
        super().__init__(
            auth,
            timeout=timeout,
            max_concurrent_requests=max_concurrent_requests,
            max_concurrent_jobs=max_concurrent_jobs,
            job_timeout=job_timeout,
            use_server_async=use_server_async,
            max_batch_bytes=max_batch_bytes,
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _build_url(self, url: str | None, endpoint: str | None) -> str:
        """Construct the full request URL, joining a relative *endpoint* to base_url.

        *url*, when given, replaces base_url as the base.
        """
        return super()._build_url(url or self._base_url, endpoint)

    def _resolve_trusted_origins(self) -> frozenset[tuple[str, str]]:
        """Return the trusted (scheme, hostname) pairs, base_url's host included."""
        base = httpx.URL(self._base_url)
        return super()._resolve_trusted_origins() | {
            (base.scheme, base.host),
            ("https", base.host),
        }

    @staticmethod
    def _validate_base_url(url: str) -> str:
        """Validate that url ends with 'rest/services' and return it.

        Raises:
            InvalidServiceURL: If the url does not end with 'rest/services'.
        """
        if not url.endswith("rest/services"):
            raise InvalidServiceURL(
                f"Expected base_url ending in 'rest/services', got: {url}"
            )
        return url
