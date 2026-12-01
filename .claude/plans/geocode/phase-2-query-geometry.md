# Geocode Phase 2 (query geometry): detailed plan, rev 3

> **For future chats:** this is the detailed plan for Phase 2 only. The overview, the full decision
> log and the progress log are in `.claude/plans/geocode-plan.md`. Resume at the first bullet
> below that isn't marked done in geocode-plan.md §7.

## Context

Phase 1 is merged into `next-minor`. Phase 2 (`feat/geocode-query-geometry`, off `next-minor`)
does four things:
- builds the geometry and SR serializers every later phase relies on;
- fixes the `BaseService.crs()` WKT bug;
- adds a validated shapely geometry filter, with buffering, to `BaseLayer.query`;
- makes `layer.query(geometry=item.to_shapely(), in_sr=item.crs)` work.

Rev 3 applies the 2026-11-30 reviews:
- `_geometry.py` gains a points-only `geometry_from_esri` beside `geometry_to_esri` (D20,
  revised: the direction-flagged `convert_geometry` refactor was dropped);
- numeric SR strings are treated as WKIDs;
- `spatial_rel` takes simple names and is validated per ESRI's documented shape-type rules;
- buffering and the `crs()` fix are in scope;
- per-phase plans move to their own files to limit context bloat.

## Plan files

Later phases follow this file's pattern (`geocode/phase-N-<slug>.md`), each written when its phase
starts. geocode-plan.md keeps only one line per bullet, the decisions (D-entries) and the progress
log.

Lifecycle per bullet is unchanged: code → review → tests → review → commit when told.
Commits are atomic.

## Research findings (ESRI docs, 2026-11-30)

- **Query `geometry` param** (Query (Feature Service/Layer), Query (Map Service/Layer)):
  - Accepted forms: "JSON structures" (geometry objects), "Envelope simple syntax"
    (`xmin,ymin,xmax,ymax`) and "Point simple syntax" (`x,y`).
  - `geometryType` defaults to an envelope.
  - `inSR` takes a WKID or a spatial-reference JSON object (WKT allowed; WKT2 from 11.2). It
    defaults to the layer SR (feature service) or the map SR (map service).
  - Geometry objects carry an optional `spatialReference`. ESRI does not document how it takes
    precedence over `inSR`, so we always send both, and they agree.
- **`spatialRel`:** the default is intersects. Layers on 10.9.1+ may advertise
  `supportedSpatialRelationships`. `relationParam` is "not supported on ArcGIS Enterprise hosted
  feature services".
- **`distance`/`units`:** apply only when `supportsQueryWithDistance` is true. Units are Meter,
  StatuteMile, Foot, Kilometer, NauticalMile, USNauticalMile. **Omitted units default to
  `esriSRUnit_Foot` on Enterprise and to Meter on AGOL**, which backs the require-units decision.
  The buffer is geodesic.
- **Relation semantics** (ArcObjects `esriSpatialRelEnum`, `ISpatialFilter`; GeoEvent spatial
  filters):

  | Rel | ESRI definition (query vs target) | Documented applicability |
  |---|---|---|
  | intersects | "Query Geometry Intersects Target Geometry" | all combinations |
  | envelope_intersects | envelope of query ∩ envelope of target | no restriction stated |
  | index_intersects | query envelope ∩ target's index entry | no restriction stated |
  | touches | share a boundary, interiors disjoint | **all except Point/Point** |
  | overlaps | intersection has the same dimension and differs from both | **Area/Area, Line/Line, Multipoint/Multipoint only** |
  | crosses | interior intersection has lower dimension than the max | ArcObjects: **Line/Line, Line/Area, Multipoint/Area, Multipoint/Line**. GeoEvent: line/line and line/polygon only. ⚠ conflict |
  | within | "Query Geometry is Within Target Geometry" | "all combinations" (geometrically, query dim ≤ target dim) |
  | contains | "Query Geometry Contains Target Geometry" | "all combinations" (target dim ≤ query dim); GeoEvent: "not possible for a point… to contain a polyline or polygon" |
  | relation | custom DE-9IM via `relationParam` | none stated |

  No source says whether an inapplicable combination errors or returns empty. The REST pages
  do not confirm that query = REST `geometry` and target = layer feature (forum reports suggest
  within/contains may be reversed in REST). ⚠ Both are settled by 2.0.

