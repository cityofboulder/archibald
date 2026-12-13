# Catalog Phase 5 (composition and layer listings: `Layer(service, n)`, `service.layers()`, `layer_name`): detailed plan

> **For future chats:** this is the detailed plan for Phase 5 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

Phase 4 is merged into `feat/catalog` (`4af1774`). `feat/catalog-layers` is branched off it.
Phase 5 adds a public `await service.layers()` for MCP `list_layers`/`describe_layers` (C12) and
`from_item(layer_name=)` on top of it (I6, I19). The services directory was planned here too; C13
moved it to Phase 8 (post-MVP). Its discovery findings (1–5) and open decisions (D1–D4) stay in
this file for Phase 8 to pick up.

**C15 (2026-12-11)** puts a composition refactor first: one `Service` and one `Layer(service, n)`
replace `FeatureService`/`MapService`/`FeatureLayer`/`MapLayer`, which stay in 1.x as compat
subclasses. Decisions D9–D18 below; bullets 5.1–5.3. `layers()` (5.4) and `layer_name` (5.5) then
land on the new classes. The pre-C15 5.1 WIP (C14 class edits, `_LayersMixin`, `LayerInfo`) was
discarded 2026-12-11; D17 keeps its one useful check.

Lifecycle per bullet: code → review → tests → review → commit when told. Docs and CHANGELOG land
in Phase 9.

## 5.0 Discovery findings (2026-12-10)

Captured anonymously with `discovery/catalog/discover_directory.py` into
`discovery/catalog/raw/directory/` (gitignored): six roots (`ags_svr1`, `ags_svr2`, `ags_host` on
`gis.bouldercolorado.gov`; the city's AGOL org `services.arcgis.com/ePKBjXrBZ2vEEgWd`;
`maps.bouldercounty.org`; `services.arcgisonline.com`), up to 5 folders each and 4
`{service}/layers` per root. Combined with Phase 4's 15 `layers.json` captures: 163 layers and
4 tables.

1. **Root and folder listings are `{currentVersion, folders, services}`.** Folders are bare names
   and only one level deep (every folder listing has `folders: []`). Enterprise roots can hold
   only folders (`ags_svr1`: 17 folders, 0 services) or a mix (`ags_host`: 4 folders, 7 services).
2. **AGOL hosted roots have no `folders` key**, list everything flat (506 services in one response,
   no paging) and add a `url` to each entry. Its casing (`/ArcGIS/rest`) differs from the root
   requested (`/arcgis/rest`). Enterprise entries are only `{name, type}`.
3. **A service's `name` includes its folder** (`osmp/TrailsNEW`); its URL is
   `{root}/{name}/{type}`.
4. **Listings include types archie has no class for:** `GPServer`, `SceneServer`, `GeocodeServer`
   next to `FeatureServer`/`MapServer`. One service can appear twice with different types
   (`osmp/AccessibileInfrastructureEDIT` as `FeatureServer` and `MapServer`).
5. **Secured folders are listed at the root but answer `499 Token Required` anonymously**
   (`ags_svr2/Utilities`, `ags_host/general`, `trans`, `Utilities`). With `NoAuth` the error
   message reads "no token was sent to 'gis.bouldercolorado.gov', which isn't the base_url or
   portal host", which is misleading when there is no token at all (Phase 6.4 territory).
6. **`{service}/layers` is `{layers, tables}`** with full layer JSON. Sizes: 5 KB to 754 KB,
   median 45 KB. `GeocodeServer/layers` returns the service JSON instead (no `layers` key).
7. **Layer `type`** is `Feature Layer` (146), `Raster Layer` (13), `Group Layer` (4) under
   `layers`, and `Table` (4) under `tables`. Group and raster layers have `fields: null` and no
   `geometryType`.
8. **Hierarchy:** MapServer layers carry `parentLayer: {id, name} | null` and
   `subLayers: [{id, name}]`; FeatureServer layers have neither key. One county group layer lists
   a dangling `{"id": -1, "name": ""}` sublayer (its layer 17 is missing from the list).
9. **Layer ids aren't contiguous or ordered** (`AgriculturalFields`: 0, 5, 6, 7, 2, 9), as in
   Phase 4 finding 2.
10. **The service root already has a light summary**: `layers`/`tables` with `id`, `name`,
    `type`, `geometryType`, `parentLayerId`, `subLayerIds`, scales. `_get_service_metadata`
    fetches and caches it today. No fields.
11. **Field keys** across 2,787 fields: `name`, `type`, `alias` always; `domain` all but one;
    `length`, `nullable`, `editable`, `defaultValue`, `sqlType` often; the existing
    `FieldsResult` wraps the raw list unchanged.

