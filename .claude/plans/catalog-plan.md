# Plan: Resource constructors and catalog (`from_url`, `from_item`, directories)

> **For future chats:** this is the source of truth for the catalog feature. Read §1 (workflow),
> find the first unchecked bullet in §6, and follow the decision log (§5), which is all DECIDED. Each phase's detailed plan
> lives in `.claude/plans/catalog/phase-N-<slug>.md` (written when the phase starts); this file
> holds only the overview, decisions, one line per bullet, and the progress log.

## 1. Workflow and conventions

- **Bullet lifecycle:** code → user review → tests → user review → commit only when told. One
  bullet at a time.
- **Commits:** atomic (`feat(...)`, `refactor(...)`, `test(...)`, `docs(changelog)`), never combined.
- **Branching:** `feat/catalog` trunk; one `feat/catalog-<phase>` branch per phase, merged into
  the trunk; the trunk merges into `next-minor` when the feature is complete.
- **Tests:** `uv run pytest`, mirror files during review, full suite once before commit.
  Fixtures in `tests/conftest.py`, builders in `tests/helpers.py`, parametrized with `ids=`.
- **Models:** stdlib `@dataclass` with a `_from_esri` classmethod, like the existing models (not
  pydantic).
- **Deprecations:** 1.x keeps the released call styles working, with a `DeprecationWarning`;
  2.0 deletes the shim.

## 2. Goal

```python
client = ArchieClient(auth)                                    # no base_url needed
layer = Layer.from_url(client, "https://host/.../FeatureServer/3")
layer = await Layer.from_item(client, item_id, layer_name="Parcels")
layer = Service.from_url(client, "https://host/.../MapServer").layer(3)   # C15
```

Plus server-directory and portal listings (services, layers, items) for use by MCP tools
(`list_layers`, `describe_layers`).

## 3. Current state (`next-minor` @ `f54730e`)

- `ArchieClient(base_url, auth, timeout=60.0, max_concurrent_requests=20, max_concurrent_jobs=4,
  job_timeout=300.0, use_server_async=None, max_batch_bytes=...)`; `base_url` is required and
  must end in `rest/services`.
- `_build_url(url, endpoint)` always joins `url or base_url` with `endpoint`. Services and
  operations pass only `endpoint=` paths built from `_service_path` / `_layer_path`; only the
  applyEdits status poll uses `url=`.
- `UserTokenAuth._base_url` is a portal root (`TOKEN_PATH = /sharing/rest/generateToken`);
  `NoAuth` has none.
- Callers of `ArchieClient(...)`: all of `src/`, `tests/`, `scripts/`, `README.md`, `docs/index.md`
  and most of `docs/usage.md` pass `base_url=` / `auth=` by keyword. The only positional call is
  `docs/usage.md:558` (`ArchieClient(base_url, auth, use_server_async=False, ...)`).
- `services/layers/_deprecations.py` holds `deprecate_positional` (async; keeps the first arg),
  `resolve_legacy_units`, `warn_replaced_kwargs`.

## 4. Target architecture

```
src/archibald/
  _deprecations.py            moved from services/layers/ (the client can't import from services)
                              + deprecate_legacy_client_args (sync, reorders)
  client.py                   auth-first signature; base_url optional, keyword-only;
                              absolute endpoints pass through _build_url; public `auth` property
  auth/base.py                + portal_url -> str | None
  auth/user_token.py          UserTokenAuth(username, password, portal_url=..., expiration=60)
                              (token_url and keyword-only deferred, C16)
  auth/no_auth.py             NoAuth() (portal_url dropped before release, C9, C16)
  client.py                   trust = base_url and portal hosts, no keyword (C16); no token over
                              http to a host configured as https (C16)
  services/base.py            BaseService (shared by Service, GeocodeService): + from_url,
                              + from_item, accepted service types (C15)
  services/service.py         Service: FeatureServer or MapServer; kind, layer(n), layers() (C15)
  services/layer.py           Layer(service, layer_id): query + edits, from_url, from_item (C15)
  services/feature_service.py, map_service.py, layers/  1.x compat subclasses only (C15)
  portal/                     Portal: item(), org_id(), search(), item_groups(); builds
                              /sharing/rest/... from auth.portal_url (phase-4 I16)
  directory.py (or catalog/)  folders, services, {service}/layers
  models/                     ItemInfo, SearchResult, GroupInfo, ServiceEntry, ... (no LayerInfo, D17)
```

## 5. Decision log

