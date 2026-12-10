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
CHANGELOG land in Phase 8.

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

Captured anonymously with `discovery/catalog/discover_items.py` into `discovery/catalog/raw/` (gitignored):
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
10. **Item JSON and service/layer JSON barely overlap.** For SAMPSPublic only `description` and
    `spatialReference` are shared, and they differ in form (the item's SR is a bare string, empty on
    the AGOL TrailsNEW item). The item has portal facts (`title`, `snippet`, `tags`, `owner`,
    `access`, dates, `typeKeywords`, WGS84 `extent`); the server has fields, capabilities, layers
    and native-SR extents. Names differ (item "OSMP Trails", layer "Trails on OSMP"). A service's
    `serviceItemId` names its own item, which may not be the item that led to it (TrailsNEW layer
    item `d7ad8e15…` vs `serviceItemId` `7b244a53…`) and is null when the server isn't federated.
11. **Item text fields are messy.** `description` and `licenseInfo` are HTML (`<div>`, `<p>`,
    `<span style=...>`, `<br />`, `<a href>`, upper-case `<DIV>` on Enterprise, `&quot;`/`&nbsp;`
    entities). Unset text is `null` on some items and `""` on others, at about equal rates.
    `tags` can be `[""]`. `classification` and `groupDesignations` are `null` on all 15 items.
    `scoreCompleteness` is an int (16–100); `categories` are paths like `/Categories/Environment`.
12. **`content/items/{id}/groups`** returns `{admin, member, other}`, split by the *caller's*
    relationship to each group and limited to groups the caller can see. Anonymous: public groups
    only, all under `other`; an inaccessible item returns three empty lists, **not** a 403.
    Enterprise showed no public groups anonymously. Group JSON keys include `id`, `title`,
    `owner`, `access`, `snippet`, `tags`. Moved to Phase 7 (`item_groups`).

## Decisions

