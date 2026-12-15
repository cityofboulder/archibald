# Catalog Phase 8: `Server` (`feat/catalog-server`)

`Server` is to an ArcGIS Server what `Portal` is to a portal. It replaces the planned
`ServicesDirectory`. Directory findings 1-5 are in `phase-5-layers.md`; `rest/info` findings are in
`phase-7-auth-trust.md`.

## Findings (2026-12-14)

Script `discovery/catalog/locked_folders.py`.

12. **Locked folders are listed; locked services aren't.** Anonymously, 7 of the 24 folders on the
    city's three servers answer 499 (`housing`, `parks`, `police` on `ags_svr1`; `Utilities` on
    `ags_svr2`; `general`, `trans`, `Utilities` on `ags_host`). `sampleserver6` lists 11 more
    services signed in than anonymously, with no sign of them to an anonymous caller.
13. **`rest/info` is the same signed in; listings aren't.** Script `discovery/catalog/info_signed_in.py`,
    on `sampleserver6` with Esri's demo login: `rest/info` is identical both ways, while the root
    lists 13 folders and 62 services anonymously, 13 and 71 signed in. So `info()` stays without
    the token (T5, user, 2026-12-14) and still works when sign-in is broken; listings send it
    through the client's trust check. A `Server` on an untrusted host lists anonymously without
    saying so; 8.2's docstrings must say it.

## Decisions

| # | Question | Status |
|---|---|---|
| V1 | Object? | **DECIDED 2026-12-14 (user):** `Server(client, *, server_url=None)`, root `https://host/arcgis` as in `ServerTokenAuth`. Works with any auth: the city's federated servers use `PortalTokenAuth`. |
| V2 | Default server? | **DECIDED:** the client's `base_url` server, then `auth.server_url`, else `ConfigurationError`. Never the portal (phase-7 T4). `Server.from_url(client, url)` takes any URL on the server. |
| V3 | `client.server_info()`? | **DECIDED:** removed (unreleased); `Server.info()` replaces it. The client stays HTTP only. The token is still not sent (T5). |
| V4 | Listing entries (D2)? | **DECIDED (user):** frozen `ServiceInfo(name, type, folder, url)`, every type kept. `url` is built from the caller's root, never the server's `url` key. Not `Service` objects: servers list types with no class (`GPServer`). |
| V5 | Unreadable folder in `walk()` (D3)? | **DECIDED (user):** skipped and named in `inaccessible_folders`; other errors raise. Done in 8.2: a 499 or 403 folder is skipped, in `DirectoryOperation.execute(all_folders=True)` (user, 2026-12-14). |
| V6 | `Portal.hosted_directory()`? | **DROPPED (user):** one flat list of 506 services; `search()` covers it. |
| V7 | Down: `server.service(...)`? | **DECIDED 2026-12-14 (user):** `server.service(path_or_info) -> Service`, no I/O, like `service.layer(n)`. Takes `"osmp/TrailsNEW/FeatureServer"` or a `ServiceInfo`. Done in 8.3: cached by path; a `ServiceInfo` goes by name and type; other types raise (user). |
| V8 | Up: `service.server`? | **DECIDED 2026-12-14 (user):** a property on `BaseService`, like `layer.service`. Worked out from the service's URL, no I/O. `Service(client, path)` is unchanged: a layer needs its service, but a service doesn't need a `Server`. Done in 8.3: the building `Server`, else built on first access and kept (user). |
| V9 | `Server` to `Portal`? | **DECIDED 2026-12-14 (user): no link.** `info().owning_portal_url` is an unverified claim (C11), so a person builds the `Portal`. |
