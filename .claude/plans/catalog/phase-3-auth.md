# Catalog Phase 3 (portal root on auth, token host scoping): detailed plan

> **For future chats:** this is the detailed plan for Phase 3 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

Phase 2 is merged into `feat/catalog` (`b6cbb45`). `feat/catalog-auth` is branched off it.
After Phase 2, `from_url` puts an absolute URL in `_service_path`, and `ArcGISAuth.async_auth_flow`
adds `Authorization: Bearer <token>` to every request the client sends, whatever its host. Phase 3
gives auth a portal root (C5), exposes the client's auth, and stops the token leaving trusted
hosts (C4). After 3.3, `feat/catalog` may merge into `next-minor`.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(auth): ...`, `feat(client): ...`, `test(...): ...`, `docs(plans): ...`). Docs and
CHANGELOG land in Phase 7.

### What exists

| Class | Portal knowledge today |
|---|---|
| `ArcGISAuth` (ABC, public; `docs/usage.md:47` shows a user subclass) | none; no `__init__` |
| `UserTokenAuth(username, password, base_url=ARCGIS_ONLINE_BASE_URL, expiration=60)` | `_base_url` is the portal root (rstripped); token URL is `_base_url + /sharing/rest/generateToken` |
| `NoAuth()` | none |
| `StaticTokenAuth` (tests/helpers.py) | none |

The client stores the auth as `self._auth` and hands it to `httpx.AsyncClient(auth=...)`, so httpx
runs the auth flow on every request.

## 3.0 Rename `UserTokenAuth(base_url=)` to `portal_url=` (C7)

Two commits: `refactor(deprecations)` then `refactor(auth)`.

- `_deprecations.warn_replaced_kwargs(name, kwargs, replacements, *, stacklevel)`: the query
  replacements dict moves out of the function into module constant `QUERY_KWARG_REPLACEMENTS`
  (stays in `_deprecations.py` so 2.0 deletes it with the rest); `BaseLayer.query` passes it.
- New sync `deprecate_renamed_kwargs(name, **renames)` decorator: maps each old kwarg to its new
  name, warns once through `warn_replaced_kwargs` (`stacklevel` lands on the caller), raises
  `TypeError` when both the old and new name are given. Positional + old kwarg falls through to
  Python's own "got multiple values" `TypeError`. `functools.wraps` keeps the 2.0 signature.
- `UserTokenAuth.__init__(username, password, portal_url=ARCGIS_ONLINE_PORTAL_URL, expiration=60)`
  under `@deprecate_renamed_kwargs("UserTokenAuth", base_url="portal_url")`; `_base_url` →
  `_portal_url`.
- `ARCGIS_ONLINE_PORTAL_URL` added; `ARCGIS_ONLINE_BASE_URL` kept as an alias (no warning: a
  module constant can't warn without a module `__getattr__`), both exported from `archibald.auth`.
- `README.md`, `docs/`, `scripts/` (which already pass `base_url=args.portal_url`) update in Phase 7.

## 3.1 `ArcGISAuth.portal_url`

- `ArcGISAuth.portal_url` property, **concrete**, returning `None`. Not abstract: `ArcGISAuth` is
  public and user subclasses (as in `docs/usage.md`) must keep working.
- `UserTokenAuth.portal_url` returns `self._portal_url` (already rstripped).
- `NoAuth(portal_url: str | None = None)`: stores `portal_url.rstrip("/")` when given, so an
  anonymous client can still reach a portal's public items/search in Phases 4 and 6.
- No validation of the value (no `/sharing/rest` check): `UserTokenAuth.base_url` isn't validated
  today either, and the portal module (Phase 4) is the first reader.

## 3.2 `ArchieClient.auth`

Read-only property returning `self._auth`, so the portal module can read
`client.auth.portal_url` without reaching into a private attribute. Docstring notes that it is
the instance passed in, or the default `NoAuth()`.

## 3.3 Token host scoping (C4)

Decisions H1–H4 settled 2026-12-07 as proposed.

| ID | Question | Decision |
|----|----------|----------|
| H1 | Where does scoping live? | **In the client.** `_request` passes `auth=None` to `httpx.AsyncClient.request` for an untrusted host, which disables the client-level auth for that one request (httpx builds a no-op `Auth()`). The auth stays a pure token source, custom `ArcGISAuth` subclasses (including ones that override `async_auth_flow`) are scoped for free, and the client already knows `base_url`. Rejected: checking inside `ArcGISAuth.async_auth_flow` (doesn't know `base_url`; an override bypasses it). |
| H2 | Which hosts are trusted? | **Stands again 2026-12-14 (C16):** C10, which superseded this, was dropped; only the "ignoring scheme" part changes (7.2). **Revised 2026-12-07:** the host of `base_url` and the host of `auth.portal_url`, built once by `_resolve_trusted_hosts()` in `__init__`. **ArcGIS Online rule:** an `*.arcgis.com` host is trusted when any trusted host is `arcgis.com` or ends in `.arcgis.com` (hosted services live on `servicesN.arcgis.com`, tiles on `tiles.arcgis.com`; all Esri-run), worked out locally in `_is_trusted_host`, so it also covers a custom auth with no `portal_url` and an AGOL `base_url`. Matching is on hostname (httpx lowercases it), ignoring scheme and port. **No `trusted_hosts` keyword:** no concrete case needs it (another server can get its own client), and adding a keyword later is non-breaking while removing one costs a deprecation. Phase 6 may trust the portal's federated servers from `portals/self`; never hosts from item `url` fields (publisher-controlled data). |
| H3 | A request to an untrusted host? | **Sent without the header**, so public services on other hosts keep working. If it comes back 498/499, `_request_with_refresh` **doesn't** call `force_refresh` (a new token wouldn't be sent either) and re-raises the error, with the message extended to name the host and suggest a client whose `base_url` is on it. Rejected: raising before sending (breaks public services). |
| H5 | When are trusted hosts computed? | **Once, in `__init__`**, as a `frozenset` of hostnames, never re-read from `self._auth` per request. Keeps the set fixed to what was configured, makes each check a set lookup, and matches `_get_client`, which also binds the auth on first use (swapping `_auth` afterwards isn't supported). Underscore attributes aren't a security boundary: code in-process can already call `get_token()`. C4 guards against untrusted **data** (pasted URLs, item `url` fields, MCP tool arguments) steering the token, which only reaches the request URL. |
| H4 | `NoAuth`? | No special case: with `auth=None` or not, it sends no header. The trust check runs anyway; it costs one URL parse. |

**Compatibility risk:** a released 1.x caller using a relative endpoint always hits the `base_url`
host, so nothing changes for it. The one absolute-URL path today is the applyEdits async status
poll (`url=statusUrl`); a server that returns a `statusUrl` on a different host than `base_url`
(e.g. an internal machine name behind a web adaptor) would lose the header and fail with 499.
No in-library workaround (H2 dropped `trusted_hosts`); if it shows up in practice, adding
`trusted_hosts` then is non-breaking. The CHANGELOG entry in Phase 7 calls it out.

## Tests (written after each bullet's code is confirmed)

- **3.0** (`tests/test_deprecations.py`, `tests/auth/test_user_token.py`):
  - existing `TestWarnReplacedKwargs` passes `QUERY_KWARG_REPLACEMENTS` (assertions unchanged);
  - `TestDeprecateRenamedKwargs` on a small helper target in `tests/helpers.py`: old name mapped
    and warned once naming each old name; new name doesn't warn; both raises `TypeError`
    (`match=`); warning `filename` is the caller; `inspect.signature` is the new one;
  - `UserTokenAuth(base_url=...)` warns and sets the token URL from it; existing tests and
    `conftest.auth` move to `portal_url=` / `ARCGIS_ONLINE_PORTAL_URL`;
  - `ARCGIS_ONLINE_BASE_URL == ARCGIS_ONLINE_PORTAL_URL`.

- **3.1** (`tests/auth/test_base.py`, `test_user_token.py`, `test_no_auth.py`):
  - a minimal subclass (`StaticTokenAuth`) has `portal_url is None`;
  - `UserTokenAuth.portal_url` equals the given `base_url` with a trailing `/` stripped, and
    defaults to `ARCGIS_ONLINE_BASE_URL`;
  - `NoAuth().portal_url is None`; `NoAuth(portal_url=...)` returns it, trailing `/` stripped
    (parametrized, `ids=`).
- **3.2** (`tests/test_client.py`): `client.auth` is the auth passed in; `ArchieClient().auth` is a
  `NoAuth`.
- **3.3** (`tests/test_client.py`, `TestTokenScoping`), using `httpx.MockTransport` or the existing
  respx/mocker pattern in that file to inspect the sent `Authorization` header, parametrized:
  - `_trusted_hosts` holds the `base_url` and portal hosts, whichever are set (empty for
    `ArchieClient()`), lowercased, port dropped;
  - header sent to the `base_url` host, the portal host, and a `servicesN.arcgis.com` host when
    the portal or `base_url` is on `*.arcgis.com`; host matching is case-insensitive;
  - header not sent to another host, a look-alike (`arcgis.com.evil.com`), or `*.arcgis.com`
    when neither trusted host is ArcGIS Online;
  - a 498/499 from an untrusted host raises without calling `force_refresh`, message names the
    host; from a trusted host the existing refresh-and-retry still happens.
