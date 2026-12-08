# Catalog Phase 4 (items, `from_item`, class dispatch): detailed plan

> **For future chats:** this is the detailed plan for Phase 4 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

Phase 3 is merged into `feat/catalog` (`8011b2e`). `feat/catalog-items` is branched off it.
After Phase 3, `from_url` builds a service or layer from an absolute REST URL, auth knows its
portal root (`client.auth.portal_url`), and the token goes only to the `base_url` and portal hosts.
Phase 4 adds a portal item lookup and `from_item`. Called on a base class, `from_item` picks the
concrete class from the item's URL, because a caller holding an item id or an item page URL
doesn't know whether it is a feature or a map layer.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(services): ...`, `feat(portal): ...`, `test(...): ...`, `docs(plans): ...`). Docs and
CHANGELOG land in Phase 7.

### What exists

| Piece | Today |
|---|---|
| `BaseService.from_url(client, url)` | `cls(client, _clean_url(url))`; `_validate_path` checks `path.endswith(expected_type)`, case-sensitive (Phase 2 U5) |
| `BaseLayer.from_url(client, url)` | splits a trailing `/<int>`; raises `InvalidServiceURL` without one (U4) |
| Concrete classes | `FeatureService` / `MapService` / `GeocodeService` (`expected_type` `FeatureServer` / `MapServer` / `GeocodeServer`); `FeatureLayer(FeatureService, BaseLayer)`, `MapLayer(MapService, BaseLayer)` |
| `BaseService`, `BaseLayer` | no `expected_type`; calling `from_url` on them raises `AttributeError` |
| Exceptions | `InvalidServiceURL`, `InvalidParameterError`, `ConfigurationError`, `AuthorizationError`, `ServiceError` |
| Models | frozen stdlib `@dataclass` with a `_from_esri` classmethod |

## 4.0 Discovery findings (2026-12-07)

Captured anonymously with `scripts/discover_items.py` into `scripts/_discovery/` (gitignored):
21 items on `boulder.maps.arcgis.com` and `gis.bouldercolorado.gov/portal`, chosen from a scan of
every public item (1,862 on ArcGIS Online, ~380 service items on Enterprise).

1. **An item's `type` doesn't tell you the service type.** 180 public AGOL items and 2 Enterprise
   items are `type: "Feature Service"` with a `.../MapServer/N` URL; 2 more point at a `MapServer`
   root. Only the URL's `...Server` segment is reliable.
2. **Layer ids aren't 0-based or contiguous.** CHIPS Zone's only layer is id 9; CPW's service lists
   id 28 first; TrailsNEW has no id 2.
3. **`Singlelayer`/`Multilayer` keywords are AGOL-only**, absent on Enterprise items.
4. **`{service}/layers` lists `tables` separately from `layers`** (Enterprise SAMPSPublic: table id 3).
5. **Errors are the same on both portals:** a missing item is `400 Item does not exist or is
   inaccessible` (`ServiceError`); a private item without a token is `403` (`AuthorizationError`).
6. **Casing varies:** an Esri Living Atlas item's URL ends in `/featureserver`.
7. **Enterprise items carry `privateUrl`** (internal hosts, `*.boulder.local:6443`). Not exposed.
8. **Items reference other hosts.** AGOL items point at `gis.bouldercolorado.gov/ags_svr*`,
   `maps.bouldercounty.org` and another org's `services5.arcgis.com`. Per C4 the token never
   follows an item URL to a host the client doesn't already trust.
9. **Several items can point at one URL**, and an item's URL casing can differ from the service's
   own (`/ArcGIS/rest` vs `/arcgis/rest`). Neither affects construction.

## Decisions

