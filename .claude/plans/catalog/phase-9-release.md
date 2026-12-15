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
- 9.3 Usage guide: auth section ("where do I sign in" vs "where are my services"), client
  signature, a new "Finding services" section, services and layers on `Service`/`Layer`.
- 9.4 README and `docs/index.md`: quick start on the new names, links into the guide.
- 9.5 CHANGELOG `[Unreleased]`, last, so entries can link to the guide's anchors.
- 9.6 Deprecation warnings on the old class names (the overview's 9.2, unchanged).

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