| ID | Question | Decision |
|----|----------|----------|
| I1 | How is the class chosen? | **By the URL's `...Server` segment; the item `type` is never used** (finding 1). `FeatureLayer.from_item` on an item whose URL is a `MapServer` raises `InvalidServiceURL`, exactly as `from_url` would. Items with no `url`, or a URL with no supported segment (Web Map, `ImageServer`, `SceneServer`, ...), raise `InvalidServiceURL` naming the item and its type. |
| I2 | Callers who don't know the class? | **`from_item` on a base class dispatches.** `BaseLayer.from_item` returns a `FeatureLayer` or `MapLayer`; `BaseService.from_item` returns a `FeatureService`, `MapService` or `GeocodeService`. On a concrete class it checks `expected_type`. Dispatch happens when `cls` has no `expected_type`. **Revised 2026-12-10 (I17):** the map is an `_item_classes()` hook on each base class, not `services/_dispatch.py`. **`from_url` does not dispatch** (decided 2026-12-08): a REST URL shows its `...Server` type, so the caller picks the class; add it later only for a concrete need. Rejected: an `__init_subclass__` registry (user subclasses would overwrite entries; `FeatureLayer` inherits `expected_type` rather than defining it); module-level `layer_from_item()` functions (a second public entry point next to the classmethods). |
| I3 | Case of the service type (revises Phase 2 U5)? | **Case-insensitive**, in `_validate_path` (constructor and `from_url`) and in dispatch (finding 6). It only accepts more input; ArcGIS servers already accept any case. The path is kept as given. |
| I4 | Which layer? | **Never assumed.** The layer comes only from: `layer_id=`, `layer_name=`, an item page URL's `sublayer=`, or an item URL ending in `/N` (the item itself names a layer). If none gives one, raise `InvalidParameterError`, even when the service has a single layer (finding 2). |
| I5 | Several layer sources? | `layer_id` and `layer_name` together raise `InvalidParameterError` (pass one). An explicit layer (either kwarg) that differs from `sublayer=` or the URL's `/N` raises `InvalidParameterError` naming both. `sublayer=` and `/N` that differ raise too. Sources that agree are fine. **Confirmed 2026-12-10 (I19); the `layer_name` parts land in 5.3.** |
| I6 | `layer_name` lookup? | One GET of `{service}/layers`; exact, case-sensitive match on `name` across `layers` **and** `tables` (finding 4). No match raises `InvalidParameterError` listing the available names; several matches raise listing their ids. The `{service}/layers` fetch happens **only** for `layer_name`. **Moved 2026-12-10 (I20):** lands in Phase 5.3 on top of `service.layers()`. |
| I7 | Item page URLs (`.../home/item.html?id=<id>[&sublayer=N]`)? | **`from_item` accepts an item id or an item page URL.** The portal root is the URL's path before `/home/item.html`, so `https://gis.bouldercolorado.gov/portal/home/item.html?id=...` → `https://gis.bouldercolorado.gov/portal` and `https://boulder.maps.arcgis.com/home/item.html?id=...` → `https://boulder.maps.arcgis.com`. The token goes there only if the client already trusts that host (C4 unchanged). `from_url` stays sync (C6), so given an item page URL it raises `InvalidServiceURL` pointing at `from_item`. |
| I8 | Service-level `from_item` on an item whose URL ends in `/N`, or an item page URL with `sublayer=`? | **Raises `InvalidServiceURL`** (decided 2026-12-08): the item names a layer, so a service class is the wrong call; the message points at the layer class's `from_item`. |
| I9 | Item id validation? | **`[0-9a-f]{32}`**, otherwise `InvalidParameterError`. Item ids may come from MCP tool arguments; an unchecked id like `../../portals/self` would reach a different portal endpoint with the token. |
| I10 | Errors from the item lookup? | **Propagate unchanged** (finding 5): `ServiceError` for missing, `AuthorizationError` for no access. |
| I11 | Where does the portal root come from? | `Portal(client, *, portal_url=None)`: the argument, else `client.auth.portal_url`, else `ConfigurationError`. `from_item` passes the item page URL's root as `portal_url` when given one. **2026-12-09 (C9):** `NoAuth(portal_url=)` is dropped in Phase 6, so anonymous callers pass the root explicitly; 4.2 tests cover the anonymous path with the explicit argument, not `NoAuth(portal_url=)`. An anonymous `from_item` with a bare id has no portal: use an item page URL, or `item = await Portal(client, portal_url=...).item(id)` then `from_item(client, item)`. |
| I12 | Is `ItemInfo` wired into services or layers? | **No** (decided 2026-12-08, option A). `ItemInfo` is a portal model for any item type (Web Maps and PDFs too; Phase 7 `search()` returns it), not a service or layer model. Item JSON and service/layer JSON barely overlap (finding 10), and the link is many items to one URL, so there's no single item a layer could own. Dependencies run one way: `services` → `portal` → `client`; `from_item` is the only place services import the portal, and `portal` never imports `services`. `from_item` uses the item to build the resource and doesn't keep it; a caller who wants both holds both. Rejected: the layer storing its source item (`None` after `from_url`/constructor; arbitrary among several items); `layer.service_item()` via `serviceItemId` (can differ from the item the caller used, sometimes null, no caller yet; addable later); `ItemInfo` embedding a constructed service/layer (a union type that can't hold a layer for a service-root URL under I4, a live client inside a frozen data model that breaks equality, `repr` and JSON for MCP, and `portal` importing `services`, which recreates the cycle). |
| I14 | `ItemInfo` fields? | **Decided 2026-12-08.** `id`, `title`, `type`, `type_keywords`, `url`, `owner`, `access`, `snippet`, `description`, `tags`, `access_information`, `license_info`, `classification`, `score_completeness`, `categories`, `created`, `modified` (types in 4.2). Unset text (`null` or `""`) becomes `None`; empty strings are dropped from `tags`. `classification` is a raw `dict \| None` until a populated sample is seen (finding 11). Not exposed: `privateUrl` (finding 7), `groupDesignations` (always null, not membership), groups (a separate request; Phase 7 `item_groups`, finding 12). |
| I15 | HTML in text fields? | **Stripped to plain text** (decided 2026-12-08) for `snippet`, `description`, `access_information` and `license_info`; the raw HTML isn't kept. Stdlib `html.parser` (no new dependency): entities unescaped, block tags (`p`, `div`, `br`, `li`, `h1`–`h6`, `tr`) become line breaks, `script`/`style` content dropped, runs of spaces and `&nbsp;` collapsed, at most one blank line in a row, ends trimmed; a result that is empty becomes `None`. Links keep only their text (the `href` is dropped). Lives in `serializers/_html.py`. |
| I16 | Portal module layout? | **A `portal/` package** (decided 2026-12-08), since Phase 7 adds `item_groups`, `search`, `self` and `geocoders`: `portal/__init__.py` exports `Portal`; `portal/portal.py` holds `Portal`; `portal/_item_reference.py` holds the `ItemReference` value object (I18). Models stay in `models/`. One `Portal` class until it grows enough to split by topic. |
| I13 | What does `from_item` accept? | **An item id, an item page URL, or an `ItemInfo`** (decided 2026-12-08). An `ItemInfo` skips the lookup, so search → open (Phase 7, MCP) costs one request, not two. `layer_name` matches the server's layer `name` ("Trails on OSMP"), not the item `title` ("OSMP Trails"); the docstring and the no-match error say so. |

## 4.1 Case-insensitive service type (I3)

- `BaseService._validate_path`: compare `path.lower().endswith(self.expected_type.lower())`.
- `BaseLayer.from_url`'s error message unchanged.
- Tests: the constructor and `from_url` accept `featureserver` / `FEATURESERVER`; the stored path
  keeps the caller's casing.

## 4.2 `ItemInfo` and `Portal.item()` (I9–I11, I14–I16)

- `serializers/_html.py`: `strip_html(text: str | None) -> str | None` per I15.
- `models/item_info.py`: frozen `ItemInfo` and `_from_esri(body)`:

  | Field | ESRI key | Type |
  |---|---|---|
  | `id`, `title`, `type`, `owner`, `access` | same | `str` |
  | `url` | `url` | `str \| None` |
  | `type_keywords` | `typeKeywords` | `tuple[str, ...]` |
  | `snippet`, `description` | same | `str \| None` (HTML stripped) |
  | `tags` | `tags` | `tuple[str, ...]` (empty strings dropped) |
  | `access_information` | `accessInformation` | `str \| None` (HTML stripped) |
  | `license_info` | `licenseInfo` | `str \| None` (HTML stripped) |
  | `classification` | `classification` | `dict \| None` (raw) |
  | `score_completeness` | `scoreCompleteness` | `int \| None` |
  | `categories` | `categories` | `tuple[str, ...]` |
  | `created`, `modified` | same | `datetime` (UTC, from epoch ms) |

  Phase 7 `search()` returns the same model.
- `portal/` package (I16): `Portal(client, *, portal_url=None)` (I11); `async item(item_id) ->
  ItemInfo` validates the id (I9) and GETs `{portal_url}/sharing/rest/content/items/{id}` via
  `client.get(url=...)`, so `f=json`, error mapping and token scoping come from the client.
  `_item_reference.py` lands in 4.4.
- Tests: `strip_html` cases parametrized from the captured shapes (nested `div`/`span`, upper-case
  tags, `<br />`, entities, `&nbsp;`, links, empty-after-strip → `None`); `ItemInfo` fixtures from
  the captured `item.json` shapes (trimmed, ids and owners replaced), including `null` vs `""`
  text and `[""]` tags; id validation; missing portal root; error propagation.

## 4.3–4.9: `from_item`, split (2026-12-10)

The original 4.3 (one bullet: item references, layer resolution, a `{service}/layers` lookup,
class dispatch, the `from_url` guard and a smoke script) was too much for one review. It is split
below, built bottom-up so each bullet works and is tested before the next one uses it.
`layer_name` (I6) moves to Phase 5 (I20). The uncommitted 2026-12-10 work in
`services/base.py` and `services/layers/base.py` did all of this in one pass. Use it as reference
code and carve it up by bullet; don't commit it as one piece.

### Construction flows

Every way a caller can build a service or layer, and the bullet that adds each step. The public
call styles don't change: layers are built directly (constructor, `from_url`, `from_item` on the
layer class), never by a service (I20).