| ID | Question | Decision |
|----|----------|----------|
| I1 | How is the class chosen? | **By the URL's `...Server` segment; the item `type` is never used** (finding 1). `FeatureLayer.from_item` on an item whose URL is a `MapServer` raises `InvalidServiceURL`, exactly as `from_url` would. Items with no `url`, or a URL with no supported segment (Web Map, `ImageServer`, `SceneServer`, ...), raise `InvalidServiceURL` naming the item and its type. |
| I2 | Callers who don't know the class? | **`from_item` on a base class dispatches.** `BaseLayer.from_item` returns a `FeatureLayer` or `MapLayer`; `BaseService.from_item` returns a `FeatureService`, `MapService` or `GeocodeService`. On a concrete class it checks `expected_type`. Dispatch happens when `cls` has no `expected_type`. The map lives in `services/_dispatch.py` (imports the concrete classes) and is imported lazily inside the base classmethods to avoid a cycle. **`from_url` does not dispatch** (decided 2026-12-08): a REST URL shows its `...Server` type, so the caller picks the class; add it later only for a concrete need. Rejected: an `__init_subclass__` registry (user subclasses would overwrite entries; `FeatureLayer` inherits `expected_type` rather than defining it); module-level `layer_from_item()` functions (a second public entry point next to the classmethods). |
| I3 | Case of the service type (revises Phase 2 U5)? | **Case-insensitive**, in `_validate_path` (constructor and `from_url`) and in dispatch (finding 6). It only accepts more input; ArcGIS servers already accept any case. The path is kept as given. |
| I4 | Which layer? | **Never assumed.** The layer comes only from: `layer_id=`, `layer_name=`, an item page URL's `sublayer=`, or an item URL ending in `/N` (the item itself names a layer). If none gives one, raise `InvalidParameterError`, even when the service has a single layer (finding 2). |
| I5 | Several layer sources? | `layer_id` and `layer_name` together raise `InvalidParameterError` (pass one). An explicit layer (either kwarg) that differs from `sublayer=` or the URL's `/N` raises `InvalidParameterError` naming both. `sublayer=` and `/N` that differ raise too. Sources that agree are fine. |
| I6 | `layer_name` lookup? | One GET of `{service}/layers`; exact, case-sensitive match on `name` across `layers` **and** `tables` (finding 4). No match raises `InvalidParameterError` listing the available names; several matches raise listing their ids. The `{service}/layers` fetch happens **only** for `layer_name`. |
| I7 | Item page URLs (`.../home/item.html?id=<id>[&sublayer=N]`)? | **`from_item` accepts an item id or an item page URL.** The portal root is the URL's path before `/home/item.html`, so `https://gis.bouldercolorado.gov/portal/home/item.html?id=...` → `https://gis.bouldercolorado.gov/portal` and `https://boulder.maps.arcgis.com/home/item.html?id=...` → `https://boulder.maps.arcgis.com`. The token goes there only if the client already trusts that host (C4 unchanged). `from_url` stays sync (C6), so given an item page URL it raises `InvalidServiceURL` pointing at `from_item`. |
| I8 | Service-level `from_item` on an item whose URL ends in `/N`, or an item page URL with `sublayer=`? | **Raises `InvalidServiceURL`** (decided 2026-12-08): the item names a layer, so a service class is the wrong call; the message points at the layer class's `from_item`. |
| I9 | Item id validation? | **`[0-9a-f]{32}`**, otherwise `InvalidParameterError`. Item ids may come from MCP tool arguments; an unchecked id like `../../portals/self` would reach a different portal endpoint with the token. |
| I10 | Errors from the item lookup? | **Propagate unchanged** (finding 5): `ServiceError` for missing, `AuthorizationError` for no access. |
| I11 | Where does the portal root come from? | `Portal(client, *, portal_url=None)`: the argument, else `client.auth.portal_url`, else `ConfigurationError`. `from_item` passes the item page URL's root as `portal_url` when given one. |

## 4.1 Case-insensitive service type (I3)

- `BaseService._validate_path`: compare `path.lower().endswith(self.expected_type.lower())`.
- `BaseLayer.from_url`'s error message unchanged.
- Tests: the constructor and `from_url` accept `featureserver` / `FEATURESERVER`; the stored path
  keeps the caller's casing.

## 4.2 `ItemInfo` and `Portal.item()` (I9–I11)

- `models/item_info.py`: frozen `ItemInfo` with `id`, `title`, `type`, `type_keywords:
  tuple[str, ...]`, `url: str | None`, `owner`, `access`, `snippet: str | None`, `created` and
  `modified` (`datetime`, UTC, from epoch ms), and `_from_esri(body)`. `privateUrl` is not
  exposed (finding 7). Phase 6 `search()` returns the same model.
- `archibald/portal.py`: `Portal(client, *, portal_url=None)` (I11); `async item(item_id) ->
  ItemInfo` validates the id (I9) and GETs `{portal_url}/sharing/rest/content/items/{id}` via
  `client.get(url=...)`, so `f=json`, error mapping and token scoping come from the client.
- Tests: fixtures built from the captured `item.json` shapes (trimmed, ids and owners replaced);
  id validation; missing portal root; error propagation.

## 4.3 `from_item` (C6, I1–I2, I4–I8)

- `services/_dispatch.py`: `SERVICE_CLASSES = {"featureserver": FeatureService, "mapserver":
  MapService, "geocodeserver": GeocodeService}`, `LAYER_CLASSES = {"featureserver": FeatureLayer,
  "mapserver": MapLayer}`, keyed by the lowercased `...Server` segment; a miss raises
  `InvalidServiceURL` naming the item, its type and the supported types (I1).
- `from_url` given an item page URL (path ending `/home/item.html`) raises `InvalidServiceURL`:
  "... is a portal item page; use from_item()" (I7).
- Shared private helper (in `services/_dispatch.py` or `portal.py`, decided at code time) that
  takes an id or item page URL and returns `(ItemInfo, sublayer | None)`.
- `BaseService.from_item(client, item) -> Self` (async): lookup, then `from_url` on the item's
  URL; a `/N` URL or `sublayer=` raises (I8); dispatches on the base class (I2).
- `BaseLayer.from_item(client, item, *, layer_id=None, layer_name=None) -> Self` (async): lookup,
  resolve the layer per I4–I6, then construct via `from_url` on `{service}/{id}`.
- Placed in each class's Construction section beside `from_url`.
- Tests: one per I4/I5/I6 rule (parametrized, with `ids=`); a "Feature Service" item with a
  `MapServer/N` URL becomes a `MapLayer` via `BaseLayer` and raises via `FeatureLayer`; item page
  URL with and without `sublayer`; no layer given on a single-layer service raises; table matched
  by `layer_name`.
- `scripts/smoke_test_from_item.py` (after tests): runs `from_item` anonymously against the 4.0
  items, so it needs no credentials.