- **2.0 results** (full write-up in geocode-plan.md §3 "Query geometry"):
  - Direction is query = REST `geometry`, target = layer feature, on every server.
  - Inapplicable combinations return empty, never an error.
  - Multipoint crosses: empty on Enterprise, matched on AGOL.
  - Disjoint exists on AGOL only.
  - `relationParam` is honored everywhere, but only for counts on AGOL.

## Decision log changes (fold into §6)

- **D13 (amended):**
  - `spatial_rel` defaults to `None` and is sent only when given. A non-None default would
    overwrite an existing `spatialRel=` kwarg.
  - Buffering becomes named (D16).
  - Shapely geometry is serialized via `query_geometry_params` (D20).
- **D16:** Simple-name `Literal`s, defined in `models/_literals.py`.
  - `SpatialRel`: `intersects`, `envelope_intersects`, `index_intersects`, `contains`,
    `crosses`, `disjoint` (D22), `overlaps`, `touches`, `within`, `relation` (D21).
  - `DistanceUnit`: `meters`, `kilometers`, `feet`, `miles`, `nautical_miles`,
    `us_nautical_miles`.
  - The maps to ESRI strings are local to `QueryOperation`.
  - Raw ESRI strings still work through `**kwargs`. A named parameter plus its ESRI kwarg raises.
  - `relation` requires a `relationParam` kwarg.
  - `distance` requires `units`, and vice versa. Per 2.0, Enterprise silently ignores a distance
    sent without units.