```mermaid
flowchart TD
    REL["relative path + base_url"] --> CTOR
    RURL["REST URL .../FeatureServer[/N]"] --> FROMURL["Cls.from_url (sync)"]
    PAGEURL_U["item page URL"] --> FROMURL
    FROMURL -- "item page (4.8)" --> ERRP["InvalidServiceURL: use from_item"]
    FROMURL -- "service: clean" --> CTOR
    FROMURL -- "layer: clean + split /N (4.3)" --> CTOR

    ID["item id"] --> FI["Cls.from_item (async)"]
    PAGE["item page URL ?id=&sublayer="] --> FI
    INFO["ItemInfo (Portal.item / search)"] --> FI
    FI --> REF["ItemReferenceerence.parse: no I/O (4.4)"]
    REF --> RES["ItemReferenceerence.resolve"]
    RES -- "id or page: Portal.item()" --> ITEM["ItemInfo + sublayer"]
    RES -- "ItemInfo: no request" --> ITEM
    ITEM --> SPLIT["item.url: clean + split /N (4.3, 4.5)"]
    SPLIT --> KIND{"service or layer class?"}
    KIND -- "service" --> SVC["any layer named? raise (I8) (4.5)"]
    KIND -- "layer" --> LYR["one layer from layer_id / sublayer / /N (4.6); layer_name in 5.3"]
    SVC --> CLS{"cls has expected_type?"}
    LYR --> CLS
    CLS -- "concrete" --> CTOR
    CLS -- "BaseService / BaseLayer (4.7)" --> DISP["_item_classes(): by ...Server segment"] --> CTOR
    CTOR["Cls(client, service_path[, layer_id]): _validate_path checks expected_type"]
```