## Decisions

| ID | Question | Proposal |
|----|----------|----------|
| D1 | Directory API shape? | **DEFERRED to Phase 8 (C13).** Directories are their own object, not `Portal` methods (C13); a `Portal.hosted_directory()` accessor is 8.2. Original proposal: `ServicesDirectory(client, *, root_url=None)` in a new `archibald/directory/` package (like `portal/`); `root_url` defaults to `client.base_url`, else `ConfigurationError` (as `Portal` does with `portal_url`). Methods: `await folders() -> tuple[str, ...]`, `await services(folder=None) -> tuple[ServiceEntry, ...]` (one listing), `await walk() -> DirectoryListing` (root + every folder in a task group; the client's request limiter already bounds it). |
| D2 | `ServiceEntry` fields? | **DEFERRED to Phase 8.** Frozen dataclass `ServiceEntry(name, type, folder, url)` with `_from_esri(entry, root_url)`. `url` is built from the requested root + `name` + `type`, never taken from AGOL's `url` key (finding 2): the host stays the one the caller asked for, which matters for trust (C4). Every type is kept (finding 4); callers filter. |
| D3 | A folder the caller can't read during `walk()`? | **DEFERRED to Phase 8.** Recommend: skip folders that raise `TokenMissingError`/`AuthorizationError` and list them in `DirectoryListing.inaccessible_folders`; any other error propagates (a listing for MCP is more useful partial than not at all). Alternative: fail the whole walk. |
| D4 | Misleading 499 text under `NoAuth` (finding 5)? | **Moved to Phase 7.4** (C11 diagnostics). |
| D5 | What does `service.layers()` read? | **DECIDED 2026-12-10: A.** (A) `{service}/layers`, as C12 says: one request, fields included, so `describe_layers` needs nothing more; up to 754 KB. (B) The cached service root summary (finding 10): free once metadata is fetched, no fields, so `describe_layers` needs one request per layer. 5.2 `layer_name` uses it too, so its cost is that one fetch, cached. |
| D6 | Which classes get `layers()`? | **Revised 2026-12-11 (C15): `Service` only, defined on it directly; no mixin.** **DECIDED 2026-12-10, revised the same day (C14).** `FeatureService` and `MapService` only, defined once in a private `_LayersMixin` (name chosen by the user: a mixin reads as bolted-on behavior). Not `GeocodeService` (finding 6), and not layers: `FeatureLayer`/`MapLayer` no longer subclass the service classes. |
| D7 | `LayerInfo` model? | **Superseded 2026-12-11 by D17 (no model; `layers()` returns `Layer`s).** **DECIDED 2026-12-10.** Frozen dataclass: `id`, `name`, `type` (ESRI layer type, not the portal item type), `is_table` (which list it came from), `geometry_type: str \| None`, `parent_id: int \| None`, `sublayer_ids: tuple[int, ...]` (negative ids dropped, finding 8), `fields: FieldsResult \| None` (None for group/raster). No capabilities (the layer checks them when used) and no description (HTML; add when MCP needs it). `layers()` returns `tuple[LayerInfo, ...]`, layers then tables, in server order (finding 9). |
| D8 | Overlap with layer getters and `ItemInfo`? | **Revised 2026-12-11 (D17): the overlap is gone; a listing entry *is* a layer's metadata.** The `ItemInfo` half stands. **DECIDED 2026-12-10.** `LayerInfo` is a snapshot of one entry in a listing; a layer is a live object with lazy async getters over the same JSON (`{service}/layers` entries equal `GET {layer}`, except AGOL FeatureServer entries omit `spatialReference`). Overlap is `fields`/`geometry_type`, read the same way (`FieldsResult`). No layer overhaul now; `await layer.info()` with thin getters is a 2.0 candidate. No shared base with `ItemInfo`: names look alike (`id`, `type`, `title`/`name`) but come from different systems (phase-4 finding 10); MCP formatting belongs in the tool. |

## Composition decisions (C15)

All DECIDED 2026-12-11 (D13, D14, D18 first; D9–D12, D15–D17 after review).

| ID | Question | Proposal |
|----|----------|----------|
| D9 | Names and modules? | `Service(BaseService)` in `services/service.py`; `Layer` in `services/layer.py`, inheriting nothing. `BaseService` stays the shared base of `Service` and `GeocodeService` (client, path check, metadata cache, `crs`/`description`/`max_record_count`, `from_url`, `from_item`, URL helpers). The `layers/` package keeps only the compat classes. |
| D10 | How are layers built? | `Layer(service, layer_id)` is the one constructor. `service.layer(layer_id)` is sync, does no I/O and doesn't check the id exists (as today's constructor). Layers from one `Service` object share its `_service_metadata` cache. `Layer.from_url(client, url)` / `await Layer.from_item(client, item, *, layer_id=None)` keep their 4.x behavior and messages, but build the service (`cls._service_class`) and call `.layer(n)`. **Revised 2026-12-11 (5.3):** they keep `cls(service, n)`; `.layer(n)` returns the service class's layer type, so `Self` would need a `cast` and be wrong for user subclasses. `Service.from_item` on a layer item still raises, pointing at `Layer.from_item`. |
| D11 | How is the service type checked? | `BaseService._service_types: tuple[str, ...]` replaces `expected_type`; `_validate_path` accepts any, case-insensitively (C8). `Service`: `("FeatureServer", "MapServer")`; `GeocodeService`: `("GeocodeServer",)`; compat subclasses narrow to one. `service.kind` returns the canonical spelling of the matched type (the path keeps the caller's casing). Messages list every accepted type. Nothing branches on `kind` in this phase. `expected_type` stays as a compat class attribute on the narrowed subclasses only. |
| D12 | Where do edit methods go? | On `Layer`: `append`, `apply_edits`, `sync`, `upsert`, attachment edits, `edit_capabilities`, deprecated `supports_*`. Each is gated by a `_check_*_capabilities` guard (`_check_edit_capabilities` for applyEdits, sync, upsert; `_check_attachment_edit_capabilities` for attachment adds/deletes; `_check_attachment_update_capabilities` for updates), so a MapServer layer raises `LayerCapabilityError` before any request. **Corrected 2026-12-11:** at the time, sync/upsert queried first and attachment adds/deletes checked only `hasAttachments`; fixed in `2c1c56b` and `168b688`. 5.2 adds a test per entry point on MapServer metadata to pin that. Docstrings open with "Requires the layer's Editing capability". Cost: autocomplete shows them on MapServer layers. |
| D13 | Service-level getters on a layer (`crs`, `description`, `max_record_count`)? | **DECIDED 2026-12-11: A.** Today they are the service's values through inheritance; `query()` and `extent()` use `layer.crs()` for the default `out_sr`. **(A):** `Layer` keeps the three as one-line delegations to `self.service`, docstrings saying "the service's", so 5.2 is behavior-preserving. (B) Drop them from `Layer` (`layer.service.crs()`), deprecated in 1.x. (C) Switch to the layer's own values (`description`, `maxRecordCount`, `extent.spatialReference`), which needs discovery on how `outSR` defaults. B/C join D8's `layer.info()` as 2.0 candidates. |
| D14 | 1.x compatibility? | **DECIDED 2026-12-11: as below; the legacy form warns.** `FeatureService`/`MapService(Service)` narrow `_service_types`, set `_layer_class`. `FeatureLayer`/`MapLayer(Layer)` set `_service_class`; their constructor also takes the legacy `(client, service_path, layer_id)` form (by position or keyword), detected by `isinstance(first, ArchieClient)` as in C1, building the narrowed service; the legacy form warns (`DeprecationWarning`: "use Layer(service, layer_id) or service.layer(layer_id)"). `FeatureLayer.from_url` keeps checking FeatureServer and returning `FeatureLayer` (`Self`). `BaseLayer = Layer` alias. ~~Class names don't warn in 1.x (CHANGELOG `Deprecated`)~~; 2.0 deletes them. **Amended 2026-12-12 (user):** the class names warn too, from the catalog release (bullet 9.2), so nothing 2.0 deletes goes without a warning. The warning's `stacklevel` lands on the caller (pinned by a `filename` assertion, as in C1). |
| D15 | Operations? | Type hints `FeatureLayer`/`BaseLayer` → `Layer`. `Layer` keeps `_client` (the service's) and `_layer_path`, so operation bodies don't change. Edit operations are built in `Layer.__init__` like the query ones (no I/O). |
| D16 | Circular import? | `layer.py` imports `Service` at runtime (`from_url`/`from_item` build one); `Service.layer()` imports `Layer` inside the method, and compat `_layer_class` is set in `layers/` after both exist. **Revised 2026-12-11 (5.3):** no `_layer_class`; `FeatureService`/`MapService` override `layer()` with their own lazy import. `service.py` names `Layer` under `TYPE_CHECKING` only. |
| D17 | What does `layers()` return, now that a layer is cheap to build from a service? | **DECIDED 2026-12-11: `tuple[Layer, ...]`, no new model.** Each entry of `{service}/layers` becomes `self.layer(entry["id"])` with its `_layer_metadata` filled from the entry, so `fields()`, `geometry_type()`, capabilities and the rest answer with no further request. That works because entries equal `GET {layer}` (finding 6); the one gap, AGOL FeatureServer entries omitting `spatialReference`, is read by nothing (`crs()` is the service's, D13). Layers then tables, in server order (finding 9); cached on the service as the tuple. `Layer` gains two getters, `name()` and `layer_type()` (`"Feature Layer"`, `"Table"`, `"Group Layer"`, `"Raster Layer"`), which `layer_name` (5.5) and MCP need to tell tables and groups apart; `parent_id`/`sublayer_ids` wait until MCP asks (then drop `-1` sublayers, finding 8). An entry without an `id` raises `ServiceError` code `-1` (kept from the `LayerInfo` WIP). Group and raster layers are listed too; querying one is left to the capability checks and the server. Costs: entries are live objects, not frozen snapshots; a layer from `layers()` and one from `layer(n)` are separate objects with separate caches. **Revised 2026-12-12 (5.4, user):** `layer(n)` caches by id, so it returns the same object each time and the filled one after `layers()`; `Layer` gains a public `layer_id`. Still a tuple: a dict by id iterates as ids and repeats `layer(n)`, and a dict by name drops duplicate names. Rejected: `LayerInfo` (D7) duplicates the layer's getters; raw dicts push parsing onto every caller. |
| D18 | Test fixtures? | **DECIDED 2026-12-11: consolidate on the new form.** `feature_service` / `map_service` are `Service` instances; `feature_layer = feature_service.layer(0)`, `map_layer = map_service.layer(0)`. `base_layer` merges into `feature_layer` (64 uses in `tests/services/layers/test_base.py`, a rename). Compat classes are built inside their own tests (construction is the Act there), with `pytest.warns` around the legacy form; `filterwarnings = error::DeprecationWarning:archibald` stays. Each bullet's code commit runs against the old fixtures first, which proves compatibility; its `test(...)` commit then switches them. |
| D19 | Does `layer_name` also match the item's title? | **DECIDED 2026-12-12 (user's idea; revises I13): only when the service lists exactly one layer or table, and only after no layer name matched.** The title is already fetched, so it adds no request. Evidence (4.0 captures, 10 service-root items with a listing): 5 services have one layer, and in 4 the title differs from the layer's name (`Arrests` / `BPD_Data`); the other 5 have several layers and the title names the whole service, so it can't pick one. There, a title that is no layer's name raises, saying so and listing the names. A server name always wins. I4 stands: with no layer given, even a single-layer service raises. |

## Bullets

- [x] 5.0 Discovery (findings above).
- [x] 5.1 Refactor: `_service_types` tuple + `kind` on `BaseService` (D11); `Service` in
      `services/service.py`; `FeatureService`/`MapService` subclass it, narrowed. Tests: new
      `tests/services/test_service.py` (both kinds, casing, rejected types); service fixtures
      switch to `Service` (D18).
- [x] 5.2 Refactor: `Layer(service, layer_id)` in `services/layer.py` from `BaseLayer` +
      `FeatureLayer` bodies (D12, D13, D15); `FeatureLayer`/`MapLayer` compat with the warning
      legacy constructor (D14); `BaseLayer` alias. Acceptance: the existing suite passes on the
      old fixtures. Tests: fixtures consolidated (D18, `base_layer` → `feature_layer`); new
      `tests/services/test_layer.py` (constructor, shared service cache, edits raise on MapServer
      metadata, legacy form warning and argument errors). Moving method tests from
      `tests/services/layers/` into it is a separate `test(...)` commit, if wanted.
- [x] 5.3 `service.layer(n)`; `Layer.from_url`/`from_item` build the service and call it (D10);
      compat classes return their own types. Tests: from_url/from_item return `Layer` with
      `layer.service.kind` set; existing `FeatureLayer.from_*` tests unchanged.
- [x] 5.4 `Layer.name()` / `layer_type()`; `await service.layers() -> tuple[Layer, ...]` on
      `Service`, each layer's metadata filled from its entry, cached on the service (D5, D6, D17);
      not on `GeocodeService`.
- [x] 5.5 `Layer.from_item(layer_name=)` (I6, I19): at most one of `layer_id` / `layer_name` /
      `sublayer`, checked before any request, none on a `/N` item; exact, case-sensitive match on
      `await layer.name()` across `service.layers()`, else the item's title on a one-layer
      service (D19); returns `cls(service, id)`, so `Self` holds (D10), with metadata left to
      load on first use, as on every other path (user); smoke script gains `layer_name` cases.
