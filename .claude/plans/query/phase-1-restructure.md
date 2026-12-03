# Query Phase 1 (restructure): detailed plan, rev 1

> **For future chats:** this is the detailed plan for Phase 1 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 0 is done. Phase 1 (`feat/query-restructure`, branched off `feat/query`) reshapes
`QueryOperation` into the §4 layout without changing public behavior, so Phases 2–3 can add a
mode operation as one small file each.

- **Public behavior holds:** same params sent, same results, same exception types and messages.
  The one allowed difference is which error wins when a call is invalid in two ways (see
  "Error precedence" below).
- **Operations are internal (Q17):** `QueryOperation.execute()`'s signature changes in 1.4 with
  no wrapper.
- **`relationParam` stays a legacy kwarg** in this phase. It becomes the named
  `relation_param` / `QueryFilter` field in 2.3 (Q8). Until then its checks live with the other
  legacy-extra checks on `QueryOperation`.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`refactor(query): ...`, then `test(query): ...`).

## Bullet order change from the overview

The overview put `filter_params` in 1.2, but it serializes a `QueryFilter`, which doesn't exist
until 1.3. This plan moves it:
- **1.2** moves pure code only: the ESRI name tables, `feature_params`, and the date-literal
  scanner.
- **1.3** adds `QueryFilter` **and** `filter_params(query_filter)`, and wires both into
  `QueryOperation` (whose `execute` signature doesn't change yet).

Every bullet leaves the code coherent: no dead code, no duplicate validation.

## Current state (`feat/query` @ `e96665f`)

`src/archibald/operations/query.py` (784 lines) holds the following:
- `ESRI_DISTANCE_UNITS` and `ESRI_SPATIAL_RELS`. `ESRI_SPATIAL_RELS` is also imported by
  `services/layers/base.py`.
- `QueryOperation.execute(where, out_fields, return_geometry, out_sr, geometry, in_sr,
  spatial_rel, distance, units, **kwargs)`.
- Normalizers: `_normalize_out_fields`, `_normalize_geometry_params`.
- Validators:
  - `_validate_fields` and `_resolve_out_sr`;
  - `_validate_geometry_params`, which mixes metadata-free checks, layer-metadata checks and
    `kwargs` cross-checks;
  - `_validate_spatial_rel`, which is pure;
  - `_validate_date_literals` → `_validate_esri_*_fields` ×4 → `_scan_where_for_literals` →
    `_validate_literal`.
- `_build_params`: merges kwargs, then the core keys, the geometry filter keys, the int cast of
  the window keys, the `orderByFields` default, and `f=geojson`.
- `_fetch_remaining_pages`: the count request uses the `not_for_count` denylist, then fetches the
  pages in parallel.

Tests:
- `tests/operations/test_query.py` (1248 lines): `TestNormalizeOutFields`, `TestValidateFields`,
  `TestNormalizeGeometryParams`, `TestValidateGeometryParams`, `TestValidateSpatialRel`,
  `TestValidateDateLiterals`, `TestBuildParams`, `TestFetchRemainingPages`, `TestExecute`.
- `tests/services/layers/test_base.py::TestQuery`: delegation and capability tests, which assert
  `execute`'s kwargs.
- Fixtures: `mock_layer` (an autospec of `FeatureLayer`) and `query_op` in `tests/conftest.py`;
  `make_first_page` in `tests/helpers.py`.

## 1.1 `operations/query.py` → package `operations/query/`

**Code**
- `git mv src/archibald/operations/query.py src/archibald/operations/query/query.py`, so
  history follows the file.
- New `operations/query/__init__.py` re-exports `QueryOperation`, `ESRI_SPATIAL_RELS` and
  `ESRI_DISTANCE_UNITS`. `archibald.operations.query` keeps working as an import path;
  `services/layers/base.py` and `operations/__init__.py` are unchanged.
- Module docstring for `query.py`: "QueryOperation: feature queries ...".
- **Naming:** the module is `query.py`, not `features.py`, to keep the file ↔ layer-method
  convention (`query()` → `query.py`, `count()` → `count.py`, ...). The import path becomes
  `archibald.operations.query.query`; the package re-export keeps `archibald.operations.query`
  working.

**Tests**
- `git mv tests/operations/test_query.py tests/operations/query/test_query.py`. Add
  `tests/operations/query/__init__.py`.
- Imports stay `from archibald.operations.query import ...`, so no assertion changes.

**Done when:** `uv run pytest` passes with the same test count.

## 1.2 `serializers/_query.py`; date-literal scanner → `serializers/_date_literals.py`

**Code**
- **`serializers/_query.py`** (new):
  - `ESRI_DISTANCE_UNITS` and `ESRI_SPATIAL_RELS` move here.
  - `operations/query/__init__.py` stops re-exporting them.
  - `services/layers/base.py` imports `ESRI_SPATIAL_RELS` from `archibald.serializers._query`.
  - `feature_params(out_fields: str, return_geometry: bool, out_sr: int | None) -> dict` is
    pure. It returns `outFields`, `returnGeometry` (`"true"`/`"false"`), `outSR` (as a str, only
    when not None) and `f="geojson"` (only when `return_geometry`).
  - `QueryOperation._build_params` calls it, merged **after** kwargs, so a caller's `f=` still
    can't suppress geojson. Merge order and the `orderByFields` default are otherwise as today.
- **`serializers/_date_literals.py`** gains
  `validate_date_literals(where: str, fields: FieldsResult) -> None`:
  - The body of `_scan_where_for_literals` and `_validate_literal` moves in as private module
    functions (`_scan_where`, `_validate_literal`).
  - The four `_validate_esri_*_fields` one-liners collapse into a loop over
    `ESRI_DATE_TYPE_KEYWORDS`' keys. They only forwarded the type name.
  - `QueryOperation._validate_date_literals` is deleted. `execute` calls
    `validate_date_literals(where, await self._layer.fields())`. (In 1.4 this moves into
    `_validate_filter`.)
  - The serializer raises `InvalidParameterError`, as `convert_sr` already does.

**Tests**
- `TestValidateDateLiterals` → `tests/serializers/test_date_literals.py::TestValidateDateLiterals`.
  - It calls `validate_date_literals(where, fields_result)` with the existing `fields_result`
    fixture.
  - The three per-type tests that overrode `mock_layer.fields` pass their one-field
    `FieldsResult` directly. If that inline setup counts as setup logic under the fixture rule,
    it becomes a parametrized `date_typed_fields` case instead; decide at review.
- `TestBuildParams`: the pure key-shape cases → `tests/serializers/test_query.py::TestFeatureParams`.
  These are the core keys, geojson on/off, the `f=` override, and `outSR` stringified or omitted.
  The `orderByFields` default/override, extra-kwargs merge and window int-cast cases stay in
  `tests/operations/query/test_query.py`.

## 1.3 `QueryFilter` + `filter_params`, wired into `QueryOperation`

**Code**
- **`operations/query/_filter.py`**, `@dataclass(frozen=True) class QueryFilter`. Fields:
  `where="1=1"`, `geometry`, `in_sr`, `spatial_rel`, `distance`, `units`. There's no
  `relation_param` yet (2.3).
  - `geometry` is annotated `BaseGeometry | dict | str | None`. After `__post_init__` it is never
    a str. The parse uses `object.__setattr__`.
  - `__post_init__` runs today's metadata-free checks **in today's order**, minus the kwargs
    checks:
    1. Simple-name hint for an ESRI-named `spatial_rel` / `units`. This runs before the geometry
       check, as the `hint_before_missing_geometry` test pins.
    2. `in_sr` / `spatial_rel` / `distance` / `units` without a geometry → "require a geometry".
    3. `distance`/`units` pairing; `distance` is a non-bool number > 0; `units` is a known literal.
    4. `in_sr` parses via `convert_sr`.
    5. str geometry: parse it (today's `_normalize_geometry_params`), else raise "must be ESRI JSON
       or simple syntax".
    6. Type check (shapely or dict).
    7. `esri_geometry_type(geometry)`, which raises for an invalid dict.
    8. Shapely needs `in_sr` and must not be empty; a dict can't have both an embedded SR and
       `in_sr`.
    9. `spatial_rel` is a known literal.
  - Not exported from `archibald.operations` (Q3). `operations/query/__init__.py` re-exports it
    for internal imports.
- **`serializers/_query.py`** gains `filter_params(query_filter: QueryFilter) -> dict`.
  - It is pure and moved from `_build_params`.
  - Keys appear only for values that are set: `where`, `geometry` (JSON; shapely converted with
    `in_sr` embedded), `geometryType`, `inSR`, `spatialRel` (ESRI name), and `distance` + `units`
    (ESRI name).
  - The `QueryFilter` import is `TYPE_CHECKING`-only, so serializers don't import operations at
    runtime.
- **`QueryOperation`** (the `execute` signature is unchanged):
  - `execute` builds `QueryFilter(where, geometry, in_sr, spatial_rel, distance, units)` first.
  - `_validate_geometry_params` splits into:
    - `_validate_filter(query_filter)`, async, using metadata: date literals (moved here from
      `execute` in 1.3 rather than 1.4); the layer has no geometry; the `spatial_rel` ×
      shape-class check via `_validate_spatial_rel`, with a buffered query treated as a polygon.
    - `_validate_extra(query_filter, extra)`, sync, covering the legacy kwargs:
      - a named param duplicated by its ESRI kwarg (`inSR`, `spatialRel`, `distance`, `units`);
      - a `geometryType` kwarg disagreeing with the geometry;
      - `relationParam` given without `relation` (named or as the raw `spatialRel` kwarg);
      - `relation` given without `relationParam`;
      - a `relationParam` that isn't a DE-9IM pattern.
  - `_normalize_geometry_params` is deleted (it moved into `QueryFilter` as `_parse_geometry`).
  - `QueryFilter.geometry_type` property (None without a geometry), shared by `_validate_extra`,
    `_validate_filter` and `filter_params`.
  - `_normalize_out_fields` + `_validate_fields` merge into `_resolve_out_fields(out_fields) -> str`
    (resolve convention, query-plan.md §1). Their tests merge into `TestResolveOutFields`.
  - `_build_params(query_filter, out_fields, return_geometry, out_sr, extra)` merges
    `{**extra, **filter_params(qf), **feature_params(...)}`, then casts the window keys and adds
    the `orderByFields` default.

**Tests**
- New `tests/operations/query/test_filter.py`: `TestQueryFilter`, with no mocks.
  - It gets `TestNormalizeGeometryParams`' cases, checked through `QueryFilter(...).geometry`.
  - It gets the metadata-free pass/raise cases of `TestValidateGeometryParams`: geometry, buffer,
    simple-name hints. Ids and `match` strings are unchanged.
- `TestValidateGeometryParams` in `tests/operations/query/test_query.py` keeps only the following:
  - `_validate_filter` cases: no geometry on the layer; can never match ×3; buffered point
    overlaps a polygon layer.
  - `_validate_extra` cases: kwarg conflicts, `geometryType` mismatch, the three `relationParam`
    groups, and the raw `spatialRel` kwarg with `relationParam`.
- `TestBuildParams`' filter-key cases → `tests/serializers/test_query.py::TestFilterParams`. These
  are shapely/dict geometry with an SR, keys omitted with no geometry, ESRI `spatialRel` names and
  ESRI units.
- Case reassignment (see "Error precedence"): `in_sr_and_in_sr_kwarg` gains a geometry, so it
  isolates the conflict check. The other kwarg-conflict cases already have one.

## 1.4 `BaseQueryOperation`; new `execute` signature; the layer builds the filter

**Code**
- **`operations/query/base.py`**, `class BaseQueryOperation`:
  - `__init__(layer)` sets `self._layer` and `self._endpoint`.
  - Private methods:
    - `_resolve_filter(query_filter)` → `await self._validate_filter(qf)`, then
      `filter_params(qf)`.
    - `_post(params) -> dict` → `(await self._layer._client.post(endpoint=..., data=params)).json()`.
    - `_validate_filter(query_filter)`: date literals (moved from `execute`), the layer has no
      geometry, and the shape-class check.
    - `_validate_spatial_rel`, which moves here unchanged.
- **`QueryOperation(BaseQueryOperation)`**:
  - `execute(query_filter, *, out_fields=None, return_geometry=True, out_sr=None, extra=None)`
    per Q17, with `extra` defaulting to `{}`.
  - The steps are:
    1. `_resolve_out_fields`.
    2. `_validate_extra`.
    3. Resolve `crs`.
    4. `_build_params`, which now calls `await self._resolve_filter(qf)`.
    5. Post the first page and fetch the rest.
  - `_resolve_out_sr` and `_resolve_out_fields` stay here. They are
    feature-only for now; `extent()` and `distinct()` may share them via `serializers/_query.py`
    helpers later (Q13).
- **`BaseLayer.query`** (signature and public behavior unchanged):
  1. `supports_query` check.
  2. Build `QueryFilter(where=..., geometry=..., ...)`.
  3. `await self._check_filter_capabilities(query_filter)`.
  4. `self._query_op.execute(query_filter, out_fields=..., return_geometry=..., out_sr=...,
     extra=kwargs)`.
- **`BaseLayer._check_filter_capabilities(query_filter)`** (private, async):
  - Advertised `supportedSpatialRelationships`: the guard becomes `spatial_rel is not None`,
    because `QueryFilter` has already rejected ESRI names and unknown names.
  - `supports_query_with_distance`.
  - `count()` / `ids()` / `extent()` reuse it in Phases 2–3.

**Tests**
- New `tests/operations/query/test_base.py`:
  - `TestValidateFilter`: the `_validate_filter` cases moved from `tests/operations/query/test_query.py`, plus the
    date-literal call (one case: the bad literal raises before any post).
  - `TestValidateSpatialRel`, moved unchanged.
  - `TestPost`: posts to `<layer>/query` and returns the JSON.
  - New fixture in conftest: `base_query_op(mock_layer)`.
- `tests/operations/query/test_query.py::TestExecute`: calls become `query_op.execute(QueryFilter(...), out_fields=...)`.
  The assertions are unchanged.
- `tests/services/layers/test_base.py::TestQuery`:
  - The `assert_called_once_with` expectations become
    `(QueryFilter(...), out_fields=..., return_geometry=..., out_sr=..., extra={...})`.
    `QueryFilter` equality is dataclass equality, and shapely `Point` equality holds for the same
    object.
  - `unknown_name_left_to_op` changes. `"near"` now raises `InvalidParameterError("Invalid
    spatial_rel: near")` in the layer before `execute`, so the case moves to a raise test. It is
    the same public error as before.
  - New: `_check_filter_capabilities` is skipped when `spatial_rel`/`distance` are None (today's
    two "skips ... check" tests, retargeted).

## 1.5 Pagination → `operations/query/_pagination.py`

**Code**
- `count_params(params: dict) -> dict` is pure. It returns `params` minus the `not_for_count`
  denylist (which moves as a module constant `_NOT_FOR_COUNT`), plus `returnCountOnly="true"` and
  `f="json"`. Q7: the denylist exists for the legacy `extra` path only.
- `async fetch_pages(op: BaseQueryOperation, params: dict) -> list[dict]`:
  - Makes the first request via `op._post`.
  - Applies today's `_fetch_remaining_pages` window logic: the `exceededTransferLimit` check (top
    level or geojson `properties`), page sizing from the first page capped at `max_record_count`,
    the window from `resultOffset`/`resultRecordCount`, and a parallel `anyio` task group with
    order preserved.
  - Returns all features.
- `QueryOperation.execute` replaces the first post plus `_fetch_remaining_pages` with
  `await fetch_pages(self, params)`. `_fetch_remaining_pages` is deleted.

**Tests**
- `TestFetchRemainingPages` → `tests/operations/query/test_pagination.py::TestFetchPages`.
  - The inputs and expected OIDs are unchanged. The first-page response now comes through the
    mocked `client.post` (first call) rather than being passed in.
  - Check that `make_first_page` still serves the existing callers.
- The denylist cases → `TestCountParams`: pure and parametrized over the keys.
- `TestExecute`'s multi-page test patches the use site,
  `archibald.operations.query.query.fetch_pages`.

## 1.6 Docstring consistency pass (added 2026-12-03)

Reformat the docstrings in the code Phase 1 touched for consistency. Above all, `Raises:` lists
one line item per error condition, even when the exception type repeats, rather than a
paragraph of "If A; B; or C" clauses. Docstrings only, with no code changes.

## 1.7 CHANGELOG

Expected to be empty: the operations are internal (Q17), and public behavior holds. Confirm at
review. If the error-precedence change is judged user-visible, it gets one `Changed` line.

## Error precedence (the only behavior difference)

Validation now runs in stages:
1. `QueryFilter` construction, in the layer;
2. the capability checks;
3. `_validate_extra`;
4. metadata validation (`_validate_filter`).

Today all of these are interleaved in one method. So a call that is invalid **in two ways** may
report a different one of its errors. The type is always `InvalidParameterError` or
`LayerCapabilityError` as before. Known cases:

| Call | Today | After |
|---|---|---|
| `in_sr=2876, inSR="2876"`, no geometry | "either in_sr or the inSR kwarg" | "require a geometry" |
| unparsable str geometry on a table layer | "has no geometry" | "must be ESRI JSON or simple syntax" |
| invalid filter value on a layer without the matching capability | `LayerCapabilityError` | `InvalidParameterError` |
| bad `out_sr` plus a filter that fails the metadata checks (e.g. geometry on a table) | metadata error ("has no geometry") | "must be a WKID" (the metadata checks now run in `_build_params`, after `out_sr` is resolved) |

I recommend accepting these. No one depends on which of two errors wins. Validating the input
before checking capabilities is the more useful order. The tests that pinned the old order get a
geometry (or a valid value) added so each case isolates one check.

## Files touched

```
src/archibald/operations/query/__init__.py      (new)
src/archibald/operations/query/query.py      (moved from operations/query.py)
src/archibald/operations/query/base.py          (new, 1.4)
src/archibald/operations/query/_filter.py       (new, 1.3)
src/archibald/operations/query/_pagination.py   (new, 1.5)
src/archibald/serializers/_query.py             (new, 1.2/1.3)
src/archibald/serializers/_date_literals.py     (1.2)
src/archibald/services/layers/base.py           (1.2 import, 1.4 filter + capabilities)
tests/operations/query/__init__.py              (new)
tests/operations/query/test_query.py         (moved from tests/operations/test_query.py)
tests/operations/query/test_filter.py           (new, 1.3)
tests/operations/query/test_base.py             (new, 1.4)
tests/operations/query/test_pagination.py       (new, 1.5)
tests/serializers/test_query.py                 (new, 1.2/1.3)
tests/serializers/test_date_literals.py         (1.2)
tests/services/layers/test_base.py              (1.4)
tests/conftest.py                               (1.4: base_query_op)
```

## Risks

- **Mock pile-up in `tests/operations/query/test_query.py`:** after 1.5, `TestExecute` still needs `mock_layer` plus
  `client.post`. If any test needs more than one patch beyond those, flag it rather than stacking
  mocks.
- **Shapely equality in the layer delegation tests:** `QueryFilter.__eq__` compares geometries with
  shapely's `==`, which is exact-coordinate equality. The tests pass the same object, so this is
  fine. Don't build a fresh equal-looking geometry in the expectation.
- **Frozen dataclass with a dict field:** `hash(QueryFilter)` raises `TypeError` for a dict
  geometry. Nothing hashes filters now. Revisit only if filters get used as cache keys.