### Decisions from the split (2026-12-10)

| ID | Question | Decision |
|----|----------|----------|
| I17 | Where does the dispatch map live (revises I2)? | **A `_item_classes()` static hook** on `BaseService` (`FeatureService`, `MapService`, `GeocodeService`), overridden on `BaseLayer` (`FeatureLayer`, `MapLayer`), with the concrete classes imported inside the hook. `_item_class(url)` returns `cls` when it has `expected_type`, else looks up the URL's lowercased last segment. Method lookup picks the right map, so there's no `services/_dispatch.py`. |
| I18 | What does item-reference parsing look like (refines I16)? | **A frozen `ItemReference` dataclass in `portal/_item_reference.py`**, like `QueryFilter`: `item_id`, `portal_url`, `sublayer`, `info`. `ItemReference.parse(item)` takes an id, an item page URL or an `ItemInfo` with no I/O; a non-integer `sublayer` raises `InvalidParameterError` there. The id is checked in `resolve()`, by `Portal.item()` before any request (I9), not in `parse` (decided 2026-12-10: validating input isn't parse's job, and it would duplicate `Portal.item()`). `await ref.resolve(client) -> ItemInfo` returns `info` or calls `Portal(client, portal_url=...).item(item_id)`. The item URL's clean/split stays in services. |
| I19 | How do layer sources combine (revises I5)? | **Revised 2026-12-10 (user): the caller asks for at most one layer, and an item that names a layer is that layer.** `layer_id` and an item page URL's `sublayer` together raise before any request ("pass one or the other, not both"). An item URL ending in `/N` is that layer; giving `layer_id` or `sublayer` as well always raises, naming the argument and pointing at `from_url()` for another layer of the service. A service-root URL needs one of them (I4). No source comparison or agreement rule. 5.3: `layer_name` is a third way to ask, under the same "one of" rule, checked before any request. Discovery check (2026-12-10): 4 of 15 captured items have `/N` URLs (layer items on multi-layer services, both portals); single-layer services' items point at the service root. |
| I20 | Should services build layers? | **No `service.layer()` factory.** Layers are built directly; a factory would be a second construction path, needs a circular import (`_layer_class`), and appears on layers too because `FeatureLayer` is a `FeatureService`. **The listing goes on the service instead:** public `await service.layers()` (layers and tables, cached on the service) in Phase 5.2, for MCP `list_layers`/`describe_layers`. **`layer_name` (I6) moves to Phase 5.3** and searches `service.layers()`, so `{service}/layers` has one parser and its model comes from Phase 5's discovery. Possible 2.0 question, not planned: a layer that *has* a service rather than *is* one would make a factory natural. |
| I21 | Is base-class dispatch needed (revises C8, I2, I17)? | **No; dropped 2026-12-10 (user).** `BaseService` and `BaseLayer` were never meant to be called directly; they fail in the constructor and `from_url` (no `expected_type`), and `from_item` matches that. A wrong concrete class already raises `InvalidServiceURL` ("Expected path ending in 'FeatureServer', got: .../MapServer") via `_validate_path`, as `from_url` does. A caller who doesn't know the class fetches the item (`Portal(...).item(id)`), reads `info.url`, and passes the `ItemInfo` to the right class's `from_item` at no extra request (I13). I2 and I17 are void; the rest of C8 (case-insensitive type, item page URLs, URL decides over item `type`) shipped in 4.1, 4.4, 4.5. |

