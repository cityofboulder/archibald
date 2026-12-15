# Catalog Phase 9: Release polish (`feat/catalog-docs`)

Everything Phases 1-8 added reaches the docs, exports and changelog here, and the old class names
start warning. Base for "what changed" is `next-minor` (1.4.0 is already released and logged).

## Inventory (2026-12-14)

**Changelog.** `[Unreleased]` has only Phase 7's auth entries (`PortalTokenAuth`,
`ServerTokenAuth`, `ARCGIS_ONLINE_BASE_URL`, `TokenRefreshError`, `UserTokenAuth` deprecated).
Nothing yet from Phases 1-6 or 8. 55 feat/fix/refactor commits since `next-minor`.

**Exports.** `archibald` exports `Service` and `Layer` (5.3) but not `Portal`, `Server`, or any
model they return (`ItemInfo`, `GroupInfo`, `SearchResult`, `ServerInfo`, `ServiceInfo`,
`DirectoryListing`). `archibald.models` has them all; `archibald.portal` has `Portal`.

**API pages.** `api/auth.md` lists `UserTokenAuth`, not `PortalTokenAuth`/`ServerTokenAuth`.
`api/services.md` lists only the four typed classes and the two bases. No page for `Portal` or
`Server`. `api/models.md` lacks the six models above.

**Usage guide.** Built around `FeatureLayer`/`MapLayer`, `ArchieClient(base_url, auth)` and
`UserTokenAuth` (30 old-name uses across README, index and usage). No section on finding services:
`from_url`, `from_item`, `Portal`, `Server`.

## Bullets (replace 9.1-9.2 in the overview; R2)

Each is its own code → review → commit cycle; docs bullets have no tests.

- 9.1 Exports: `Portal`, `Server` and the models their methods return.
- 9.2 API reference pages: auth, services (new classes first, old ones under "Deprecated"), new
  Portal and Server pages, models.
- 9.2b A clean `Layer`: the 1.x surface moves to a private `_LegacyLayer`, the base of
  `FeatureLayer` and `MapLayer` (R6-R9, added 2026-12-14). Before 9.3, so the guide documents
  the final `Layer`.
- 9.2c `Client` (R10-R11, added 2026-12-14): today's `ArchieClient` renamed `Client`, without
  `base_url`; `ArchieClient` becomes a subclass with the exact 1.4.0 signature, holding the
  relative-path join and its trusted host. Before 9.5, which changes shape with it; 9.3 and 9.4
  get a rename pass.
- 9.3 Usage guide: auth section ("where do I sign in" vs "where are my services"), client
  signature, a new "Finding services" section, services and layers on `Service`/`Layer`.