| ID | Status | Decision |
|----|--------|----------|
| C1 | DECIDED 2026-12-07 | **Client signature is auth-first, everything else keyword-only.** 2.0 shape: `ArchieClient(auth, *, base_url=None, timeout=..., max_concurrent_requests=..., max_concurrent_jobs=..., job_timeout=..., use_server_async=..., max_batch_bytes=...)`. It ships in the next 1.x minor with a decorator shim (as with `query()`, query-plan F5): the real signature is the 2.0 shape, `functools.wraps` keeps `inspect.signature`/IDEs/autospec on it, and 2.0 deletes the decorator line. See **C1 detail**. |
| C2 | DECIDED 2026-12-07 | **Absolute endpoints pass through `_build_url`.** An `endpoint` with a URL scheme is returned as-is (trailing `/` stripped), so `_service_path` may hold a full URL and every `_layer_path`/operation endpoint keeps working unchanged. A relative endpoint with no `url` and no `base_url` raises `ConfigurationError`. Rejected: switching services to `url=` (touches every operation). |
| C3 | DECIDED 2026-12-07 | **`auth` defaults to no auth.** `auth: ArcGISAuth \| None = None`; None becomes `NoAuth()`, so `ArchieClient()` works for public services. Existing callers always pass `auth`, so nothing changes for them. |
| C4 | DECIDED 2026-12-07 | **Host scoping for the token lands in Phase 3**, with `portal_url`. Once absolute URLs are first-class, the Bearer header goes to any host. Shape (H1–H5 in the Phase 3 detail plan): trust the `base_url` and portal hosts (plus `*.arcgis.com` for ArcGIS Online); other hosts get no header. Phase 6 may add federated servers from `portals/self`; hosts from item `url` fields are **never** trusted (publisher-controlled data). **Revised 2026-12-09 (C10):** federated servers from `portals/self` are dropped; extra hosts come from an explicit `trusted_hosts=` keyword. Required before any MCP use. Until it lands, absolute URLs (Phase 1–2) carry the token to whatever host they name, so Phase 1–2 must not reach `next-minor` without Phase 3. |
| C5 | DECIDED 2026-12-07 | **Revised 2026-12-09 (C9):** `portal_url` on auth is a convenience (it builds the default token URL) and the default root for `Portal`; `Portal(client, portal_url=)` takes an explicit root, which is the only way for anonymous use once `NoAuth(portal_url=)` is dropped. Original: **Auth owns only the portal root** (`portal_url`); building endpoints lives in a portal/catalog module that calls `client.get(url=...)`, so the portal calls get token refresh, `f=json` and `handle_esri_errors` without extra code. |
| C7 | DECIDED 2026-12-07 | **`UserTokenAuth(base_url=)` becomes `portal_url=`**, and `ARCGIS_ONLINE_BASE_URL` becomes `ARCGIS_ONLINE_PORTAL_URL` (old name kept as a silent alias until 2.0). `base_url` meant a `rest/services` root on the client and a portal root on auth; with `NoAuth(portal_url=)` and `ArcGISAuth.portal_url`, the auth side is named for what it is. 1.x shim: a generic sync `deprecate_renamed_kwargs` decorator; `warn_replaced_kwargs` takes its replacements as an argument (the query dict becomes `QUERY_KWARG_REPLACEMENTS`). |
| C6 | DECIDED 2026-12-07 | **`from_url` is sync** (parsing only); **`from_item` is async** (an item lookup, plus a `{service}/layers` fetch for `layer_name`). `from_item` raises on: a type mismatch, an item URL ending in `/N` that conflicts with `layer_id`, an unknown or duplicate `layer_name`, and several layers with no `layer_id`/`layer_name` given. **Revised 2026-12-07 (Phase 4, I1/I4):** the type check uses only the URL's `...Server` segment, never the item `type`; a layer number is never assumed, so no layer given raises even for a single-layer service. |
| C9 | DECIDED 2026-12-09 | **Revised 2026-12-14 (C16): only dropping `NoAuth(portal_url=)` stands; `token_url` and the keyword-only change are deferred.** Original: **`UserTokenAuth(username, password, *, portal_url=ARCGIS_ONLINE_PORTAL_URL, expiration=60, token_url=None)`** (option A, compared against a `token_url`-only auth in user-facing code). `token_url` overrides `portal_url + /sharing/rest/generateToken`, for standalone servers with their own token service (e.g. `maps.bouldercounty.org/arcgis/tokens/generateToken`). Given `token_url` and no `portal_url`, `portal_url` is `None` (not ArcGIS Online), so nothing trusts or defaults to AGOL by accident. `ArcGISAuth.token_url` (concrete, `None`) is exposed for trust. `referer` is `portal_url`, else the token URL's origin (the client sends no `Referer` header). `portal_url`, `expiration` and `token_url` are keyword-only; 1.x positional `base_url`/`expiration` keep working through a sync positional shim that warns (2.0 removes it). `NoAuth(portal_url=)` (unreleased, 3.1) is dropped: anonymous callers pass the root to `Portal`. Rejected: deriving the token URL from a server's `rest/info` automatically (the server would choose where the password goes); `token_url` only (every portal user types the fixed path, a signed-in `Portal` names the portal twice, and released positional `base_url` would send the password to the portal root). |
| C10 | DECIDED 2026-12-09 | **Dropped 2026-12-14 (C16).** Original: **`ArchieClient(..., trusted_hosts=())`**: extra hostnames that get the token, added to the set built at construction (H5 unchanged: fixed for the client's life). Trusted = `base_url` host, `auth.portal_url` host, `auth.token_url` host, and `trusted_hosts`, plus the `*.arcgis.com` rule. Trust is per host, not per path. Replaces Phase 3 H2's "no keyword" and C4's federated-servers idea: `portals/self/servers` is 403 without admin rights, Boulder's federated servers share the portal host, and fetching it at construction conflicts with H5. |
| C11 | DECIDED 2026-12-09 | **Revised 2026-12-14 (C16): no message may advise trusting a host or using an advertised token URL; the `rest/info` fetch is an explicit `client.server_info()`, not part of error handling (7.4, T2, user).** Original: **`rest/info` for diagnostics only.** `{server root}/rest/info` (root = path before `/rest/`) answers anonymously with `owningSystemUrl`, `owningTenant` (AGOL), `authInfo.tokenServicesUrl` and version. A `ServerInfo` model is fetched by the client on the failure path of an untrusted-host 498/499 to say which case it is: (1) reports your portal as owner → add the host to `trusted_hosts` if you trust it, worded "reports (unverified)"; (2) reports another portal → use a client signed in there; (3) standalone with its own token service → pass `token_url=` if you trust it. A failed `rest/info` falls back to today's message. **Never** used to decide trust or where the password goes: it is the server's own claim. Users can fetch it too, to find a `token_url`. Later candidates: a 498 from a trusted host whose `tokenServicesUrl` isn't the auth's (token from the wrong portal); a 403 on AGOL with an `owningTenant` that isn't the caller's org (needs `self()`). |
| C8 | DECIDED 2026-12-07 | **Revised 2026-12-10 (phase-4 I21): dispatch dropped; base classes are never called.** Original: **Base classes dispatch in `from_item`; service type is case-insensitive.** `BaseLayer`/`BaseService.from_item` pick the concrete class from the URL's `...Server` segment, since an item id or item page URL doesn't tell the caller which class it is. `from_item` also accepts an item page URL (`.../home/item.html?id=...&sublayer=N`). Phase 2 U5 is reversed: `expected_type` matches case-insensitively. Detail: `catalog/phase-4-items.md` I1–I11. |
| C12 | DECIDED 2026-12-10 | **Revised 2026-12-11 (C15): services now build layers (`service.layer(n)`); `layers()` and `ItemReference` stand.** Original: **Services list layers; they don't build them.** Layers are built directly (constructor, `from_url`, `from_item` on the layer class); there's no `service.layer()` factory (a second construction path, a circular import, and it would appear on layers because `FeatureLayer` is a `FeatureService`). Public `await service.layers()` (Phase 5.2) returns layers and tables for MCP `list_layers`/`describe_layers`, and `from_item(layer_name=)` moves to Phase 5.3 on top of it, so `{service}/layers` has one parser. Item references are a frozen `ItemReference` value object (like `QueryFilter`); dispatch is an `_item_classes()` hook per base class. Detail: phase-4 I17–I20. |
| C13 | DECIDED 2026-12-10 | **MVP for MCP first; the directory is post-MVP.** An MCP agent finds a service by portal search (ranked, paged, permission-aware, and its `ItemInfo` opens with `from_item` without a second lookup), lists its layers with `service.layers()`, and opens one by `layer_name`. A directory walk adds only servers with no portal and services with no item, and returns unranked bare names (506 on the city's AGOL root). New order: 5 layer listings (old 5.2/5.3), 6 portal search (old 7), 7 auth and trust (old 6), 8 services directory (old 5.1 + `Portal.hosted_directory()`), 9 release polish. Directories are their own object built from a `rest/services` root, not methods on `Portal`: the portal is a different API, often on a different host, has several servers under it on Enterprise, can't list them without admin, and some servers have no portal. Phase numbers in C9–C12 and older log rows are the pre-C13 numbers. |
| C14 | DECIDED 2026-12-10 | **Revised 2026-12-11 (C15): the mixin and the two layer classes are superseded; "a layer is not a service" stands.** Original: **Layers are no longer services.** `FeatureLayer(BaseLayer)` / `MapLayer(BaseLayer)` set `expected_type` themselves instead of subclassing `FeatureService` / `MapService` (which gave them only that line). Service-level features, starting with `layers()`, stay off layers. `layers()` lives once in a private `_LayersMixin` (`services/_layers_mixin.py`) mixed into `FeatureService` / `MapService`, not on `BaseService`, because `GeocodeServer/layers` returns the service JSON and would list `()`. Cost: `isinstance(layer, FeatureService)` becomes False, with no shim possible; CHANGELOG `Changed` in Phase 9. Revises C12's premise that a factory would appear on layers (no-factory still stands). |
| C15 | DECIDED 2026-12-11 | **A layer has a service; one `Service` and one `Layer` replace the four typed classes.** `Service(BaseService)` covers FeatureServer and MapServer (`service.kind` says which) and gets `layers()` directly (no mixin). `Layer(service, layer_id)` inherits nothing; `service.layer(n)` builds one with no I/O, and layers from one service share its metadata cache. Editing moves onto `Layer`, gated by the capability checks it already has (`EditCapabilities.apply_edits` reads `Editing`, which MapServer layers never list), so the kind of server no longer decides which methods exist. `GeocodeService(BaseService)` stays a separate class: sharing a base is fine between things that are services. `Layer.from_url`/`from_item` stay as thin classmethods that build the service and call `.layer(n)`, since an item that names a layer would otherwise make `Service.from_item` return `Service \| Layer`. Why: inheriting `BaseService` gave layers service answers (`layer.description()` is `serviceDescription`), needed C14's mixin to keep `layers()` off them, and the FeatureLayer/MapLayer split never promised editing (query-only FeatureServer layers already raise at runtime); `from_item` no longer has to pick a class before it sees the URL (C8, I1). Cost: weaker static typing (`apply_edits` autocompletes on MapServer layers); new public signatures. 1.x keeps `FeatureService`/`MapService`/`FeatureLayer`/`MapLayer`/`BaseLayer` as narrowing compat subclasses with the legacy `(client, service_path, layer_id)` constructor; 2.0 deletes them. `service.layers()` returns `Layer`s with their metadata filled from the listing, not a `LayerInfo` model. Detail: `catalog/phase-5-layers.md` D9–D18. |
| C16 | DECIDED 2026-12-14 | **Phase 7 cut down.** (1) **No `trusted_hosts=`** (back to H2): no concrete case needs it, another host can be the `base_url` of its own client, and adding it later is non-breaking. The keyword alone gives no new access (whoever constructs the client can already set `base_url` or call `get_token()`), but with C11's message it made a leak path: a hostile server answers 499, its `rest/info` claims your portal, and the error tells an agent to trust it. (2) **`token_url=` deferred** (user): no use case, and no login to a standalone token service to test with. (3) **Keyword-only `portal_url`/`expiration` deferred** with it (user): the ambiguity `token_url` would add was its main reason. If 2.0 is to make them keyword-only, a 1.x minor must warn first. (4) **`NoAuth(portal_url=)` dropped** (user): `Portal(client, portal_url=)` covers anonymous access, and it is unreleased, so removing it now needs no shim. (5) **Trust must not downgrade the scheme:** it ignores scheme and port today, so an item URL of `http://<trusted host>/...` gets the token in cleartext. MCP tools must not take `base_url` or `portal_url` as arguments: they decide where credentials go. |
| C17 | DECIDED 2026-12-14 (user) | **One auth class per kind of sign-in, each with one URL.** `UserTokenAuth(portal_url=)` is for portal accounts, `ServerTokenAuth(server_url)` for accounts on a standalone ArcGIS Server (`{server_url}/tokens/generateToken`). Replaces C9's `token_url=` and, with no second URL on `UserTokenAuth`, its keyword-only change. The password goes only to the host the user typed; `rest/info` never picks it. The C7 rename to `portal_url` stands: the 1.x `base_url` only ever worked with portals. |
| C18 | DECIDED 2026-12-14 (user) | **`UserTokenAuth` becomes `PortalTokenAuth`.** Both auths take a username and password, so "User" no longer tells them apart. Only the username and password are positional, in both classes: the URL is always named, as on `ArchieClient` and `Portal`. `UserTokenAuth` is a deprecated subclass with the exact 1.4.0 signature (`base_url`, positional `expiration`) and one warning, which undoes C7's rename shim: the unreleased `deprecate_renamed_kwargs` is deleted. For the 2.0 checklist: remove `UserTokenAuth`. |

### C1 detail: client signature shim

- **Detection:** the old first positional is `base_url: str`; the new one is `auth: ArcGISAuth`,
  so `isinstance(args[0], str)` decides which form a call uses.
- **Legacy positional order**, mapped by name: `("base_url", "auth", "timeout",
  "max_concurrent_requests", "max_concurrent_jobs", "job_timeout", "use_server_async",
  "max_batch_bytes")`.
- **Behavior:**

  | Call | Result |
  |---|---|
  | `ArchieClient(BASE_URL, auth)`, `ArchieClient(BASE_URL, auth, 30.0, ...)` | mapped by name; one `DeprecationWarning` naming the positional args |
  | `ArchieClient("url", auth=auth)` | mapped (`base_url` only); warns |
  | `ArchieClient(base_url=..., auth=...)` | no warning (both are still keywords) |
  | `ArchieClient(auth, base_url=...)` | the new form |
  | more legacy positionals than names | `TypeError` worded like Python's |
  | a name given both positionally and by keyword | `TypeError` (`got multiple values for argument 'auth'`) |
  | `ArchieClient(auth, "url")` | `TypeError` (never valid) |
- **Warning:** `DeprecationWarning`, `stacklevel=2` (the wrapper is called from `type.__call__`,
  so 2 lands on the caller; pinned by a `filename` assertion). Message: `"Passing base_url, auth
  to ArchieClient() positionally is deprecated and will be removed in 2.0; pass auth first and
  base_url by keyword."`
- **Module:** `services/layers/_deprecations.py` moves to `archibald/_deprecations.py` first, as a
  behavior-preserving `refactor` commit (imports updated; the test file moves to
  `tests/test_deprecations.py`, assertions unchanged). The shim is a new sync decorator beside
  `deprecate_positional`; it reorders arguments rather than mapping only the extra ones, so it
  isn't a generalization of that one.
- **Typing:** typed with `ParamSpec`, so type checkers flag legacy positional calls before 2.0,
  as with `query()`.
- **Docs:** `docs/usage.md:558` becomes `ArchieClient(auth, base_url=base_url, ...)`; the other
  examples become auth-first. CHANGELOG `Deprecated`: positional `base_url` / `auth`.
- **Risk:** `create_autospec(ArchieClient)` follows `__wrapped__`, so mocks take the 2.0
  signature; check that no test builds a mocked client positionally.

## 6. Phases

### Phase 1: Client (`feat/catalog-client`): detail in `catalog/phase-1-client.md`
- [x] 1.1 Refactor: move `_deprecations.py` to `archibald/_deprecations.py` (C1 detail).
- [x] 1.2 Auth-first signature, keyword-only rest, legacy positional shim (C1); `base_url`
      optional (`_validate_base_url` only when given); `auth=None` → `NoAuth()` (C3); no `url` and
      no `base_url` raises `ConfigurationError` in `_build_url` (moved from 1.3 so no commit
      ships an `AttributeError`).
- [x] 1.3 Absolute endpoints pass through `_build_url` (C2).

### Phase 2: `from_url` (`feat/catalog-from-url`): detail in `catalog/phase-2-from-url.md`
- [x] 2.1 `BaseService.from_url` (strip query/fragment, then the constructor's `expected_type`
      check).
- [x] 2.2 `BaseLayer.from_url` (split the trailing `/<int>`; `InvalidServiceURL` otherwise).
- [x] 2.3 Refactor: lay out `BaseService` in Properties / Public / Private sections (own commit).

### Phase 3: Portal root on auth (`feat/catalog-auth`): detail in `catalog/phase-3-auth.md`
- [x] 3.0 Rename `UserTokenAuth(base_url=)` → `portal_url=` with a generic rename shim (C7).
- [x] 3.1 `ArcGISAuth.portal_url`, `UserTokenAuth`, `NoAuth(portal_url=None)` (C5).
- [x] 3.2 Public `ArchieClient.auth` property.
- [x] 3.3 Token host scoping (C4).

### Phase 4: Items and `from_item` (`feat/catalog-items`): detail in `catalog/phase-4-items.md`
- [x] 4.0 Discovery: `discovery/catalog/discover_items.py`; items captured on AGOL and Enterprise.
- [x] 4.1 Case-insensitive service type in `_validate_path` (C8, reverses U5).
- [x] 4.2 `ItemInfo` model + `Portal.item()`.
- [x] 4.3 Refactor: hoist the `/<int>` split into `BaseService._split_layer_id`.
- [x] 4.4 `ItemReference` value object in `portal/_item_reference.py`: parse with no I/O, `resolve()` (I18).
- [x] 4.5 `BaseService.from_item` on concrete classes; a layer-naming item raises (C6, I8).
- [x] 4.6 `BaseLayer.from_item` on concrete classes: `layer_id` / `sublayer` / URL `/N` (I4, I19).
- [-] 4.7 ~~Base-class dispatch~~: dropped, base classes are never called (phase-4 I21).
- [x] 4.8 `from_url` rejects item page URLs (I7).
- [x] 4.9 `scripts/smoke_test_from_item.py` (anonymous, 4.0 items).
      Throughout: an item's `url` host is not added to the trusted hosts (C4).
      `layer_name` moved to 5.3 (C12).

### Phase 5: Composition and layer listings (`feat/catalog-layers`): detail in `catalog/phase-5-layers.md`
- [x] 5.0 Discovery: `rest/services`, a folder, `{service}/layers` on Enterprise and AGOL.
- [x] 5.1 Refactor: `BaseService` accepts a tuple of service types; `Service` (FeatureServer or
      MapServer, `kind`); `FeatureService`/`MapService` become narrowing subclasses (C15, D11, D14).
- [x] 5.2 Refactor: `Layer(service, layer_id)` holds `BaseLayer` + `FeatureLayer` methods;
      `FeatureLayer`/`MapLayer`/`BaseLayer` become compat with the legacy constructor; operations
      typed against `Layer` (C15, D10, D12–D16). The existing suite passes unchanged.
- [x] 5.3 `service.layer(n)` (D10); `Layer.from_url`/`from_item` keep `cls(service, n)`; `Service`/`Layer` exported.
- [x] 5.4 `await service.layers() -> tuple[Layer, ...]` on `Service` (no mixin, no model):
      `{service}/layers` entries fill each layer's metadata; `Layer.name()`/`layer_type()`
      (C12, C15, phase-5 D5, D17).
- [x] 5.5 `Layer.from_item(layer_name=)` searches `service.layers()` (phase-4 I6, I19);
      at most one of `layer_id` / `layer_name` / `sublayer`, checked before any request, and none
      on a `/N` item (I19); the item's title also works on a one-layer service (phase-5 D19);
      smoke script gains `layer_name` cases.

### Phase 6: Portal search (`feat/catalog-portal`): detail in `catalog/phase-6-portal-search.md`
- [x] 6.0 Discovery: search, `portals/self`, groups and locators on ArcGIS Online and Enterprise
      (anonymous).
- [x] 6.1 `Portal.org_id()` over a cached `portals/self` (S8, replaces `self()`).
- [x] 6.2 `operations/search/_filter.py`: build the search string from keywords (text, title, tags,
      owner, types, exclusions, date ranges); callers never write Esri syntax (S4–S6, S14).
- [x] 6.3 `await Portal.search(...) -> SearchResult` (`items`, `total`), the portal's own org by
      default, paged up to `limit` (S1–S3, S7, S15); `SearchResult.to_frame()`,
      `ItemInfo.is_layer` (S11).
- [x] 6.4 Fix: `Service.from_item`'s layer-item error names `Layer.from_item()` (S11).
- [x] 6.5 `scripts/smoke_test_portal_search.py`; one signed-in run by the user. **MVP ends here** (C13).
- [x] 6.6 `Portal.item_groups(item_id) -> tuple[GroupInfo, ...]`: `admin`/`member`/`other` merged
      (S10), after a refactor that moves `item()` into `operations/items.py` (S16).
- ~~6.7 `BaseService.name`; `Portal.geocoders()`~~ moved to the geocode plan (its Phase 6b, D26).
- [x] 6.8 `fetch_groups=` on `Portal.item()` and `Portal.search()`; `ItemInfo.groups` (S17).
- [x] 6.9 `group_ids=` on `Portal.search()` (S18).

### Phase 7: Auth and trust (`feat/catalog-trust`)
Scope cut 2026-12-14 (C16); bullets renumbered, none had been started.
- [x] 7.1 Drop `NoAuth(portal_url=)`; anonymous callers pass `portal_url=` to `Portal`.
- [x] 7.2 Don't send the token over `http` to a host whose configured URL is `https`.
      Decided 2026-12-14 (user): `http` gets the token only on a host configured as `http`;
      `*.arcgis.com` always needs `https`; ports stay ignored (Enterprise uses 443 and 6443).
- [x] 7.3 Untrusted-host 498/499 wording: say no token was sent and why, without advising the
      caller to trust the host (today's text suggests a client whose `base_url` is on it), and
      fix the misleading text under `NoAuth` (phase-5 finding 5, D4).
- [x] 7.4 `ServerInfo` + `client.server_info(url=None)`, fetched only when asked (revises C11).
      Findings and decisions T1-T5 in `catalog/phase-7-auth-trust.md`.

- [x] 7.5 `ServerTokenAuth(username, password, *, server_url, expiration=60)` for standalone
      servers, `ArcGISAuth.server_url`, on `feat/catalog-server-auth` (C17). Findings and
      decisions in `catalog/phase-7-auth-trust.md`.

- [x] 7.6 `UserTokenAuth` becomes `PortalTokenAuth(username, password, *, portal_url=...,
      expiration=60)`; the old name stays as a deprecated subclass with its 1.4.0 signature (C18).
- [x] 7.7 Cached token stored as a `SecretStr`; failed sign-in raised `from None` with the error type
      (user). `get_token()` returning a `SecretStr` is left for 2.0: in 1.x, f-strings would
      silently send `**********`.

### Phase 8: `Server` (`feat/catalog-server`), in this release (user, 2026-12-14)
Detail and decisions V1-V9 in `catalog/phase-8-server.md`. Replaces `ServicesDirectory` and
`Portal.hosted_directory()`.
- [x] 8.1 `Server(client, *, server_url=None)` with `from_url()` and `info()`; remove
      `client.server_info()`.
- [x] 8.2 `folders()`, `services(folder=None)` and `walk()` (task group, bounded by the client's
      limiter); `ServiceInfo`.
- [x] 8.3 `server.service(...)` and `service.server` (V7, V8).

### Phase 9: Release polish (`feat/catalog-docs`)
Detail and decisions R1-R5 in `catalog/phase-9-release.md` (bullets re-split 2026-12-14, R2).
- [x] 9.1 Exports: `Portal`, `Server` and the models their methods return (R1).
- [x] 9.2 API reference pages: auth (`PortalTokenAuth`, `ServerTokenAuth`), services (new classes
      first, old ones under "Deprecated"), new Portal and Server pages, models (R4).
- [x] 9.2b A clean `Layer`: no raw `**kwargs`, positional deprecation, ESRI units or `supports_*`;
      they move to a private `_LegacyLayer` under `FeatureLayer`/`MapLayer` (R6-R9).
- [x] 9.2c `Client` without `base_url`; `ArchieClient` a subclass with the 1.4.0 signature
      (R10-R11). Added after 9.4; done before 9.5.
- [x] 9.3 Usage guide: auth section opens with "where do I sign in" vs "where are my services";
      client signature; new "Finding services" section; services and layers on `Service`/`Layer`
      (R3). Replace `UserTokenAuth` throughout.
- [x] 9.4 README and `docs/index.md` on the new names.
- [x] 9.5 CHANGELOG (C15: `Added` `Service`/`Layer`/`service.layer()`; `Deprecated` the legacy
      constructor and the four typed classes; `Changed` `isinstance(layer, FeatureService)` is
      False), with the rest of the inventory in the phase file.
- [x] 9.6 Warn on the class names `FeatureLayer`, `MapLayer`, `FeatureService`, `MapService` and
      `BaseLayer` (D14 amended). `ARCGIS_ONLINE_BASE_URL` was removed outright in 7.5 (user).
      Cover construction, `from_url()`, `from_item()` and subclassing: one warning per call, at the
      caller's line. `typing_extensions.deprecated` on the class isn't enough: through `from_url()`
      it blames archibald's own frame, and the legacy constructor would warn twice. `BaseLayer`
      is a plain alias, so it needs a module `__getattr__`, including in the `archibald` and
      `archibald.services` re-exports.

## 7. Progress log

| Date | Bullet | Commit | Notes |
|------|--------|--------|-------|
| 2026-12-07 | — | — | Plan created; C1 decided (client signature). |
| 2026-12-07 | — | — | C2–C6 decided: absolute endpoints, `auth` defaults to `NoAuth()`, host scoping in Phase 3 (3.3), portal root on auth, `from_url`/`from_item` behavior. |
| 2026-12-07 | 1.1 | `7a72764` | `_deprecations.py` moved to `archibald/`; test moved to `tests/test_deprecations.py`. |
| 2026-12-07 | 1.2 | `8700556` | Auth-first signature + legacy shim; `auth`/`base_url` optional; no-base guard moved in from 1.3. Docs deferred to Phase 7. |
| 2026-12-07 | 1.3 | `5918ea0` | Absolute endpoints pass through `_build_url` (`httpx.URL.is_absolute_url`); an absolute endpoint also wins over `url=`. Phase 1 complete. |
| 2026-12-07 | — | — | Phase 2 plan written; U1–U5 decided (absolute URLs only, strip query/fragment silently, reject trailing operations and layerless layer URLs, case-sensitive type). 2.3 `BaseService` layout refactor added. |
| 2026-12-07 | 2.1 | `8431cea` | `BaseService.from_url` + `_clean_url`. |
| 2026-12-07 | 2.2 | `2d163bd` | `BaseLayer.from_url` in a new Construction topic section (`from_item` joins it in Phase 4). |
| 2026-12-07 | 2.3 | `47b8a2d` | `BaseService` sectioned (Properties / Public / Private); `_validate_path` docstring notes absolute paths. Phase 2 complete. |
| 2026-12-07 | — | — | Phase 3 plan written; H1–H4 (3.3 token scoping) decided as proposed. C7 decided: `UserTokenAuth` `base_url` → `portal_url`, added as 3.0; 3.1 code stashed until 3.0 commits. |
| 2026-12-07 | 3.0 | `6f77691` | `UserTokenAuth(portal_url=)` with `base_url=` shim; generic `deprecate_renamed_kwargs`; `warn_replaced_kwargs` takes replacements (`QUERY_KWARG_REPLACEMENTS`). |
| 2026-12-07 | 3.1 | `1243b72` | Concrete `ArcGISAuth.portal_url` (None); `UserTokenAuth` returns `_portal_url`; `NoAuth(portal_url=None)`. |
| 2026-12-07 | 3.2 | `0291de9` | Read-only `ArchieClient.auth`; internals keep using `self._auth`. 3.3: trusted hosts fixed at construction. |
| 2026-12-07 | 3.3 | `b1ceeb1` | Token sent only to `base_url`/portal hosts (+ `*.arcgis.com` for AGOL); `trusted_hosts` keyword dropped (H2 revised); item URL hosts never trusted (C4). Phase 3 complete. `feat/catalog` stays off `next-minor` until all phases are done. |
| 2026-12-07 | 4.0 | — | Discovery script; 21 items captured anonymously on AGOL and Enterprise (findings in phase-4 plan). C6 revised (URL decides type; never assume a layer), C8 added (base-class dispatch, item page URLs, case-insensitive type). Phase 4 re-bulleted 4.1–4.4. |
| 2026-12-08 | — | — | `from_url` dispatch dropped (URL shows its type); 4.2 removed, Phase 4 is 4.1–4.3. I8: service `from_item` on a layer item raises. |
| 2026-12-08 | 4.1 | `3585c5c` | `_validate_path` matches `expected_type` case-insensitively; path keeps the caller's casing. |
| 2026-12-08 | — | — | I12: `ItemInfo` is a portal model, not wired into services/layers; dependencies run `services` → `portal` → `client`. I13: `from_item` also accepts an `ItemInfo`; `layer_name` matches the server layer name, not the item title. |
| 2026-12-08 | — | — | Phase 4 I14 (`ItemInfo` fields), I15 (HTML stripped to text, stdlib parser), I16 (`portal/` package). `item_groups`/`GroupInfo` added as 6.2. |
| 2026-12-09 | — | — | C9 (`UserTokenAuth` keyword-only `portal_url`/`expiration`/`token_url`, option A; `NoAuth(portal_url=)` dropped; explicit `Portal` root), C10 (`trusted_hosts=`, no federated servers from `portals/self`), C11 (`rest/info` diagnostics only). New Phase 6 Auth and trust; portal search is now Phase 7 (+ 7.3 `geocoders()`), release polish Phase 8. |
| 2026-12-09 | 4.2 | `74a6ac5` | `ItemInfo` (`score_completeness` is `int \| None`; a missing required key raises `ServiceError` code -1), `strip_html` in `serializers/_html.py`, `portal/` with `Portal.item()`. |
| 2026-12-10 | — | — | 4.3 split into 4.3–4.10 (refactor, item refs, service `from_item`, layer `from_item` by id, `layer_name`, dispatch, `from_url` guard, smoke script); construction-flow diagram in the phase-4 plan. I17–I19 opened from the uncommitted one-pass WIP, which is reference code to carve up by bullet. |
| 2026-12-10 | — | — | C12 and phase-4 I17–I20 decided: `ItemReference` value object, `_item_classes()` hook, I5 kept, no `service.layer()` factory, public `service.layers()` in 5.2, `layer_name` moved to 5.3 (option B). Phase 4 is now 4.3–4.9. |
| 2026-12-10 | 4.3 | `d1b2308` | `BaseService._split_layer_id`; `BaseLayer.from_url` uses it. Parametrized test (`7e34259`) pins `re.ASCII` (a non-ASCII digit is not a layer id). |
| 2026-12-10 | 4.4 | `55d83c5` | `ItemReference` (renamed from `ItemRef`) in `portal/_item_reference.py`; id checked in `resolve()` via `Portal.item()`, not `parse`; public module-level `is_item_page_url` for 4.8. Tests `a610958`, plus an `item_info` fixture. |
| 2026-12-10 | 4.5 | `c56e6fd` | `BaseService.from_item` on concrete classes; a layer-naming item raises naming `FeatureLayer`/`MapLayer`. Until 4.6, layer classes inherit it through `FeatureService`/`MapService`. Tests `c698675`, plus a `make_item_info` helper. |
| 2026-12-10 | 4.6 | `3df6047` | `BaseLayer.from_item`; I19 revised by the user (one requested layer; a `/N` item is that layer and rejects `layer_id`/`sublayer`, pointing at `from_url`). Refactor `1022ec3` (`_resolve_item`), tests `303e37a`; `tests/helpers.py` constants moved to the top. Discovery: 4/15 items have `/N` URLs. |
| 2026-12-10 | 4.7 | — | Dropped (I21): `BaseService`/`BaseLayer` are never called; a wrong concrete class already raises via `_validate_path`. C8 dispatch, I2 and I17 void. 4.8 next. |
| 2026-12-10 | 4.8 | `7b4415d` | Check in `_clean_url` (both `from_url` paths) via `is_item_page_url`. Tests `053aa44`; page URL constants moved to `tests/helpers.py`. |
| 2026-12-10 | 4.9 | `7f7e7d7` | Smoke script; 12/12 anonymous on AGOL (OSMP Trails `MapServer/4` + Sundance `FeatureServer` layer 0) and Enterprise (CulturalResourceTourPts `MapServer/0` + SAMPSPublic `FeatureServer` table 3). Phase 4 complete; merged into `feat/catalog`. |
| 2026-12-10 | 5.0 | — | `discovery/catalog/discover_directory.py`; 6 roots captured anonymously (city Enterprise ×3, city AGOL org, county, `services.arcgisonline.com`). Phase 5 plan written. |
| 2026-12-10 | — | — | C13: MVP first. Phases reordered (5 layer listings, 6 portal search, 7 auth and trust, 8 directory, 9 release polish); branch renamed `feat/catalog-layers`; D5 option A (`{service}/layers`). |
| 2026-12-11 | — | — | C15: composition (`Layer(service, n)`, one `Service`, one `Layer`); revises C12 (factory) and C14 (mixin). Phase 5 re-bulleted 5.1–5.5; D9–D16 in the phase-5 plan. Then D13 (A) and D14 (legacy form warns) decided; D17 proposed (`layers()` returns `Layer`s, `LayerInfo` dropped); D18 fixtures consolidate on the new form; D9–D12, D15–D17 then decided as proposed. Uncommitted pre-C15 WIP (`_LayersMixin`, `LayerInfo`, C14 class edits) discarded. |
| 2026-12-11 | 5.1 | `79012e5` | `_resolve_kind` replaces `_validate_path`; `kind` property; `_describe_service_types(suffix)` keeps single-type messages word for word. `expected_type` kept on the single-type classes (incl. unreleased `GeocodeService`, read by tests). Until 5.2, `FeatureLayer`/`MapLayer` are `Service`s through their compat parents. Tests `8474fed`: service fixtures are `Service`s (D18), `MAP_LAYER_PATH` → `MAP_SERVICE_PATH`. |
| 2026-12-11 | 5.2 | `202b227` | `Layer(service, layer_id)` in `services/layer.py` (47 members merged by script, line-checked); `_client` is a read-only property over the service's; constructor rejects a service kind the class doesn't accept; `FeatureLayer`/`MapLayer` compat via `deprecate_legacy_layer_args` (str second positional or `client=`/`service_path=` marks legacy; `inspect.Signature.bind` errors); `BaseLayer = Layer`; `GeocodeService.expected_type` dropped (unreleased). Fixes found on the way: `2c1c56b` (sync/upsert check Editing before the diff query), `168b688` (attachment adds/deletes require Editing; MapServer layers can have attachments). `7c6fb07` renames the guards `_check_*_capabilities` (user). Tests: `7131a67` moves `layers/test_base.py` + `layers/test_feature_layer.py` Layer tests to `tests/services/test_layer.py`; `ecfd3cb` consolidates fixtures (D18), covers composition, MapServer edit gating, and the shim. |
| 2026-12-11 | 5.3 | `80764b8` | `Service.layer(n)` (lazy `Layer` import); `FeatureService`/`MapService` override `layer()` to return `FeatureLayer`/`MapLayer` instead of a `_layer_class` set from `layers/` (D16 revised: no import-order dependence, narrow return types). `Layer.from_url`/`from_item` keep `cls(service, n)` rather than `.layer(n)`, which would need `cast(Self, ...)` and return a plain `Layer` for user subclasses (D10 revised). `Service`/`Layer` exported now (`2600305`, user), not in Phase 9. Tests `f41ee82`: layer fixtures use `.layer(0)`; compat `layer()` and `from_item` types covered in the compat files. |
| 2026-12-12 | 5.4 | `d4449aa` | `Service.layers()` (one `{service}/layers` request, cached tuple); `Layer.name()`/`layer_type()` (`""` when the key is missing) and a public `layer_id`. `layer(n)` caches by id and shares objects with `layers()` (D17 revised, user); a dict return was considered and rejected. Fix `cfc23fb`: `fields()` on group/raster layers (`fields: null`). No empty-listing test: none of the 48 captured listings is empty. Tests `9ee924a`: `test_service.py`/`test_layer.py` cover only `Service`/`Layer`; older classes are tested in their own files (user). |
| 2026-12-12 | 5.5 | `bfdca6b` | `Layer.from_item(layer_name=)`: exact layer or table name, else the item's title on a one-layer service (D19, user; revises I13). `from_item` split into `_resolve_requested_layer`, `_resolve_target_layer`, `_resolve_layer_name` (user). Giving more than one of `layer_id`/`layer_name`/`sublayer` still raises (I19 kept). No path fills the layer's metadata (user). Smoke script run on three public items, one-layer and several-layer. Tests `b6ab046`: one class per helper. Phase 5 done. |
| 2026-12-12 | — | — | D14 amended (user): the 1.x class names warn from the catalog release, not only the legacy constructor. Added as 9.2, with `ARCGIS_ONLINE_BASE_URL` proposed alongside. |
| 2026-12-12 | 6.0 | — | `discovery/catalog/discover_search*.py`, anonymous on `www.arcgis.com` and both city portals. Phase 6 plan written; S1–S14 decided. Changed from the overview: `search()` returns a `SearchResult`, not an async iterator (S1); keywords only, including exclusions and date ranges (user; S2, S14), no raw Esri syntax (S4, S12) and no `title` (S2); `org_id()` replaces `self()`, and the hosted server URL moves to 8.2 (S8); `geocoders()` still returns `GeocodeService`s, through an import inside the method, the one exception to I12 (S9). Phase 6 re-bulleted 6.1–6.7; the MVP ends at 6.5. |
| 2026-12-13 | — | — | `search()` gets a `title=` keyword (user; amends S2, S5, S6), chosen over a `titles_only` flag because it combines with `text`. `text` stays optional; the docstring defines both by where they look. Discovery: grouped `title:` clauses work, and which fields plain text searches was measured (phase-6 findings 28, 29). The date keywords also take `'YYYY-MM-DD'` strings (user; amends S14). |
| 2026-12-13 | 6.1 | `f58603e` | `Portal.org_id()` over a private `_get_self()` that caches `portals/self`, no lock (as services do). Live, anonymous: both city portals return an id, `www.arcgis.com` returns None. Tests `6c380df`. |
| 2026-12-13 | 6.2 | `cfd5e14` | `portal/_search_query.py`: `build_search_query()`, pure. Its output was run live on both city portals, where Esri's date ranges proved to include both ends (phase-6 finding 26). Datetimes finer than a millisecond round up. Tests `810e126`. |
| 2026-12-13 | 6.3 | `93fb4d4`, `ec13fe6` | `Portal.search()` forwards a frozen `SearchQueryFilter` to `SearchOperation` in `operations/search/` (S15, user); the 6.2 builder became that filter, checked in `__post_init__`. Pages after the first are fetched concurrently (S7, user; phase-6 finding 30), with `query()`'s failure handling. Added `SearchResult.to_frame()` and `ItemInfo.is_layer` (user). Live, anonymous: 768 and 365 services from the two city portals. Tests `95e5b8f`. |
| 2026-12-13 | 6.4 | `71445b1` | `Service.from_item`'s layer-item error says `Layer.from_item()` (S11). Test `a004bbd`. |
| 2026-12-13 | 6.5 | `592131f` | `scripts/smoke_test_portal_search.py`: all 7 checks pass anonymously on both city portals and signed in (user) on the default `www.arcgis.com`, which reports the user's org (phase-6 finding 4). Signed in, 2,906 services came back over 30 pages with no duplicates. **The MVP (C13) is done.** |
| 2026-12-13 | — | — | 6.7 (`Portal.geocoders()`, `BaseService.name`; S9, S13) moved to the geocode plan as its Phase 6b (user): that plan's decisions affect the design. 6.6 is all that's left in Phase 6. |
| 2026-12-14 | 6.6 | `2605f7b`, `0e28fd8`, `708d34a` | `item()` moved into `ItemOperation` (S16); `item_groups()` goes through `ItemGroupsOperation`, which takes several ids. `GroupInfo.caller_role` (S10). `fetch_all_or_raise()` in `errors.py` replaces the copies in `query()` and `search()`. Live, anonymous: 26 groups over 50 ArcGIS Online items, none on Enterprise; a private item gives `()`, an unknown id a 400. Signed-in runs by the user confirmed the JSON keys of every role. Tests `5d7186c`, `109bd8d`, `0955c79`. 6.8 (`fetch_groups=`, S17) added. |
| 2026-12-14 | 6.8 | `b012c07` | `fetch_groups=` on `item()` and `search()`, combined in `Portal` (S17). Live, anonymous, 100 items: 0.24 s became 1.36 s on ArcGIS Online, 0.17 s became 0.63 s on Enterprise. Tests `1894802`. 6.9 (`group_ids=`, S18) added. |
| 2026-12-14 | 6.9 | `80fbecb` | `search(group_ids=)` (S18). Live, anonymous, ArcGIS Online: 80 items in one city group, 96 with `outside_org=True`, and all 96 list the group in `groups`. The id check moved to `Portal._validate_id()`. Also fixed 15 older type errors in the search filter. Tests `6b45cf1`. **Phase 6 is done.** |
| 2026-12-14 | — | — | C16: Phase 7 scope cut. `trusted_hosts=` dropped; `token_url=` and keyword-only `UserTokenAuth` params deferred (user); added the `http` token fix. |
| 2026-12-14 | 7.1 | `2d465dd` | `NoAuth` is back to its 1.4.0 form. Tests `c1fe2d8`. 7.2 rules decided (user). |
| 2026-12-14 | 7.2 | `a9d8974` | Trust is (scheme, host) pairs in `_trusted_origins`. Live, anonymous: all 1,133 public service items on the two city portals have `https` URLs. Tests `9c6408a`. |
| 2026-12-14 | 7.3 | `f6b4852`, `96534a4` | `_explain_missing_token()` gives the reason only: untrusted host, `http`, or no credentials. A 498/499 under `NoAuth` is no longer retried, on any host. Tests `e656567`. |
| 2026-12-14 | 7.4 | `1d60115` | `ServerInfo` and `client.server_info(url=None)`, sent without the token (T1-T5). Live, anonymous: city federated, AGOL hosted, standalone and unsecured servers. Tests `fec8141`. Docs in 9.1. **Phase 7 is done.** |
| 2026-12-14 | 7.5 | `cc69ea9`, `ed80080` | `ServerTokenAuth` (C17, T6-T9, user). Live on `sampleserver6` with Esri's published demo login: sign-in, refresh, a secured service and a count. `UserTokenAuth` not yet rechecked on a real portal after the move. Tests `7c26800`. |
| 2026-12-14 | 7.6 | `0cb47fd` | `PortalTokenAuth`, with `UserTokenAuth` a deprecated subclass (C18). Both URLs keyword-only (user). Tests `34b7577`. **Phase 7 is done.** Phase 8 stays in this release (user). |
| 2026-12-14 | 7.7 | `0541701` | Guards against accidental leaks only (`vars(auth)`, tracebacks with locals); code holding the auth can still read both. Tests `191cc84`. |
| 2026-12-14 | 8.1 | `cb9ff65` | `Server` in `archibald/server.py`; `info()` sends `rest/info` itself, without the token (kept, user; phase-8 finding 13). A `ServerInfoOperation` was dropped as too much ceremony (user, `272d6c4`): one fixed request with no second caller stays on the owner, as `portals/self` does on `Portal`; `client.server_info()` removed. Root from `server_url`, else `base_url`, else `auth.server_url`; `/rest` in `server_url` raises `ConfigurationError`. Live, anonymous: federated, standalone, AGOL hosted and unsecured servers; `info()` works with a wrong password. 8.2 plan: one listing operation, `walk()` on `Server`. Tests `da7e924`, `7eab3bf`. |
| 2026-12-14 | 8.2 | `2519e0b` | `folders()`, `services(folder=None)`, `walk()` on `Server`; `ServiceInfo`, `DirectoryListing`. One `DirectoryOperation.execute(folder=None, *, all_folders=False)`: `walk()` first combined on `Server`, then moved into the operation (user), shaped like `SearchOperation` (first request decides the fan-out, private `_fetch_folders`/`_get_listing`); a folder with `all_folders` raises. Folder names must match `\w+` (ASCII), as they go into the path with the token. Live, anonymous: `ags_svr2` 157 services (`Utilities` inaccessible), `ags_host` 51 (`general`, `trans`, `Utilities`), AGOL hosted 506 flat, matching finding 12. Tests `3ed4473`. |
| 2026-12-14 | 8.3 | `5b36ffe` | `server.service(path_or_info)` returns a `Service`, no I/O, cached by path like `layer(n)` (user); a `ServiceInfo` is placed by name and type, never its `url`. `service.server` on `BaseService`: the building `Server`, else from the URL on first access, kept (user). Other types raise `InvalidServiceURL` (user); `GeocodeServer` deferred to geocode 6b.0 as a possible `server.geocoder()`. No reference object like `ItemReference`: one caller, two forms (user agreed). Tests `4405bb9`. **Phase 8 is done.** |
| 2026-12-14 | 9.1 | `e7502d5` | Phase 9 planned (R1-R5, user) and re-split into 9.1-9.6. Exports `Portal`, `Server`, `ItemInfo`, `GroupInfo`, `GroupRole`, `SearchResult`, `ServerInfo`, `ServiceInfo`, `DirectoryListing`; geocode names stay out. No export test (user). |
| 2026-12-14 | 9.2 | `ac12a9e` | API pages: Portal and Server pages; `Service` shows its `BaseService` members (`inherited_members`), `BaseService` itself dropped (user); token auths list the `GenerateTokenAuth` methods by name; old classes and `UserTokenAuth` under Deprecated. `**kwargs: Any` on client and `Layer` for `mkdocs build --strict`. 9.2b planned (R6-R9, user): a clean `Layer`, the 1.x surface in `_LegacyLayer`, which calls the operations itself (no seam on `Layer`). |
| 2026-12-14 | 9.2b | `2163058` | `Layer` ships with the 2.0 signature; the 1.x surface (raw kwargs, positional `query()` args, ESRI units, `supports_*`, the raw-kwarg checks from `QueryOperation`) is in `_LegacyLayer`, `BaseLayer` aliases it (R6-R9, user). After a 2.0 audit (user): `Service._layers_by_id` typed as `Layer`, `Layer` docstring no longer names `FeatureLayer`, `deprecate_positional` keeps the method type; `Layer._service_class` kept. 2.0 checklist draft updated with the deletion map. Tests `1cf2086`, moved to `tests/services/layers/test_base.py`. |
| 2026-12-14 | 9.3 | `945f437` | Usage guide on `Service`/`Layer`: auth opens with "where you sign in" vs "where your services are", `PortalTokenAuth`/`ServerTokenAuth`, `Server.info()` for which one, "Where the token goes"; client on `ArchieClient(auth, *, base_url)`; new "Finding services" (URL, portal item, server directory); 1.x classes in an "Older classes" table that doesn't claim they warn yet (9.6). Several passages reworded (user). |
| 2026-12-14 | 9.4 | `26403c1` | README and `docs/index.md`: quick start on `PortalTokenAuth` + `Layer.from_url`, dropping the broken `sharing/rest/services` base_url; README auth on the two token auths, class table replaced by "Finding services" and "Services and layers", scope line now says "portal administration"; index links into the guide's sections. README's `apply_edits(adds=[...])` example left as is. |
| 2026-12-14 | 9.2c | `1ff21d2` | R10-R11 (user): `Client(auth=None, *, ...)` without `base_url`; `ArchieClient(Client)` keeps the exact 1.4.0 signature, overriding `_build_url` and `_resolve_trusted_origins`, and warns at the caller's line (replaces `deprecate_legacy_client_args`). `Server(client)` falls back to `auth.server_url` only. `from_url` settled: kept on `Service` (mirrors `Layer.from_url`, which `Layer`'s constructor makes necessary); the constructor takes the URL as given. Revert of the layer classes to 1.4.0 rejected. Tests `c0ab88f` (compat in `tests/test_archie_client.py`); docs `6f5e994`. 9.5 next. |
| 2026-12-14 | 9.5 | `4287105` | `[Unreleased]` merged with Phase 7's auth entries: Added `Client`, `Service`/`Layer`, finding services, the token auths; Changed `isinstance(layer, FeatureService)`, case-insensitive types; Deprecated `ArchieClient`, the 1.x layer constructor, `UserTokenAuth`; Fixed group/raster `fields()`, sync/upsert check order, `NoAuth` double request; new Security section. Group/raster fields moved from the draft's Changed to Fixed; Editing checks on attachment edits left out (only reachable through the new `Layer`). Class-name deprecations wait for 9.6, which adds its own changelog entry. |
| 2026-12-15 | 9.6 | `4aa929d` | Every way of building or subclassing `FeatureLayer`, `MapLayer`, `FeatureService`, `MapService` warns once, at the caller's line, and so does reading `BaseLayer` (module `__getattr__` in three modules). `deprecated_class_entry` (a `ContextVar` silences nested construction) and `skip_file_prefixes`, which also skips `ABCMeta`'s frame (`"<frozen "`, and `abc` without its extension: a prefix as long as the whole filename never matches). The 1.x constructor no longer warns on its own. `@overload` for the 1.x constructor tried and reverted (user): the two compat test files turn off pyright's `reportCallIssue` instead. Tests `63f6c53`: mechanism once in `test_deprecations.py`, per-class wiring only (user trimmed duplicates); `tests/services/test_base.py` moved onto `Service`. Changelog `b7ce2a2` (plus an intro line), guide `db3b37b`. **Phase 9 is done, and so is the catalog plan.** |