## 4.3 Refactor: `_split_layer_id` on `BaseService`

- Move `BaseLayer.from_url`'s `/<int>` regex into `BaseService._split_layer_id(url) -> (url,
  int | None)` so `from_item` (4.5) can reuse it. No behavior change; existing `from_url` tests
  pass unchanged. `refactor(services)` commit.

## 4.4 `ItemReference` (I7, I9, I13, I18)

- `portal/_item_reference.py`: frozen `ItemReference(item_id, portal_url=None, sublayer=None, info=None)`.
  - `parse(item)`: an `ItemInfo` → `ItemReference(item.id, info=item)`; an item page URL (path ends
    `/home/item.html`, case-insensitive) → portal root = path before it, `id` and `sublayer` from
    the query; any other absolute URL → `InvalidParameterError`; otherwise a bare id.
  - `sublayer` must be ASCII digits (as in `_split_layer_id`), else `InvalidParameterError`.
  - `async resolve(client) -> ItemInfo`: `info`, or `Portal.item()` (id validated there before
    any request, I9; root from `portal_url`, else `auth.portal_url`, else `ConfigurationError`;
    errors propagate, I10). A page URL with no `id=` fails here with `Invalid item id ''`.
- `is_item_page_url(url: str | httpx.URL) -> bool`: public module-level function beside
  `ITEM_PAGE_PATH`, so 4.8's `from_url` imports it directly (the user prefers that over calling a
  helper through the class).
- Tests: each input kind; AGOL and Enterprise page roots; `sublayer` absent / int / non-int; bad
  id; `resolve` with `info` makes no request; a bare id with no portal raises.

## 4.5 `BaseService.from_item`, concrete classes (C6, I1, I8)

- `from_item(client, item) -> Self` (async): `ItemReference.parse` → `resolve`; `item.url is None` →
  `InvalidServiceURL` naming the item id and type; clean and split `/N` (4.3); a `/N` or
  `sublayer` → `InvalidServiceURL` pointing at the layer class's `from_item` (I8); construct, so
  `_validate_path` rejects a mismatched type (I1).
- No dispatch yet: on `BaseService` itself it fails like `from_url` does (no `expected_type`).
- Tests: `FeatureService`/`MapService`/`GeocodeService` from an `ItemInfo`; a "Feature Service"
  item with a `MapServer` URL raises on `FeatureService`; no URL; Web Map / `ImageServer` URL;
  `/N` and `sublayer` raise.

## 4.6 `BaseLayer.from_item`, concrete classes (I4, I5/I19)

- `from_item(client, item, *, layer_id=None) -> Self` (async). `layer_name=` is added in 5.3.
- Per I19: `layer_id` + `sublayer` raise before any request; a `/N` item is that layer and
  rejects either; a service-root item needs one (I4). `BaseService._resolve_item(client,
  reference) -> (ItemInfo, service_url, url_layer_id)` is shared with `BaseService.from_item`
  (own `refactor` commit).
- Tests: `/N` and `layer_id` on both layer classes; `sublayer` via an item page; `layer_id` +
  `sublayer` with no request; `layer_id`/`sublayer` on a `/N` item naming the argument; no
  layer on a service item; a "Feature Service" item with a `MapServer/N` URL on `FeatureLayer`.

## 4.7 Base-class dispatch: dropped 2026-12-10 (I21)

Not built. `BaseService` and `BaseLayer` are never meant to be called; see I21.

## 4.8 `from_url` rejects item page URLs (I7)

- `from_url` given a path ending `/home/item.html` raises `InvalidServiceURL`: "... is a portal
  item page; use from_item()". Uses 4.4's item page check.
- Tests: service and layer `from_url` on AGOL and Enterprise page URLs.

## 4.9 Smoke script

- `scripts/smoke_test_from_item.py`: runs `from_item` anonymously against the 4.0 items (item
  page URLs, since `NoAuth` has no portal), covering both layer classes, `sublayer` and the URL `/N`. No
  credentials needed. 5.3 adds `layer_name` cases.