- 9.4 README and `docs/index.md`: quick start on the new names, links into the guide.
- 9.5 CHANGELOG `[Unreleased]`, last, so entries can link to the guide's anchors.
- 9.6 Deprecation warnings on the old class names (the overview's 9.2, unchanged). Done 2026-12-15 (`4aa929d`).

## Draft changelog inventory (to check against the code while writing 9.5)

- **Added:** `Service`/`Layer`, `service.layer(n)`, `service.layers()`; `from_url()` and
  `from_item()` on services and layers, `Layer.from_item(layer_name=)`; `Portal` (`item()`,
  `item_groups()`, `org_id()`, `search()`) with `ItemInfo`, `GroupInfo`, `SearchResult`;
  `Server` (`info()`, `folders()`, `services()`, `walk()`, `service()`) and `service.server`,
  with `ServerInfo`, `ServiceInfo`, `DirectoryListing`; `ArchieClient.auth`; absolute URLs
  accepted everywhere.
- **Changed:** `ArchieClient(auth, *, base_url=None)`, both optional, `auth` defaults to
  `NoAuth()`; service type matched case-insensitively; `isinstance(layer, FeatureService)` is
  False; group and raster layers return no fields; attachment adds/deletes and sync/upsert check
  the Editing capability first.
- **Deprecated:** `ArchieClient(base_url, auth)` positional form; the legacy layer constructor;
  `FeatureLayer`, `MapLayer`, `FeatureService`, `MapService`, `BaseLayer` (9.6).
- **Security:** the token goes only to the `base_url` and portal hosts, never over `http`; a
  `NoAuth` client no longer retries token errors; the error says why no token was sent.

## Decisions

| # | Question | Status |
|---|---|---|
| R1 | Which names does `archibald` export? | **DECIDED 2026-12-14 (user):** `Portal`, `Server`, and every model a public method returns: `ItemInfo`, `GroupInfo`, `SearchResult`, `ServerInfo`, `ServiceInfo`, `DirectoryListing`, and the `GroupRole` alias. Geocode symbols stay out until geocode ships. |
| R2 | Split 9.1 into the bullets above? | **DECIDED 2026-12-14 (user):** yes; one 9.1 would be a single review of every doc at once. |
| R3 | Usage guide shape? | **DECIDED 2026-12-14 (user):** new "Finding services" section after Client (`from_url`, `Portal` search → `from_item`, `Server` walk → `service()`); "Services and layers" rewritten on `Service`/`Layer`, the old classes in one short "Older classes" note. All examples on the new names, since 9.6 makes the old ones warn. |
| R4 | API page layout? | **DECIDED 2026-12-14 (user):** nav gains Portal and Server pages; services page leads with `Service`/`Layer`, the four typed classes and `BaseLayer` under "Deprecated". |
| R5 | Release number? | **DECIDED 2026-12-14 (user):** 1.5.0 (new features, deprecations, nothing removed). The README downloads badge waits for the release itself, not this phase. |
| R6 | Raw query parameters on `Layer`? | **DECIDED 2026-12-14 (user): option (a).** `Layer.query()` and `Layer.query_attachments()` take no `**kwargs`; a raw parameter with no named param (`resultType`, `gdbVersion`, `maxAllowableOffset`, ...) can't be sent through `Layer`, and gets a named param when someone needs it. Rejected: (b) named params for the common ones now (speculative), (c) a `params: dict` escape hatch ("kwargs in a different robe"). `FeatureLayer`/`MapLayer` keep the raw kwargs through 1.x. |
| R7 | Where does the 1.x surface live? | **DECIDED 2026-12-14 (user):** a private `_LegacyLayer(Layer)` in `services/layers/base.py`, the base of `FeatureLayer` and `MapLayer`. It overrides `query()` (positional deprecation, raw kwargs with `warn_replaced_kwargs`, ESRI unit names) and `query_attachments()` (raw kwargs), and holds the nine deprecated `supports_*` accessors. 2.0 deletes the file. |
| R8 | How does the override reach the operation with raw kwargs? | **DECIDED 2026-12-14 (user):** `_LegacyLayer.query()` and `query_attachments()` call their operations directly, passing raw kwargs as `extra=`; `Layer` gets no private hook (a `_query(..., extra)` seam was rejected: `Layer` is built as 2.0 wants it). About 20 lines are repeated per method until 2.0 deletes `_LegacyLayer`. `QueryOperation`'s `extra=` and `_validate_extra` stay for the legacy route until 2.0. |
| R9 | What is `BaseLayer`? | **DECIDED 2026-12-14 (user):** an alias of `_LegacyLayer`, not `Layer`, so 1.x code that names `BaseLayer` keeps every 1.x behaviour, and `isinstance(feature_layer, BaseLayer)` stays True. `isinstance(Layer(...), BaseLayer)` is False, which breaks nothing since `Layer` is new. 9.6 still warns on the name. |
| R10 | Rename the client? | **DECIDED 2026-12-14 (user):** yes. `Client(auth=None, *, timeout=..., ...)` is the class every new object takes (type hints move to `Client`). `ArchieClient(Client)` keeps 1.4.0's `(base_url, auth, timeout, ...)` exactly and warns in its own `__init__` (`stacklevel=2`), replacing `deprecate_legacy_client_args`. Security fixes stay shared (they're in `_request`). `ArchieClientError` keeps its name. Rejected: reverting `FeatureLayer`/`MapLayer`/services to 1.4.0 copies (about 1,850 frozen lines ported onto today's operations, for private plumbing only, since 9.2b already made `Layer` clean). |
| R11 | Does `Client` keep `base_url`? | **DECIDED 2026-12-14 (user):** no. Relative paths give way to `from_url()`, `from_item()` and `server.service(path)`; `Server(client)` falls back to `auth.server_url` only. `base_url`'s other job, an extra host that gets the token, matters only for a portal whose federated server is on another host; such users keep `ArchieClient(base_url, auth)` through 1.x, and a trust param (e.g. `token_hosts=`) is added when someone asks. The 2.0 checklist must say so before `ArchieClient` is removed. **Open:** with absolute URLs only, does `Service(client, url)` still need `from_url()` beside it (e.g. the constructor takes a clean URL, `from_url()` strips query, token and fragment)? |

### 9.2b notes

- Folded in (user, 2026-12-14, after a 2.0 audit): `QueryOperation._validate_extra` moves to
  `_LegacyLayer._validate_raw_kwargs`, leaving the operation only an `extra=` passthrough;
  `Service._layers_by_id` is `dict[int, Layer]` (the compat services `cast`); `Layer.__init__`'s
  docstring no longer names `FeatureLayer`; `deprecate_positional` keeps the method's type so the
  override type-checks. `Layer._service_class` stays (private; removing it means overriding
  `from_item()`). The 2.0 checklist draft now lists the whole-file deletions and the few lines in
  code that stays.

- Tests: layer fixtures build `Layer` (D18), so tests of raw kwargs, positional args, ESRI units
  and `supports_*` (about 9 in `tests/services/test_layer.py`, e.g. `query(resultType="tile")`)
  move to `tests/services/layers/test_base.py` (mirrors `_LegacyLayer`'s module), on
  `FeatureLayer` fixtures, with the `_validate_extra` tests from `test_query.py`. New tests: `Layer.query()`/`query_attachments()` reject a raw kwarg
  with `TypeError`; `Layer` has no `supports_*`.
- Docs: the `Layer` page then shows no deprecations; `**kwargs: Any` on `Layer` (9.2) goes away
  with the parameter.
- Changelog (9.5): `Layer` is new, so nothing is "Changed"; say under `Added` that raw query
  parameters stay on the 1.x classes only.