- **D17:** `convert_sr(sr, *, direction: Literal["from_esri", "to_esri"])`, dispatching through a
  function-local dict of the private converters (a bad direction raises `KeyError`). No `@overload`s:
  no type checker runs in this project.
  - `to_esri`: int (not bool) → `{"wkid": n}`; a numeric str (after strip) → WKID; any other
    non-empty str → `{"wkt": s}`; anything else raises.
  - `from_esri`: `latestWkid` → `wkid` → `wkt` → `wkt2` → None (City MS echoes WKT as `wkt2`).
  - `sr_param(sr) -> str` is the wire form: `str(wkid)` (today's `outSR` bytes) or WKT JSON.
- **D18:** The `BaseService.crs()` WKT fix lands in Phase 2 (into `next-minor`, not a `fix/` →
  `main` branch).
- **D19:** `spatial_rel` is validated client-side against the shape classes of the query geometry
  (after buffering) and the layer. The class is point, multipoint, line or polygon (envelope
  counts as polygon). The rule table is encoded from the ESRI docs above, and the ⚠ cells and
  direction are confirmed by 2.0. When a layer advertises `supportedSpatialRelationships`, an
  unsupported rel raises `LayerCapabilityError`.
  - **Settled by 2.0:** the rules reject only combinations that can never match on any server.
    `crosses` follows ArcObjects, so multipoint/line and multipoint/polygon are allowed even though
    Enterprise returns empty for them.
- **D21:** `relation` stays and requires a `relationParam` kwarg. Its docstring documents two
  limits: AGOL hosted layers honor it only with `returnCountOnly` (feature queries return 400), and
  City FS silently treats an invalid pattern as intersects. The count-mode gap in `query()` is
  issue #10, handled separately.
- **D22:** `disjoint` → `esriSpatialRelDisjoint`, with the same advertised-relationships check as
  every other rel (Enterprise 11.5 doesn't advertise it, so it raises there). **Amended 2026-12-01 (smoke test):** AGOL honors `disjoint` only with `returnCountOnly`, like `relation` (2.0 had probed counts only); ids, json and geojson feature queries all 400. Kept, with the limit in the `spatial_rel` docstring; usable on AGOL once #10 adds count mode.
- **D23:** WKT `outSR` with `f=geojson` fails (Enterprise 400; AGOL mislabels the crs). A geometry
  query with a WKT CRS and no `out_sr` sends `outSR=4326` and reports `crs=4326` (amended
  2026-12-01: an explicit 4326 returned byte-identical coordinates to an omitted `outSR` on City
  FS/MS and AGOL, so `outSR` and `crs` stay one value). An explicit WKT
  `out_sr` with `return_geometry=True` raises `InvalidParameterError`.
- **D24 (2026-12-01):** `crs()` returns None when the service declares no `spatialReference`
  (the documented 3857 default is dropped). Shipped as a fix in the minor, not deferred to 2.0:
  real services always declare an SR. The CHANGELOG calls out the removed default.
- **D20 (revised 2026-11-30):** `geometry_to_esri` stays, and gets a points-only sibling.
  - `geometry_to_esri(geom, sr=None)` is today's behavior, plus an embedded `spatialReference`
    when `sr` is given.
  - New `geometry_from_esri(geom) -> Point | None`, points only: `{x, y[, z]}` → `Point`; absent
    → None; the classic `{"x": "NaN", "y": "NaN"}` → None; any other shape raises.
    - As built (2.3): a malformed shape or non-numeric coordinates raise `ServiceError(code=-1,
      raw_response=geom)`, as `apply_edits` does for malformed responses. A `z` that is None or
      NaN gives a 2D point; NaN Z isn't valid JSON when the point is sent back to a server.
    - Callers are the geocode location models in Phases 4–6.
    - No reader of ESRI lines or polygons exists or is planned (`QueryResult` reads GeoJSON). Polygons
      would need ring-orientation grouping, so it's deferred until something needs it.
  - The direction-flagged `convert_geometry` was dropped. The two directions take and return
    different types, `from_esri` covers one type against six, and the rename churned a call site
    and every test for no gain. `convert_sr` keeps its flag (D17).
  - `query_geometry_params(geom, sr) -> dict` composes `{geometry, geometryType, inSR}`.
  - "Query JSON" is not a separate ESRI format: it is a geometry object plus companion params.

## Bullets

### 2.0 Discovery (no code)

A read-only script `C:\Users\nestj1\geocode-captures\capture_query.py` writes to
`geocode-captures\query\`. It runs against public City of Boulder point, line and polygon layers
(FeatureServer and MapServer) picked from `gis.bouldercolorado.gov`, using constructed geometries
whose expected answers are known.

It also runs against the **hosted ArcGIS Online** layer
`https://services.arcgis.com/ePKBjXrBZ2vEEgWd/arcgis/rest/services/Facilities_Tax_Revenue_Estimates/FeatureServer`,
to compare hosted (AGOL) with non-hosted (Enterprise) behavior. That covers:
- `relationParam`: ESRI says it is "not supported on ArcGIS Enterprise hosted feature services".
  Check whether AGOL-hosted supports it, and whether City Enterprise (non-hosted) does.
- `supportedSpatialRelationships`, which hosted services are likelier to advertise.
- The omitted-`units` default (documented as Meter on AGOL and Foot on Enterprise).

It captures, per server:
1. Every REST `spatialRel` × query class (point, multipoint, line, polygon) × layer class, recording
   error, empty or hits. This settles the within/contains direction, the crosses ⚠ conflict, and
   error vs empty.
2. Whether each layer has the `advancedQueryCapabilities.supportsQueryWithDistance` and
   `supportedSpatialRelationships` keys.
3. `distance` with and without `units`.
4. JSON `inSR` (`{"wkid"}`, `{"wkt"}`) acceptance, and WKT `outSR` with `f=geojson` (⚠ unverified
   if no WKT-only layer is public).
5. A geometry filter on a table.
6. `esriSpatialRelRelation` with a valid `relationParam` (e.g. `T********`, intersects-equivalent)
   and without one, on each server. The result decides whether `relation` is kept, gated by
   server type, or dropped from `SpatialRel`.

The results go in a new "Query geometry" section of geocode-plan.md §3. The details of 2.6–2.8 are
adjusted to them before any code is written.

**Done 2026-11-30.** The results are in geocode-plan.md §3 "Query geometry", and they drove
D21–D24 and the amendments to D16, D17 and D19.
- The layers used were City FS (SAMPSPublic/0, CurbsideTypology/0, BoulderHexagons/5, table
  SAMPSPublic/3), City MS (RegionalTrails/0 and /1, Schools/1) and AGOL Facilities_Tax_Revenue_Estimates/0.
- WKT `outSR` was tested by passing a WKT form of 2876, since no WKT-only layer is public.

### 2.1 ~~Refactor `geometry_to_esri` → `convert_geometry`~~ (dropped 2026-11-30)

Dropped under revised D20. It was implemented, reviewed and reverted, and never committed.

### 2.2 `convert_sr` (D17) in `serializers/_geometry.py` ✅

- **Tests:** `TestConvertSr`, parametrized by direction.
  - to_esri: int, `"2876"`, `" 2876 "`, WKT. Raises for bool, `""`, whitespace, float, None.
  - from_esri: the City, BRETSA (102653/2231 → 2231), wkid-only, TRANSPORTATION WKT-only,
    `wkt2`-only (the City MS echo), `{}` and None shapes.
  - An unknown direction raises `KeyError`.

### 2.3 `geometry_to_esri` `sr=` + `geometry_from_esri` + `esri_geometry_type` + `query_geometry_params` (D20) ✅

- `geometry_to_esri` gains `sr=`. The new `geometry_from_esri` handles points only.
- `sr_param(sr) -> str` (D17) lands here with its first caller, `query_geometry_params`. It is
  reused by the dict/str geometry path (2.6).
- `esri_geometry_type(geom)` maps shapely types to `esriGeometry*`, and raises for unsupported
  types.
- `query_geometry_params(geom, sr)` raises for empty geometry.
- **Tests:** an `sr` embedding case, `TestGeometryFromEsri` (2D, Z, absent, NaN strings,
  non-point shape raises), `TestEsriGeometryType`, `TestSrParam`, and `TestQueryGeometryParams` (wkid and WKT
  `sr`).

### 2.4 `BaseService.crs()` fix (D18) ✅

- `crs() -> int | str | None` via `convert_sr(..., direction="from_esri")`. The 3857 fallback is
  dropped (D24): an undeclared SR returns None.
- `convert_sr` gains `@overload`s keyed on `direction` (`from_esri` → `int | str | None`,
  `to_esri` → `dict`), reversing 2.2's no-overloads note: the union return failed Pylance at
  every caller.
- `_build_params` is unchanged (`str(out_sr)`): `outSR` is always a WKID, so `sr_param`'s WKT
  form is never needed there.
- `out_sr` becomes `int | str | None` on `query`/`execute`.
- `QueryResult.crs` stays `int | None`: D23 means a geometry query never reports WKT, and a
  numeric-string `out_sr` is normalized to its int.
- D23 is applied in `QueryOperation.execute`:
  - when `return_geometry` is True, `out_sr` is None and `crs()` is not an int (WKT or None),
    `outSR=4326` is sent and `crs=4326`;
  - an explicit str `out_sr` that isn't numeric, with `return_geometry` True, raises
    `InvalidParameterError`.
  - A WKT `out_sr` with `return_geometry=False` is unreachable, because `crs` is None then.
- **Tests:**
  - `tests/services/test_base.py`: `crs()` with latestWkid, wkid-only, differing wkid/latestWkid,
    WKT-only, and missing (None; replaces the existing `crs_defaults_to_3857` case).
  - `tests/operations/test_query.py`:
    - a WKT or undeclared layer CRS gives `outSR="4326"` and `QueryResult.crs == 4326`;
    - an explicit WKT `out_sr` raises;
    - a numeric-string `out_sr` gives `outSR="2876"`.
  - The existing `outSR` test stays unchanged.

### 2.5 Layer accessors (`services/layers/base.py`) ✅

- `geometry_type() -> str | None`.
- `supports_query_with_distance() -> bool`.
- `supported_spatial_relationships() -> set[str] | None`. None means not advertised (pre-10.9.1).
- Pattern: the `supports_query_attachments*` methods.
- Keys confirmed by 2.0:
  - `supportedSpatialRelationships` is **top-level** in layer metadata (absent on tables);
  - `supportsQueryWithDistance` is in `advancedQueryCapabilities`.
- **Tests:** parametrized present/absent cases.

### 2.6 `geometry` / `in_sr` / `spatial_rel` on `query` ✅

- `BaseLayer.query` and `QueryOperation.execute` gain `geometry: BaseGeometry | str | dict |
  None`, `in_sr: int | str | None` and `spatial_rel: SpatialRel | None`, all defaulting to None.
- `BaseLayer.query` raises `LayerCapabilityError` when `supported_spatial_relationships()` is
  advertised and lacks the mapped rel.
- **As built (2026-12-01):** the planned `_geometry_params` was split by concern.
  `_normalize_geometry_params` parses a str (ESRI JSON, else simple syntax `x,y` → point and
  `xmin,ymin,xmax,ymax` → envelope) and never raises; `_validate_geometry_params` raises every
  error; `_build_params` serializes. `query_geometry_params` was inlined into `_build_params`
  (its only caller), and `esri_geometry_type` now also infers a dict's type from its keys. Dict
  and str geometries are validated (moved in from Out of scope), so the table below changed:
  - `dict` / parsed `str`: must match exactly one ESRI JSON shape with numeric or non-empty
    coordinates; sent as `json.dumps`. An unparsed str raises.
  - A dict may carry an embedded `spatialReference` or take `in_sr`, not both.
  - A `geometryType` kwarg must equal the inferred type (a mismatch raises), rather than
    conflicting with any shapely geometry.
  - Shapely also raises when empty.
  - `ESRI_SPATIAL_RELS` is a module constant in `operations/query.py`, not local (D16), since
    `BaseLayer.query` reads it for the capability check, which runs only for a known name.
- Originally planned table:

| Input | Result |
|---|---|
| no geometry but `in_sr`/`spatial_rel` | `InvalidParameterError` |
| geometry on a layer with no `geometry_type()` | `InvalidParameterError` (2.0: tables silently ignore the filter) |
| shapely without `in_sr` | `InvalidParameterError` (SR rule) |
| shapely + `in_sr` | `query_geometry_params(geometry, in_sr)` |
| `dict` / `str` | `json.dumps` / unchanged; optional `in_sr` → `sr_param` |
| `spatial_rel` | validated, mapped → `spatialRel`; `relation` without a `relationParam` kwarg raises; the `spatial_rel` docstring carries the D21 limits |
| named + its ESRI kwarg (`in_sr`/`inSR`, `spatial_rel`/`spatialRel`, shapely/`geometryType`) | `InvalidParameterError` naming both |

- **Tests:**
  - A `TestGeometryParams` row per table row, plus backcompat: a str `geometry` with ESRI kwargs
    passes through unchanged.
  - Add `geometryType`/`inSR` to `test_count_request_keeps_param_when_it_affects_matching`.
  - Update the `assert_called_once_with` tests in `tests/services/layers/test_base.py`
    (~302–341; there were three, not two).
  - Add a capability-check test.

### 2.7 Buffering: `distance` / `units` (D16) ✅

- `BaseLayer.query` raises `LayerCapabilityError` when `distance` is given and
  `supports_query_with_distance()` is False.
- The operation validates `distance > 0` and that it is paired with geometry and `units`, then maps
  `units` to `esriSRUnit_*`. Per 2.0, a negative distance errors everywhere, and `0` is a DBMS
  error on City MS.
- Both stay in the count request.
- **As built (2026-12-01):** `ESRI_DISTANCE_UNITS` is a module constant beside
  `ESRI_SPATIAL_RELS` for consistency (D16 said local). `distance`/`units` are keyword-only
  after `kwargs` on `_validate_geometry_params`, so the 2.6 test call sites are unchanged.
- **Tests:** the validation rows, the capability check, and the count-request keys.

### 2.8 `spatial_rel` × shape-class validation (D19) ✅

- A private `QueryOperation._validate_spatial_rel(rel, query_class, layer_class)`.
  - The query class comes from the shapely type, and becomes polygon when `distance` is given.
  - The layer class comes from `geometry_type()`.
  - The function-local rule table follows. Dimensions are point = multipoint = 0, line = 1 and
    polygon = 2. "Q" is the query class and "L" the layer class.

    | Rel | Allowed |
    |---|---|
    | intersects, envelope_intersects, index_intersects, disjoint, relation | all |
    | touches | not both 0-dim (two point-sets have no boundary; ESRI names point/point) |
    | overlaps | Q = L for multipoint, line, polygon |
    | crosses | line/line, line↔polygon, multipoint↔line, multipoint↔polygon |
    | within | dim(Q) ≤ dim(L) |
    | contains | dim(Q) ≥ dim(L) |
- Only shapely geometries are checked; str/dict pass through.
- A mismatch raises `InvalidParameterError`, naming the rel and both classes.
- **Tests:** one parametrized test over the full rel × query × layer matrix (ids like
  `overlaps-line-polygon`), plus the buffered-point case.
- **As built (2026-12-01):** `_validate_spatial_rel(spatial_rel, query_type, layer_type)` takes
  `esriGeometry*` types and maps them to shape classes itself. Dict and str geometries are
  checked as well as shapely. A layer type with no shape class (multipatch) is skipped. The raw
  `spatialRel` kwarg stays unchecked. A preceding commit makes an ESRI name passed to
  `spatial_rel`/`units` raise with the simple-name hint, so the rule table only sees simple names.

## Critical files

- `src/archibald/serializers/_geometry.py`
- `src/archibald/serializers/_features.py`
- `src/archibald/services/base.py`
- `src/archibald/services/layers/base.py`
- `src/archibald/operations/query.py`
- `src/archibald/models/_literals.py`
- `src/archibald/models/query_result.py`
- Tests: `tests/serializers/test_geometry.py`, `tests/services/test_base.py`,
  `tests/services/layers/test_base.py`, `tests/operations/test_query.py`.
- Reuse the existing fixtures (`query_op`, `mock_layer`, `base_layer`) and helpers
  (`make_paging_side_effect`, `get_count_request_params`). New metadata builders go in
  `tests/helpers.py`.

## Out of scope

- GeoSeries/GeoDataFrame as `geometry`.
- ~~Parsing str/dict geometry for rel validation.~~ Brought into 2.6: str and dict geometries
  are parsed and validated, and their inferred type is available to 2.8.
- `from_esri` for non-point types.
- Response-mode kwargs in `query()` (`returnCountOnly`, `returnIdsOnly`, `outStatistics`, …):
  issue [#10](https://github.com/cityofboulder/archibald/issues/10), on its own fix branch.
- Exports and docs (7.1/7.2).
- CHANGELOG entries: `Changed` (query params, `crs()` type) and `Fixed` (`crs()` WKT/wkid, and the
  dropped 3857 fallback called out explicitly per D24) are queued in
  7.3, or written as per-phase `docs(changelog)` commits.

## Verification

1. Run `uv run pytest` after every bullet. The suite stays green, and only the listed existing tests
   are edited.
2. After 2.8, a scratchpad smoke script runs against the 2.0 layers and checks that:
   - `in_sr=2876`, `"2876"` and the WKT form give equal counts;
   - the count for a buffered point (50 m) is at least the unbuffered count;
   - an invalid rel raises before any request is sent;
   - the within/contains direction matches 2.0;
   - `disjoint` raises `LayerCapabilityError` on City Enterprise and runs on AGOL (as run: a 400
     on AGOL, which honors it only for counts; see D22);
   - `relation` with `T********` matches the intersects count on City FS.
3. Mark the bullets done in both plan files, log them in §10, and merge into `next-minor` directly
   when told.
