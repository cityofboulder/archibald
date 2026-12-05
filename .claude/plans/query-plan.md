# Plan: Query response modes (`count`, `ids`, `extent`, `statistics`, `distinct`)

> **For future chats:** this is the source of truth for the query-modes feature. Read §1
> (workflow), find the first unchecked bullet in §7, and follow the decision log (§6). Update
> checkboxes and the progress log (§10) as work lands. Each phase's detailed plan lives in
> `.claude/plans/query/phase-N-<slug>.md` (written when the phase starts); this file holds only
> the overview, decisions, one line per bullet, and the progress log.

## 1. Workflow and conventions

- **Bullet lifecycle:** code → user review → tests → user review → commit only when told. One
  bullet at a time.
- **Commits:** atomic (`feat(...)`, `refactor(...)`, `test(...)`, `docs(...)`), never combined.
- **Branching (trunk model, Q14):**
  - `feat/query` is the feature trunk, cut from local `next-minor` at `fd774e5` (2026-12-02).
  - Each phase gets `feat/query-<slug>`, branched off `feat/query` and merged back into it
    when the phase is done. No PRs into the trunk.
    - Use a hyphen, never a slash. Git can't hold both `feat/query` and `feat/query/<x>`.
  - `feat/query` merges into `next-minor` only when the whole feature is done (8.6). PRs are
    only for `next-minor` → `main`.
  - Fixes that land on `main` (e.g. the #10 guard patch) reach the trunk through
    `main` → `next-minor` → `feat/query`. Merge `next-minor` into the trunk whenever it moves.
- **Tests:** `uv run pytest`. Fixtures go in `tests/conftest.py`, builders in `tests/helpers.py`,
  parametrized with `ids=`. Tests mirror the source layout (`tests/operations/query/...` once
  Phase 1 makes `operations/query/` a package).
- **Class layout:** `Properties` / `Public methods` / `Private methods` banners, each alphabetical.
  Layer classes split public methods into topic sections, with Capability checks just above
  Private methods (2026-12-05, user).
- **Models:** `@dataclass`. Closed value sets are `Literal`s in `models/_literals.py` when shared.
- **File ↔ method naming:** each mode module is named after the layer method it serves
  (`query()` → `operations/query/query.py`, `count()` → `count.py`, ...), never after the ESRI
  response mode (no `features.py`). Tests mirror it (`tests/operations/query/test_query.py`).
- **Resolve, don't split normalize/validate (2026-12-02):** split validation by *dependency*
  (values only → construction; layer metadata → operation; capabilities → layer method), not by
  normalize vs validate. Within a stage, one function parses an input to its canonical form and
  validates it. Naming: `_resolve_<thing>(raw) -> canonical` (raises if invalid) for one input;
  `_validate_<scope>(...) -> None` for cross-checks over already-canonical values; a separate
  `_parse_`/`_normalize_` helper only when it has its own caller or is best-effort and never raises
  (e.g. `QueryFilter._parse_geometry`). Applies to new and touched code; no sweep of old pairs.

## 2. Goal

Fix issue #10 by giving each `/query` response mode its own layer method, operation and result,
sharing one validated filter.

| Layer method | ESRI mode | Operation | Returns |
|---|---|---|---|
| `query()` | features | `QueryOperation` | `QueryResult` |
| `count()` | `returnCountOnly` | `QueryCountOperation` | `int` |
| `ids()` | `returnIdsOnly` | `QueryIdsOperation` | `list[int]` |
| `extent()` | `returnExtentOnly` | `QueryExtentOperation` | `ExtentResult` |
| `statistics()` | `outStatistics` | `QueryStatisticsOperation` | `StatisticsResult` |
| `distinct()` | `returnDistinctValues` | `QueryDistinctOperation` | `QueryResult` (Q10) |

Plus `query()` rejecting response-mode kwargs with a hint naming the method to use.

## 3. Background

**Issue #10** (filed 2026-11-30 during geocode 2.0). `query()` always builds a feature query:
- It injects `outFields`, `orderByFields=<OID> ASC`, and `f=geojson` when `return_geometry=True`.
- It reads only `features` from the response.

So response-mode kwargs either return an empty `QueryResult` (the count, IDs or extent is dropped)
or 400:
- An injected `orderByFields` breaks AGOL `returnExtentOnly` and Enterprise `outStatistics`.
- `f=geojson` is unsupported for `outStatistics` and for DISTINCT with geometry on Enterprise.

The issue has the full server matrix (Enterprise 11.5 feature and map services, an ArcGIS Online
hosted layer).

**The design problem behind it.** `QueryOperation.execute` combines three separate concerns:
1. **Filter**: which rows. `where`, geometry, `spatial_rel`, buffer, `relationParam`. Every mode
   shares it.
2. **Response mode**: what comes back. Each mode has its own params, `f`, and response shape.
3. **Fetch strategy**: one request, or offset pages fetched in parallel.

The `not_for_count` denylist in `_fetch_remaining_pages` already splits filter from output by
hand. The `apply_edits` family is not a direct model: `append`/`upsert`/`sync` vary the *input*
and share one result type, while query helpers vary the *output*.

**Release status (verified 2026-12-02).** `geometry`, `in_sr`, `spatial_rel`, `distance`, `units`
and the `relationParam` validation exist only on `next-minor`; `v1.3.0` has none of them. Their
signatures can still change without a deprecation. Released 1.x `query()` takes `where`,
`out_fields`, `return_geometry`, `out_sr`, `apply_coded_values` and open `**kwargs`. Those kwargs
are public, so raw `spatialRel=`, `geometry=`, `orderByFields=` and so on must keep working.

## 4. Architecture

Option 4 (one operation per mode) combined with option 3 (filter/mode split). The filter is
**composed** into every operation, never inherited.

```
layer.count(where=..., geometry=...)      services    capability checks (as today)
  QueryFilter(...)                        spec        normalize + validate without metadata (sync)
  _count_op.execute(query_filter)         operation
    _validate_filter(query_filter)                    validate against metadata (async)
    filter_params(query_filter)           serializer  pure → ESRI dict
    + {"returnCountOnly": "true"}                     mode params
    _post → ["count"]                                 parse
```

Each concern goes where its dependencies point:

| Step | Needs | Lives in |
|---|---|---|
| Normalize + metadata-free validation (str geometry → dict, distance > 0, distance/units pairing, simple names, DE-9IM pattern) | values only | `QueryFilter.__post_init__` |
| Metadata validation (table has no geometry, spatial_rel × shape class, date literals × field types) | layer metadata (async) | `BaseQueryOperation._validate_filter` |
| Serialization (simple → ESRI names, shapely → ESRI JSON) | validated values | `serializers/_query.py` (pure) |
| Capability checks (supports query / rel / distance / statistics ...) | layer metadata | public layer method |

Layout after Phase 1:

```
operations/query/
    __init__.py      # re-exports QueryOperation, QueryFilter and the mode operations
    base.py          # BaseQueryOperation: _validate_filter, _resolve_filter, _post
    _filter.py       # QueryFilter
    _pagination.py   # fetch_pages, count_params (legacy extras split, Q7)
    query.py         # QueryOperation (features; named after query(), not the mode)
    count.py  ids.py  extent.py  statistics.py  distinct.py   (Phases 2–3)
serializers/
    _query.py        # ESRI_SPATIAL_RELS, ESRI_DISTANCE_UNITS, filter_params, feature_params, ...
    _date_literals.py  # + the where-clause literal scanner moved out of QueryOperation
models/
    extent_result.py  statistics_result.py   (Phases 3–4)
```

Sketches (signatures are illustrative; bullets settle the details):

```python
@dataclass(frozen=True)
class QueryFilter:
    where: str = "1=1"
    geometry: BaseGeometry | dict | None = None
    in_sr: int | str | None = None
    spatial_rel: SpatialRel | None = None
    relation_param: str | None = None
    distance: float | None = None
    units: DistanceUnit | None = None

    def __post_init__(self) -> None: ...   # object.__setattr__ for the str-geometry parse


class BaseQueryOperation:
    def __init__(self, layer: BaseLayer) -> None: ...      # self._endpoint = ".../query"
    async def _resolve_filter(self, query_filter) -> dict:  # validate, then serialize
    async def _validate_filter(self, query_filter) -> None:
    async def _post(self, params: dict) -> dict:


class QueryCountOperation(BaseQueryOperation):
    async def execute(self, query_filter: QueryFilter) -> int:
        params = {**await self._resolve_filter(query_filter), "returnCountOnly": "true"}
        return (await self._post(params))["count"]


class QueryOperation(BaseQueryOperation):          # features
    async def execute(self, query_filter, *, out_fields, return_geometry, out_sr,
                      extra: dict) -> QueryResult:
        fields = await self._resolve_out_fields(out_fields)
        crs = await self._resolve_out_sr(out_sr) if return_geometry else None
        params = {**extra, **await self._resolve_filter(query_filter),
                  **feature_params(fields, return_geometry, crs)}
        params.setdefault("orderByFields", f"{await self._layer.objectid_field()} ASC")
        features = await fetch_pages(self, params, count_params(params))
        ...
```

Public layer methods take their main argument positionally (`where` for `query`/`count`/`ids`/
`extent`; `stats` for `statistics`; `fields` for `distinct`) and everything else keyword-only
after `*` (Q2). Filter params are written
out on every method, and the filter `Args` in each docstring point to `query()`.

## 5. ESRI notes

From #10, geocode 2.0 and Phase 0. Full captures and per-server details are in
`query/phase-0-discovery.md`.
- `returnCountOnly` returns `{"count": n}` with `f=json`. FS geojson returns `properties.count`;
  MS returns `{"count": n}` for both formats. Mode operations always send `f=json`.
- `returnIdsOnly` returns `{objectIdFieldName, objectIds}`. When nothing matches, `objectIds` is
  `null` on Enterprise and `[]` on AGOL. The ids come back unsorted on AGOL and on large sets.
  Never capped (930k ids, no `exceededTransferLimit`).
- `returnExtentOnly` returns `{extent}` (plus `count` when combined; that count **excludes
  null-geometry rows**). It 400s on AGOL when `orderByFields` is sent. With no match it returns
  `NaN` strings (Enterprise) or `null` (AGOL).
- `outStatistics` 400s with an injected `orderByFields` (Enterprise) and with `f=geojson`.
  - The `fields` array is always present. Names keep the casing sent. Types: count → Integer;
    min/max → the source type; avg/stddev/var → Double; sum → Integer for Enterprise integer
    sources.
  - With no match it returns one row of `0`/`null`. The group-by column's position differs by
    server.
  - **AGOL's HAVING parameter is `having`; it silently ignores `havingClause`.** Enterprise 11.5
    accepts both. Syntax is `COUNT(x) > n`; the documented `COUNT(x > n)` 400s.
  - **Enterprise ignores `resultOffset` on statistics**, so more
    than `maxRecordCount` groups means truncated results.
- `returnDistinctValues`: works without geometry. With geometry, Enterprise 400s and **AGOL
  silently returns non-distinct rows**. `orderByFields=<OID>` 400s everywhere. It pages with
  `resultOffset` when ordered by the distinct fields. With no match, `fields` can be missing.
- Enterprise 11.5 MapServer layers omit `objectIdField`, so `objectid_field()`'s `"OBJECTID"`
  fallback breaks `MapLayer.query()` on layers whose OID has another name (Phase 0, 0.3).
- AGOL honors `spatial_rel` `relation` and `disjoint` only with `returnCountOnly` (D21/D22 in
  geocode-plan.md). `count()` makes them usable there.

## 6. Decision log

| ID | Decision |
|----|----------|
| Q1 | **DECIDED 2026-12-02.** One operation class per `/query` response mode (`QueryOperation` for features, `Query<Mode>Operation` for the rest), each with its own `execute()`, all instantiated in `BaseLayer.__init__`. `BaseQueryOperation` provides helpers only; there's no template method, because the modes take different arguments. The filter is a composed `QueryFilter` value object and is never inherited. |
| Q2 | **DECIDED 2026-12-02, amended the same day.** Public methods spell out filter params explicitly. Each method's **main argument** (the one a reader expects first, required or not) is positional; **everything else is keyword-only after `*`**. `query(where, *, ...)`, `count(where, *, ...)`, `ids(where, *, ...)`, `extent(where, *, ...)`, `statistics(stats, *, where=..., ...)`, `distinct(fields, *, where=..., ...)`. `where` keeps its `"1=1"` default. Considered and rejected: keeping `return_geometry` / `apply_coded_values` positional. Keeping them alone would shift their released positions, so `query("1=1", ["A"], False)` would silently pass the field list as `return_geometry`. The only safe version keeps all five released params in their original order, which keeps positional boolean flags that are hard to read at call sites. No `Unpack[TypedDict]`. Filter `Args` in each docstring point to `query()`. New methods are keyword-only from the start. `query()` gets there through a deprecation (Q15). |
| Q3 | **DECIDED 2026-12-02.** Public layer methods build the `QueryFilter`. It is internal (not exported) until a caller needs to reuse a filter across modes. |
| Q4 | **DECIDED 2026-12-02.** Three steps (§4 table): `QueryFilter.__post_init__` for metadata-free normalization and validation; `BaseQueryOperation._validate_filter` for metadata-dependent validation; pure serialization in `serializers/_query.py`. The where-clause date-literal scanner moves to `serializers/_date_literals.py`, and the operation passes it the layer's date fields. Capability checks stay in layer methods. |
| Q5 | **DECIDED 2026-12-02.** New methods take **no** `**kwargs`. ESRI filter params that need exposing (`object_ids`, `time`, `gdbVersion`, `historicMoment`, `sqlFormat`) become named `QueryFilter` fields when there's a real need. `query()` keeps `**kwargs` for 1.x compatibility and passes them only to `QueryOperation` as `extra`. |
| Q6 | **DECIDED 2026-12-02.** `query()` raises `InvalidParameterError` on any response-mode key (`returnCountOnly`, `returnIdsOnly`, `returnExtentOnly`, `returnUniqueIdsOnly`, `outStatistics`, `groupByFieldsForStatistics`, `havingClause`, `having`, `returnDistinctValues`), naming the method to use. `having` was added 2026-12-02 (Phase 0: it's AGOL's name for HAVING); it means nothing to a feature query, so rejecting it is harmless. This is a fix (those calls return wrong results today); the CHANGELOG notes it. ~~The plain guard ships separately as a `fix/` patch on `main`; this version adds the hints.~~ **Amended 2026-12-03 (Phase 5 F1):** no `main` patch; the guard ships only with this feature, with hints. |
| Q7 | **DECIDED 2026-12-02.** Pagination moves to `operations/query/_pagination.py`. Its count request still strips output keys from the built params with a denylist (`count_params`), because `query()`'s legacy `extra` can carry filter-level keys (`spatialRel=`, `time=`) that the total has to respect. A denylist is the safe direction: a misclassified output key in a count is ignored by servers, while a misclassified filter key would give a silently wrong total. The denylist exists only for the legacy path and goes away if 2.0 closes `**kwargs`. |
| Q8 | **DECIDED 2026-12-02.** `relation_param` becomes a named param and `QueryFilter` field, replacing the `relationParam` kwarg rule from geocode D21. It's unreleased, so no deprecation. A raw `relationParam` kwarg to `query()` still passes through as a legacy extra. |
| Q9 | **DECIDED 2026-12-02.** `operations/query.py` becomes the package `operations/query/`. `QueryOperation` keeps its name and import path through re-exports (`archibald.operations` exports it; the top-level package does not). |
| Q10 | **DECIDED 2026-12-02 (count, ids, naming); PROPOSED (the rest).** `count` → `int`; `ids` → sorted `list[int]` (`null` → `[]`). Neither response carries a sidecar worth keeping (`objectIdFieldName` duplicates `objectid_field()`). If Phase 0 finds `exceededTransferLimit` on ids responses, `ids()` must page or raise, and this gets revisited. Result models keep the `*Result` convention. `extent` → `ExtentResult` (`models/extent_result.py`: `xmin, ymin, xmax, ymax, crs, count`, `to_shapely()`); it sends `returnCountOnly` with `returnExtentOnly`, so the count comes in the same request (⚠ Phase 0). `statistics` → `StatisticsResult` with `to_frame()` (Q16). `distinct` → `QueryResult` with `geojson=False`, using layer fields (distinct fields are layer fields). |
| Q11 | **PROPOSED.** `statistics(stats: dict[str, tuple[str, StatisticType] | Percentile], *, group_by=None, having=None, ...filter, apply_coded_values=False)`, keyed by output name like pandas named aggregation, with tuples in pandas order `(field, statistic)` (amended 2026-12-03, Phase 4 S1/S2/O2). `StatisticType` covers `count, sum, min, max, avg, stddev, var`, plus `PERCENTILE_CONT`/`_DISC` (added 2026-12-03; spec shape settled in Phase 4, S1–S3); spatial aggregates are out of scope (§9). Grouped statistics default `orderByFields` to the group-by fields (amended 2026-12-03, Phase 3 P2). `having=` is sent as **both** `having` and `havingClause` (decided 2026-12-02): AGOL honors only `having`, Enterprise 11.5 takes either, and older Enterprise may know only `havingClause`. |
| Q12 | **DECIDED 2026-12-02; amended 2026-12-04 (Phase 7).** ~~Capability accessors per mode (`supports_statistics`, `supports_distinct`, ...); revisit a parsed `QueryCapabilities` past about 8.~~ The threshold was passed (10). Capabilities are parsed frozen dataclasses: `QueryCapabilities` and `AttachmentCapabilities` (`BaseLayer.query_capabilities()` / `attachment_capabilities()`) and `EditCapabilities` (`FeatureLayer.edit_capabilities()`). The 8 unreleased `supports_*` accessors are removed. The 9 released ones are deprecated, to be removed in 2.0. New flags become fields, never new accessors. Details: `query/phase-7-capabilities.md` (K1–K11). |
| Q13 | **DECIDED 2026-12-02.** No `FeatureOutput` spec. Output params shared across modes (`out_sr` with extent, `out_fields` with distinct) use pure helpers in `serializers/_query.py`. Revisit if `distinct()` duplicates more than a couple of helpers. |
| Q14 | **DECIDED 2026-12-02.** Trunk branching (§1) for this and all future multi-phase features, geocode included (geocode D1 amended). |
| Q15 | **DECIDED 2026-12-02: option (c).** `query()` stays the only name; there's no `query_features()`. The options considered were (a) a `query_features()` alias, (b) renaming with `query()` deprecated, and (c) keeping `query()` and deprecating its legacy call styles. In 1.x, `query()` moves toward its 2.0 shape with `DeprecationWarning`s added in Phase 5; the deprecated forms are removed in 2.0: **(1)** passing the released params after `where` positionally (`out_fields`, `return_geometry`, `out_sr`, `apply_coded_values`) warns; `where` stays positional (Q2). They become keyword-only after `*`, with a small shim that maps legacy positional args to their names and warns. The unreleased params (`geometry` … `relation_param`) are keyword-only now, with no shim. **(2)** Raw `**kwargs` warn. The common ones get named replacements (`order_by`, `result_offset`, `result_record_count`; settle the final set at 5.2), and the warning names the replacement, or says the key goes away in 2.0. **(3)** Response-mode keys raise rather than warn (Q6), since they're broken today. **Amended 2026-12-03 (Phase 5 F2–F5):** the named set is `order_by` (validated `FIELD [ASC|DESC]`), `result_offset`, `result_record_count`. Only raw kwargs with a named replacement warn now; 2.0 removes `**kwargs` and adds named params for the long tail, which start warning in the 1.x minor that adds them. The positional shim is a decorator over a bare-`*` signature. |
| Q16 | **PROPOSED.** `StatisticsResult.fields` is a `FieldsResult`, so `to_frame(parse_dtypes=)` and `apply_coded_values` reuse `enforce_types` / `recode_domains`. Built by a pure serializer, `statistics_fields(response_fields, layer_fields, group_by) -> FieldsResult`, in `serializers/_query.py`. It starts from the `fields` array in the `f=json` response (Phase 0: present on every server type, with correct types per statistic) and merges group-by fields' `domain`s from the layer by name (Phase 0: the response carries none). Columns are matched by name, never by position. **No synthesis fallback** (dropped 2026-12-02: Phase 0 found `fields` on every server, and the proposed "sum → double" rule was wrong for Enterprise). |
| Q17 | **DECIDED 2026-12-02.** Operations are internal plumbing, even though `archibald.operations` exports them and past CHANGELOG entries name `QueryOperation.execute()`. Its signature changes freely to `execute(query_filter, *, ..., extra=)` in Phase 1, with no compatibility wrapper. The public API is the service and layer methods. |

## 7. Phases

Phase 0 and Phase 1 are independent. Phase 0 must finish before Phase 2 (the parsers depend on
response shapes) and before Phase 7 is scoped.

### Phase 0: Discovery (no branch; scripts in `C:\Users\nestj1\query-captures\`)
Details and implications: `query/phase-0-discovery.md`.
- [x] 0.1 Response shapes per mode on an Enterprise feature service, an Enterprise map service and
      an ArcGIS Online hosted layer: count, ids (empty → `null`? `exceededTransferLimit`?), extent
      (with and without count), statistics (the response `fields` array and its types,
      field-name casing, group by, having), distinct (with and without geometry).
- [x] 0.2 Pagination risks: what a layer without `supportsPagination` does with `resultOffset`;
      whether a later page can come back short with `exceededTransferLimit` (heavy polygons);
      per-layer vs service `maxRecordCount`.
- [x] 0.3 Layers without `objectIdField` (query layer or joined view, if one is reachable): does
      the injected `orderByFields` fail?

### Phase 1: Restructure, behavior-preserving (`feat/query-restructure`)
Details: `query/phase-1-restructure.md`. Public behavior is unchanged except which error wins on
doubly-invalid calls. Tests of moved private helpers move with them, with assertions unchanged.
- [x] 1.1 `operations/query.py` → package `operations/query/` (`query.py`), re-exports intact
- [x] 1.2 `serializers/_query.py` (constants, `feature_params`); date-literal scanner → `serializers/_date_literals.py`
- [x] 1.3 `QueryFilter` with metadata-free validation in `__post_init__`; `filter_params(query_filter)`; legacy-kwarg checks → `QueryOperation._validate_extra`
- [x] 1.4 `BaseQueryOperation` (`operations/query/base.py`); `QueryOperation.execute(query_filter, *, ..., extra=)` (Q17); `BaseLayer.query` builds the filter; `_check_filter_capabilities`
- [x] 1.5 Pagination → `_pagination.py` (`fetch_pages`, `count_params`)
- [x] 1.6 Docstring consistency pass over the query code: `Raises:` as one line item per error, even for a repeated exception type (added 2026-12-03)
- [x] 1.7 CHANGELOG `Unreleased` (`docs(changelog)`): only user-visible changes. Expected to be
      empty (operations are internal, Q17); confirm at review.

### Phase 2: Count and IDs (`feat/query-count-ids`)
Details: `query/phase-2-count-ids.md`. `relation_param` moved first so `count()` ships able to
use `"relation"`.
- [x] 2.1 `relation_param` named on `QueryFilter` and `query()` (Q8)
- [x] 2.2 `QueryCountOperation` + `BaseLayer.count()`; shared `BaseLayer._resolve_query_filter`; `spatial_rel` docstrings point AGOL users to `count()`
- [x] 2.3 `QueryIdsOperation` + `BaseLayer.ids()`
- [x] 2.4 CHANGELOG `Unreleased` `Added`: `count()`, `ids()`

### Phase 3: Extent, distinct (`feat/query-aggregates`)
Details: `query/phase-3-aggregates.md`. Statistics split out to Phase 4 (2026-12-03), on the same
branch; the branch merges into the trunk after Phase 4.
- [x] 3.1 `ExtentResult` model + `QueryExtentOperation` + `BaseLayer.extent()`
- [x] 3.2 `QueryDistinctOperation` + `BaseLayer.distinct()`; `fetch_aggregate_pages`
- [x] 3.3 CHANGELOG `Unreleased` `Added`: `extent()`, `distinct()`, `ExtentResult`

### Phase 4: Statistics, with percentile (`feat/query-aggregates`)
Draft: `query/phase-4-statistics.md`. Spec shape for percentile (S1–S3) settled before 4.1.
- [x] 4.0 Discovery: percentile response shapes (no code)
- [x] 4.1 `StatisticsResult` + `QueryStatisticsOperation` + `BaseLayer.statistics()`, basic types (Q11, Q12, Q16)
- [x] 4.2 Percentile statistics (`PERCENTILE_CONT` / `PERCENTILE_DISC`)
- [x] 4.3 CHANGELOG `Unreleased` `Added`: `statistics()`, `StatisticsResult`
- [x] 4.4 Statistic aliases: `mean` → `avg`, `median` → `percentile_discrete` at 0.5 (added 2026-12-03; done on `feat/query-docs`)

### Phase 5: `query()` signature (`feat/query-signature`)
Details: `query/phase-5-signature.md`. Moves `query()` toward its 2.0 shape (Q15). Every bullet
that changes released behavior warns rather than breaks, except 5.1 (and the F9 bug fix).
- [x] 5.1 `query()` raises on response-mode kwargs with method hints (Q6). Needs every mode from Phases 2–4 for the hints.
- [x] 5.2 `_resolve_field_names` split out of `_resolve_out_fields` (F8) + per-name strip fix (F9); named `order_by`, `result_offset`, `result_record_count`; a named param plus its raw kwarg raises
- [x] 5.3 Params after `where` keyword-only after a bare `*`; `deprecate_positional` decorator warns on legacy positional use of the released ones
- [x] 5.4 `DeprecationWarning` for raw kwargs that have a named replacement (F2)
- [x] 5.5 CHANGELOG `Unreleased`: `Fixed` for #10, `Added` for the named params, `Deprecated` for positional args and raw kwargs (removed in 2.0)

### Phase 6: Docs (`feat/query-docs`)
Details: `query/phase-6-docs.md`.
- [x] 6.1 `docs/api` pages (services, models) for the new methods and results
- [x] 6.2 `docs/usage.md` querying section: modes, the shared filter, count-only rels on ArcGIS
      Online, keyword-only calls in every example
- [x] 6.3 README feature list; reconcile the CHANGELOG entries from Phases 1–5
- [x] 6.4 Smoke scripts in `scripts/` (`smoke_test_*.py`, read-only) for the query modes: count, ids,
      extent, distinct, statistics with percentile. Port `statistics_smoke.py` and
      `percentile_smoke.py` from `C:\Users\nestj1\query-captures\` (added 2026-12-03 by the user)
- [x] 6.5 Duplicate field names: a MapServer drops a field named twice in `outFields` (found by 6.4); fix on a branch off `feat/query` (added 2026-12-03 by the user)
- [ ] ~~6.6 Merge `feat/query` → `next-minor`~~ moved to 8.6 (2026-12-04: Phases 7–8 land first)

### Phase 7: Capability classes (`feat/query-capabilities`)
Details: `query/phase-7-capabilities.md`. Before the merge because 8 accessors are unreleased
and can still be removed without a deprecation (Q12 amended).
- [x] 7.1 `models/capabilities.py`: `QueryCapabilities`, `AttachmentCapabilities`, `EditCapabilities` + `from_metadata`
- [x] 7.2 `BaseLayer.query_capabilities()`; query callers switched; 8 unreleased accessors removed; `supports_query` deprecated (sets the deprecation mechanism, K10)
- [x] 7.3 `BaseLayer.attachment_capabilities()`; 4 attachment accessors deprecated
- [x] 7.4 `FeatureLayer.edit_capabilities()`; 4 edit accessors deprecated
- [x] 7.5 Docs: `models.md`, `usage.md` capability sections, README
- [x] 7.6 CHANGELOG `Unreleased`: `Added` (classes), `Deprecated` (9 accessors), rewrite entries naming removed accessors

### Phase 8: IDs-first pagination (`feat/query-paging`)
Details: `query/phase-8-pagination.md`. Fixes the released offset-paging race (a delete during
paging skips a row; `upsert` then adds it again as a duplicate). `supportsPagination` handling
is dropped (moot); truncation detection and the ids cap are folded in.
- [x] 8.0 Discovery (no code): G1–G7 (OID in `attributes`, non-OID order on ids, `objectIds` order and size limits, the 1M ids cap, paging extras, race repro)
- [x] 8.1 IDs-first `fetch_pages` (R1b: `ids_params`, ordered `objectIds` chunks; offset path deleted; `resultPaginationToken` rejected)
- [x] 8.1b Chunk errors: re-raise the first error unwrapped from the task group's `ExceptionGroup`, with an `add_note` naming the chunk (pre-existing in v1.3.0)
- [x] 8.2 `upsert`/`sync` regression test
- [x] 8.3 Truncated-chunk halving (R7)
- [x] 8.4 ids cap guard: `fetch_ids` raises `TruncatedResponseError` on a flagged ids response + docstrings (1M FS cap)
- [x] 8.4b Aggregate truncation raises `TruncatedResponseError` instead of `LayerCapabilityError` (unreleased, so no deprecation)
- [x] 8.5 CHANGELOG `Unreleased` `Fixed`
- [x] 8.6 Merge `feat/query` → `next-minor` (moved from 6.6)

## 8. Testing

- Phase 1 is a pure refactor. Existing test behavior must hold, and test changes are limited to
  following moved code.
- Mode operations: one small file each, covering the params added and the response parsed
  (including empty/`null` cases from Phase 0). Mock `client.post` once per test; flag if mocks
  pile up.
- `QueryFilter`: construction-time validation, parametrized, no mocks.
- Layer methods: capability checks and delegation (patch the op's `execute`).

## 9. Out of scope

- Spatial aggregate statistics (`EnvelopeAggregate`, `CentroidAggregate`, `ConvexHullAggregate`;
  AGOL/hosted only; probed 2026-12-03, see `query/phase-4-statistics.md` S6). Phase 4 designs so
  they can be added later. (Percentile moved into scope 2026-12-03: Phase 4.)
- `queryTopFeatures`, `queryRelatedRecords`, service-level `/query`. `QueryFilter` is designed so
  they can reuse it later.
- PBF output and a streaming `pages()` mode.
- A fluent query builder. It could later sit on top of these operations without plumbing changes.
- Removing `query()`'s deprecated positional args and raw `**kwargs`. That happens in 2.0; this
  feature only deprecates them (Q15).
- Named params for the long-tail query kwargs (`result_type`, `gdb_version`, `time`, `return_z`,
  `return_m`, `max_allowable_offset`, `object_ids`, `sql_format`, ...). They land in a 1.x minor
  before 2.0, which is when those raw kwargs start warning (Phase 5 F2).

## 10. Progress log

| Date | Bullet | Branch / commit | Notes |
|------|--------|-----------------|-------|
| 2026-12-02 | Plan | none (no code) | Design chosen over options 1–6 (bolt-on helpers, `query(mode=)`, filter × mode, op per mode, builder, planner): op per mode + composed `QueryFilter` (Q1). `feat/query` and `feat/geocode` trunks cut from local `next-minor` `fd774e5`; trunk model adopted (Q14). |
| 2026-12-02 | Plan rev 2 | none (no code) | `operations/query/base.py` (no underscore). `Extent` → `ExtentResult` (with `count`). count/ids stay plain types. Q12 decided. Q15 (`query()` naming / kwargs deprecation), Q16 (`StatisticsResult` fields via a serializer) and Q17 (`QueryOperation.execute()` is public: keep its 1.x signature) added. CHANGELOG bullet closes every phase; the guard moves to 3.4; Phase 4 is docs only. Environment-specific references removed. |
| 2026-12-02 | Plan rev 3 | none (no code) | Q15 decided as (c): `query()` kept, with deprecations for positional optional args and raw kwargs. Q2 amended: every optional param is keyword-only after `*`. Q17 decided: operations are internal, so `execute()` changes freely. New Phase 4 (`query()` signature) takes the #10 guard; docs → Phase 5, pagination → Phase 6. |
| 2026-12-02 | Plan rev 4 | none (no code) | Q2 amended: keyword-only is about the main argument, not about being required. `where` stays positional on `query`/`count`/`ids`/`extent`; `stats` and `fields` lead `statistics`/`distinct`. The Q15 positional shim covers only `out_fields`, `return_geometry`, `out_sr`, `apply_coded_values`. |
| 2026-12-02 | Q2 note | none (no code) | Weighed keeping `return_geometry`/`apply_coded_values` positional; rejected (position shift breaks legacy calls silently; boolean flags read poorly positionally). Q2 unchanged. |
| 2026-12-02 | 0.1–0.3 | none (captures outside repo) | Discovery on City FS/MS (11.5) and AGOL; see `query/phase-0-discovery.md`. Q10's count/ids design holds (map `null` → `[]` and sort; no ids cap). **New:** extent+count excludes null geometries; AGOL's HAVING param is `having` (ignores `havingClause`; corrected after the user's GUI check); Enterprise can't page statistics; AGOL distinct+geometry returns non-distinct rows; distinct 400s with OID `orderByFields`; MS layers omit `objectIdField`, so released `MapLayer.query()` 400s when the OID isn't `OBJECTID`. Open: OID-fallback patch, statistics paging policy, Q16 synthesis fallback. |
| 2026-12-02 | Q6, Q11 | none (no code) | Statistics sends HAVING as both `having` and `havingClause` (Q11). Q6's key list gains `having`. |
| 2026-12-02 | Phase 0 note | none (no code) | Esri support (Community thread accepted answer): pagination isn't supported with `outStatistics` or `returnDistinctValues` unless `supportsPaginationOnAggregatedQueries` is advertised. Statistics and distinct both page only when the flag is true; otherwise `exceededTransferLimit` means truncated results (decided below: raise). |
| 2026-12-02 | Phase 0 decisions | none (no code) | `objectid_field()` OID fallback ships as a `fix/` patch on `main` (released `MapLayer.query()` bug), out of Phase 6; it reaches the trunk via `main` → `next-minor` → `feat/query`. Q16 synthesis fallback dropped. Truncated aggregates **raise** `LayerCapabilityError` (decided; statistics and distinct without `supportsPaginationOnAggregatedQueries`). The OID patch has no `"OBJECTID"` fallback: `objectIdField` key, then the `esriFieldTypeOID` field, else raise. |
| 2026-12-02 | Phase 1 plan | none (no code) | `query/phase-1-restructure.md` written. `filter_params` moves from 1.2 to 1.3 (it serializes `QueryFilter`). `relationParam` checks stay with the legacy-kwarg checks until 2.3. Error precedence on doubly-invalid calls changes (filter → capabilities → extras → metadata); proposed as accepted. |
| 2026-12-02 | 1.1 | `feat/query-restructure` `87ff755` | Package `operations/query/`; module named `query.py` (file ↔ method convention). Tests moved to `tests/operations/query/`. |
| 2026-12-02 | 1.2 | `feat/query-restructure` `418adf2`, `8e28a9d` | `serializers/_query.py` (name tables, `feature_params`); `validate_date_literals(where, fields)` in `serializers/_date_literals.py`. Date-literal tests now sync in `tests/serializers/`; per-type tests parametrized. |
| 2026-12-02 | 1.3 | `feat/query-restructure` `3313d82`, `5c8e40b` | `QueryFilter` (+ `geometry_type` property) and `filter_params`; `_validate_extra` / `_validate_filter` (date literals moved in early); `_resolve_out_fields` merges normalize+validate. Resolve convention added to §1. |
| 2026-12-03 | 1.4 | `feat/query-restructure` `f1f1744`, `ab1090e` | `BaseQueryOperation` (`_resolve_filter`, renamed from the planned `_filter_params`; `_post`; `_validate_filter`; `_validate_spatial_rel`). `execute(query_filter, *, ..., extra=)`. `BaseLayer.query` builds the filter; `_check_filter_capabilities`. Unknown `spatial_rel` now raises in the layer, before `execute`. New error-precedence case: a bad `out_sr` now wins over a failed metadata check. |
| 2026-12-03 | 1.5 | `feat/query-restructure` `9572501`, `213c8b8` | `_pagination.py`: `fetch_pages`, `count_params` (`_NOT_FOR_COUNT` frozenset), plus pure `_remaining_pages` / `_exceeded_transfer_limit` and `_fetch_parallel`. Window arithmetic now tested without mocks; `make_paging_side_effect(first_page=)`. 1.6 is now a docstring pass; the CHANGELOG moves to 1.7. |
| 2026-12-03 | 1.6 | `feat/query-restructure` `c38c893`, `1d8401d` | Raises split into one item per error across the query code; `query()` lists all 24 errors it can raise; `_date_literals` docstrings normalized. Layout pass: `BaseLayer` members ordered and bannered; `_NOT_FOR_COUNT` inlined into `count_params`. Other modules with paragraph Raises (attachments, geometry serializers, `FeatureLayer`, `query_attachments`) left for a separate `docs:` change. |
| 2026-12-03 | 1.7 + Phase 1 | `feat/query-restructure` → `feat/query` | No CHANGELOG entry: `query()` signature and errors are unchanged; `QueryOperation.execute` and `QueryFilter` are internal (Q17); the error-precedence changes only affect which of two errors wins. Phase 1 merged into the trunk; Phase 2 next. |
| 2026-12-03 | Phase 2 plan | none (no code) | `query/phase-2-count-ids.md` written. `relation_param` moves from 2.3 to 2.1 (`count()`/`ids()` take no kwargs to carry `relationParam`). New `BaseLayer._resolve_query_filter` (`supports_query` + `QueryFilter` + filter capabilities), shared by every mode method. `spatial_rel="relation"` with a raw `relationParam` kwarg now raises (unreleased). count/ids need no mode-specific capability flag. |
| 2026-12-03 | 2.1 | `feat/query-count-ids` `7c7b17b`, `8dc0f20` | `QueryFilter.relation_param` with the pairing and DE-9IM checks; `filter_params` sends `relationParam`; `_validate_extra` adds the duplicate check and keeps the raw-kwarg rule (now hinting `relation_param`). DE-9IM tests moved to `test_filter.py`. Geocode 7.3's CHANGELOG must describe `relation_param`, not the D21 kwarg. |
| 2026-12-03 | 2.2 | `feat/query-count-ids` `57b2a1a`, `0f5583c` | `QueryCountOperation` (filter + `returnCountOnly`); `BaseLayer.count()` and `_resolve_query_filter` (required filter params, so a forgotten forward fails loudly). Capability tests moved to `TestResolveQueryFilter`. Test refactor at the user's request: `make_layer_metadata` + `queryable_layer` replace patched capability accessors; `DEFAULT_FILTER_KWARGS` in helpers. |
| 2026-12-03 | 2.3 note | none (no code) | Weighed abstracting the mode ops (count/ids differ only in the mode flag and response parsing); rejected for now. Signatures, mode params, parsing (async `FieldsResult` for statistics) and paging (query, distinct) diverge across the planned ops, so a template method fits only count/ids/extent. **Revisit after Phase 3:** a `BaseQueryOperation._post_mode(query_filter, mode_params) -> dict` folding `_resolve_filter` + `_post`, if extent and statistics turn out to be filter + mode params → post → parse with nothing else. |
| 2026-12-03 | 2.3 | `feat/query-count-ids` `9c93ace`, `deab9e4` | `QueryIdsOperation` (filter + `returnIdsOnly`; `null`/`[]` → `[]`, sorted); `BaseLayer.ids()` via `_resolve_query_filter`. `TestCount` merged into `TestFilterOnlyModes`, parametrized over count and ids. |
| 2026-12-03 | 2.4 + Phase 2 | `feat/query-count-ids` `5fa7b76` | CHANGELOG `Unreleased` `Added`: `count()` and `ids()`. `relation_param` / AGOL `relation`/`disjoint` left to geocode 7.3. Phase 2 complete; ready to merge into `feat/query`. |
| 2026-12-03 | Phase 3 plan | none (no code) | `query/phase-3-aggregates.md` rev 2. P1–P5 approved (empty `ExtentResult`; default `orderByFields` on group/distinct fields, amending Q11; sequential aggregate paging; `decode_frame` shared by `StatisticsResult`; truncation check in the op). Statistics split into a new Phase 4 on the same branch to include percentile (all three Phase 0 layers advertise `supportsPercentileStatistics`); draft at `query/phase-4-statistics.md`. Later phases renumbered: signature → 5, docs → 6, pagination → 7. |
| 2026-12-03 | 3.1 | `feat/query-aggregates` `58f8f3d`, `e6ef69d` | `ExtentResult` (no `is_empty`; `to_shapely` narrows each bound), exported from `archibald.models` and top level. `QueryExtentOperation`: `NaN`/`null` → empty; crs falls back to normalized `out_sr`, then `layer.crs()`; a missing `count` defaults to 0. `BaseLayer.extent()` + `_check_extent_capabilities` (table, `supports_returning_query_extent`). `make_layer_metadata` gains `geometry_type` and `supports_returning_query_extent`. |
| 2026-12-03 | 3.2 | `feat/query-aggregates` `3a2252a`, `2618b7b`, `7e72219` | `_resolve_out_fields` → `BaseQueryOperation`. `fetch_aggregate_pages` returns features only (Phase 4 widens it for response `fields`); capability checked once, before the second page. `QueryDistinctOperation` with `_resolve_distinct_fields` (rejects `"*"`, unknown names, and any `esriFieldTypeOID` field, found by type so OID-less layers still work); `feature_params` reused for `outFields`/`returnGeometry`. `BaseLayer.distinct()` + `_check_distinct_capabilities`; `supports_distinct`, `supports_pagination_on_aggregated_queries`. `to_geodataframe` missing-geometry error reworded (no longer assumes `query()`). |
| 2026-12-03 | 3.3 + Phase 3 | `feat/query-aggregates` `ef04976` | CHANGELOG `Unreleased` `Added`: `extent()` + `ExtentResult` (count covers features with geometry) and `distinct()` (no geometry; rejects `"*"`/OID; raises instead of truncating without aggregate paging). Phase 3 complete; Phase 4 (statistics) continues on the same branch, which merges into `feat/query` after Phase 4. |
| 2026-12-03 | 4.0 | none (no code) | Percentile probes (`percentile.py`). CONT → Double; DISC → source type on Enterprise but always Double on AGOL (S7). DESC works and isn't derivable for DISC (S3). Out-of-range `value`, CONT on non-numeric fields, and percentile + `having` all give generic 400s (S9). Corrects Phase 0: AGOL returns `fields: []` for grouped or percentile no-match (S8). |
| 2026-12-03 | Phase 4 decisions | none (no code) | S1–S9 settled (see `query/phase-4-statistics.md`): tuples `(field, statistic)` + a `Percentile` spec; S8 (a), fields built from the request only when the response's are empty; `apply_coded_values` last in `statistics()`; `QueryCapabilities` deferred to Phase 7. 4.1 design written. |
| 2026-12-03 | 4.1 | `feat/query-aggregates` `f71d8a3` (+ refactors `b255221`, `2108e55`) | `statistics()` + `StatisticsResult` + `QueryStatisticsOperation`; `decode_frame` shared with `QueryResult`; `fetch_aggregate_pages` returns `(fields, features)`. Qualified group-by fields renamed by Enterprise on joined layers (`b_HANDSHAKE`) are mapped back, and output names that could clash with them are rejected. `avg`/`stddev`/`sum`/`var` on non-numeric fields are rejected client-side (user addition). Smoke-tested live with `statistics_smoke.py`. |
| 2026-12-03 | 4.2 | `feat/query-aggregates` `8f9fb47` | Percentiles as tuples `(field, statistic, value[, "asc" or "desc"])` with simple names `percentile_continuous`/`percentile_discrete` (S1 amended to option (a); public `Percentile` class dropped). Tuples parse into an internal self-validating `StatisticSpec` (`models/statistics.py`); `StatisticTuple` exported. DISC typed from the source field (S7); CONT on non-numeric and percentile + `having` rejected (S9). `supports_percentile_statistics()`. Smoke-tested live with `percentile_smoke.py` (City FS/MS, AGOL): values match 4.0; AGOL DISC on a String field now typed String. |
| 2026-12-03 | 4.3 + Phase 4 | `feat/query-aggregates` (CHANGELOG commit) | CHANGELOG `Unreleased` `Added`: `statistics()` + `StatisticsResult`, percentiles, `StatisticTuple`/`StatisticType`, capability accessors. `_post_mode` helper rejected (user agreed): count/ids/extent share only filter-merge + post (two lines); a helper would hide each op's request. New 6.4 (smoke scripts in `scripts/`, user addition) ahead of the `next-minor` merge (now 6.5). Phase 4 complete; `feat/query-aggregates` merged into `feat/query` and deleted locally. |
| 2026-12-03 | Phase 5 plan | none (no code) | `query/phase-5-signature.md` rev 4, F1–F9. No `main` patch for #10 (Q6 amended). Only raw kwargs with a replacement warn; 2.0 names the long tail (Q15 amended, §9). `order_by` validated as `FIELD [ASC\|DESC]`; no `result_record_count` cap (paging fills the window). Bare `*` + `deprecate_positional` decorator. `_resolve_field_names` split out of `_resolve_out_fields` (F8), plus a released fix: comma-separated names are stripped one by one (F9). A pre-plan 5.1 draft was discarded. |
| 2026-12-03 | 5.1 | `feat/query-signature` `a99b87a` (tests `2654bdb`) | `_validate_extra` raises on the 9 response-mode keys (present at all, any value) with a `layer.<method>()` hint; runs before `_resolve_out_fields`, so a bad kwarg wins over a bad `out_fields`. `count_params` lost its unreachable response-mode block. Separately (user request), `ea71be3` cut the repeated filter `Raises:` lists in `count`/`distinct`/`extent`/`ids`/`statistics` to a pointer at `query()` and spelled out the stat spec rules. |
| 2026-12-03 | 5.2 | `feat/query-signature` `ae4ec8f` (F8, tests `9cc1fde`), `435a16a` (F9, tests `51e5d5a`), `e5fc724` (named params, tests `35036ee`) | `order_by`/`result_offset`/`result_record_count` on `query()` and `execute`; `_resolve_order_by` (async, via `_resolve_field_names`) and `_resolve_window` (sync, `bool` rejected, no cap); named values merge after `extra` in `_build_params`. Deviations: the three params sit after `apply_coded_values`, not `out_sr`, so a legacy positional `apply_coded_values` isn't shifted before 5.3; the named/raw duplicate cases are their own test (`test_raises_when_named_param_duplicates_its_kwarg`) since they aren't filter fields. `_build_params` takes `window` as required. |
| 2026-12-03 | 5.3 | `feat/query-signature` `c595878` (tests `ea5799b`) | `services/layers/_deprecations.py`: async `deprecate_positional(*names)` (`ParamSpec`-typed; calls through a `Callable[..., ...]` alias to satisfy Pylance). `query()` is `where, *, ...`; legacy positional `out_fields`/`return_geometry`/`out_sr`/`apply_coded_values` map + one `DeprecationWarning` (`it`/`them`); Python-worded `TypeError`s for too many args and duplicates. `order_by`/window params moved next to `out_sr` (plan placement) now that position is moot. `stacklevel=2` pinned by a `filename` test, passing on asyncio and trio. Test target: `LegacyPositionalTarget` in helpers + `legacy_positional_target` fixture. |
| 2026-12-03 | 5.4 | `feat/query-signature` `5899306` (tests `d6e9f7f`) | `warn_replaced_kwargs("query", kwargs, *, stacklevel)` owns the 10-key table (user: moved inside since it is its only user); one warning per call with a fix hint per key. Scope check (user asked): what matters is whether the *raw kwarg* worked in 1.3.1, not whether its named param shipped; `spatialRel`/`inSR`/`geometryType` were documented raw kwargs, so they warn. `geometry`/`distance`/`units` keep their names, so they need no kwarg warning, but named `units` rejected ESRI names that 1.3.1 passed through: decided (user, option 1) that `query()` maps ESRI unit names to simple names with a `DeprecationWarning` (`resolve_legacy_units`); `count()`/`ids()`/etc. still reject them (unreleased). **5.5 must add `units` ESRI names to `Deprecated`.** Both helpers take `stacklevel` counted from their caller (+1 internally); `filename` tests pass on asyncio and trio. |
| 2026-12-03 | 5.5 + Phase 5 | `feat/query-signature` `6bde454` | CHANGELOG `Unreleased`: `Added` (named params), new `Deprecated` (positional args, 10 raw kwargs, ESRI `units`), new `Fixed` (#10 linked, F9 per-name strip; its entry had not landed with the fix). Sections in Keep a Changelog order. Phase 5 complete; `feat/query-signature` ready to merge into `feat/query`. |
| 2026-12-03 | Phase 5 merge | `feat/query` `70ff4a2` | `feat/query-signature` merged into the trunk (`--no-ff`), full suite green (1699), branch deleted. Phase 6 (docs) next. |
| 2026-12-03 | Phase 6 plan | none (no code) | `feat/query-docs` cut from `feat/query` at `9c3a3f3`; detailed plan `query/phase-6-docs.md`. D1 (a): this phase documents the spatial filter params (usage + CHANGELOG `Added`); geocode D25 drops them from geocode 7.2/7.3. D2: `models.md` also gets the attachment results. D3: one `smoke_test_query_modes.py`. D4: the four pre-existing griffe `**kwargs` warnings stay; bar is no new warnings (`--strict` already fails). |
| 2026-12-03 | 6.2 | `feat/query-docs` `1c7000b` | Querying section rewritten around the six modes with a shared Filtering section (spatial params included, D1). User: no deprecation callout and no raw-kwargs mention, so the docs show only the current API. `spatial_rel` explained as "my geometry is within the feature" with contains/within examples; DE-9IM linked (Wikipedia). |
| 2026-12-03 | 6.3 | `feat/query-docs` `1ca06fc`, `8026f36`, exports `65691b4` | CHANGELOG: spatial filters `Added` entry (D1), plus six public accessors that had no entry (`geometry_type`, `supported_spatial_relationships`, `supports_query_with_distance` in the filter entry; `supports_returning_query_extent`, `supports_distinct`, `supports_pagination_on_aggregated_queries` in the mode entries). README lists the modes and adds `ExtentResult`/`StatisticsResult` snippets. Decided (user): export all four parameter Literals per the geocode §1 rule, so `SpatialRel` and `DistanceUnit` joined `StatisticType`/`StatisticTuple` (code, models.md and CHANGELOG as separate commits). |
| 2026-12-03 | 4.4 | `feat/query-docs` `1d7a7c9` (tests `e87be87`) | User addition: `mean` and `median` in `StatisticType`, resolved to `avg` / `percentile_discrete` at 0.5 in `StatisticSpec.__post_init__`, so nothing downstream changes. Decided (user): no `med` spelling; `median` takes no value or order (desc → `percentile_discrete` 0.5 desc). Errors after resolution name the canonical statistic. Documented in usage, the `statistics()` docstring and CHANGELOG. |
| 2026-12-03 | 6.4 | `feat/query-docs` (chore + docs commits) | `scripts/smoke_test_query_modes.py` (D3): 9 checks vs a raw count and pandas over `query()`; layer class follows the path. 9/9 on City FS, City MS and AGOL. `median` on 3798 values gave the lower middle, as documented. **Corrects Phase 0:** AGOL's `extent()` count includes features without geometry (131172 vs 130909 geometries); only Enterprise excludes them. AGOL `1=1` returns a cached, looser extent (`fid > 0` is tight). Decided (user, option 1): document it, no library change; the check accepts either count. **New bug:** `out_fields` with a duplicate name (`OID,OID`) makes a MapServer drop the field; the FS returns it. → 6.5, on a branch off `feat/query`; merge renumbered 6.6. |
| 2026-12-04 | 6.5 | `feat/query-duplicate-fields` `0136e94` (tests `400fdb8`, CHANGELOG `8ca9b8c`) → `feat/query` `f300069` | `_resolve_field_names` raises `Duplicate field names: ...` (sorted) after the unknown check, so it covers `out_fields`, `order_by`, `distinct()` fields and `statistics()` `group_by`. Stat spec fields are deduped before the call: one field can back several stats, and output names are dict keys (a repeated literal key is gone before archibald sees it). CHANGELOG `Fixed` names only the released `out_fields` case (user). Full suite green (1707; 2345 with `--trio`). Branch deleted. |
| 2026-12-04 | 6.1–6.4 merge | `feat/query` `ba59d84` | `feat/query-docs` merged into the trunk (`--no-ff`), branch deleted. Smoke script 9/9 on City FS, City MS and AGOL; `out_fields="OID,OID"` on City MS raises before any request. Full suite skipped here (user); it runs in 6.6. 6.6 (`feat/query` → `next-minor`) next. |
| 2026-12-04 | Phases 7–8 plan | none (no code) | Scoped before 6.6 (user: anything worth adding lands before the `next-minor` merge, which moves to 8.6). Timing test: what must land before the merge is whatever would otherwise ship a public API we plan to replace. **Phase 7** (`query/phase-7-capabilities.md`): Q12 amended to three frozen capability classes. User decisions: the 8 unreleased accessors are removed (K1), the 9 released ones are deprecated (K2, amended from "leave until 2.0"), and the user asked to explore `AttachmentCapabilities` and `EditCapabilities` for consistency, which are now in scope (7.3, 7.4). K5–K11 proposed. **Phase 8** (`query/phase-8-pagination.md`): IDs-first paging fixes the released offset race (delete mid-paging → skipped row → duplicate on `upsert`). The captures show ids honor `orderByFields` and geojson features carry `id`. Probes G1–G7 come before R1/R2/R6/R7; R3 decided (Phase 8 of this feature, not its own trunk). |
| 2026-12-04 | Phase 7 decisions | none (no code) | K5–K11 approved (user), plan rev 2: three accessors, one `models/capabilities.py`, `capabilities` parsed as a set, field names as proposed, edit fields limited to the four in use, `typing_extensions.deprecated` (direct dependency), and `GeocodeService` out of scope (proposal noted in geocode-plan.md's log). Phase 8 decisions (R1/R2/R6/R7) wait for 8.0. 7.1 next on `feat/query-capabilities`. |
| 2026-12-04 | 7.1 | `feat/query-capabilities` `307b62a` (tests `6ae9184`) | `models/capabilities.py`: three frozen dataclasses with `from_metadata`, fields alphabetical (user), exported from `archibald.models` and top level. `capabilities` parsed by `_capability_set` (K7). Tests: flag table `CAPABILITY_FLAG_CASES` + `make_flag_metadata` in helpers; capabilities-string cases cut to real server strings (user: case/padding/substring cases speculative). |
| 2026-12-04 | 7.2 | `feat/query-capabilities` `ce8deeb` (smoke script `958911c`, tests `9b09b09`) | K10 verified: `typing_extensions.deprecated` (4.15) keeps `async def` a coroutine function and attributes the warning to the caller on asyncio and trio; no fallback. `query_capabilities()` read once per check; 8 accessors removed; `supports_query()` deprecated. Risk decided (user): `filterwarnings = ["error::DeprecationWarning:archibald"]` guard in `pyproject.toml`, verified by temporarily reintroducing an internal call. `mock_layer` sets `query_capabilities`; `make_layer_metadata` gains `supports_pagination_on_aggregated_queries`. Geocode note added. Full suite green (1723). |
| 2026-12-04 | 7.3 | `feat/query-capabilities` `5912a41` (tests `2aae242`) | `attachment_capabilities()`; `query_attachments` reads it once; `QueryAttachmentsOperation` checks `query_order_by_fields` only when `order_by_fields` is given (was read on every call); FeatureLayer attachment edits read `.enabled`. 4 accessors deprecated. Tests: `make_layer_metadata` gains `has_attachments` + 3 attachment query flags; `attachable_layer` fixture; `DEPRECATED_ATTACHMENT_ACCESSORS` table holds ESRI key paths for `make_flag_metadata` (a `**{flag: False}` call into `make_layer_metadata` failed Pylance). The `query_attachments` invalid-param test now expects one metadata GET. Full suite green (1719). |
| 2026-12-04 | 7.4 | `feat/query-capabilities` `b2e8f5c` (tests `f818ebf`) | `edit_capabilities()` in FeatureLayer's "Capability checks" section; `apply_edits` reads it once; `update_attachments` reads `.update`. `ApplyEditsOperation` keeps reading the capability itself (open question from the plan: passing the flag in would add an `execute()` param that's unused unless no preference is set and batches > 1). 4 accessors deprecated. Tests patch `edit_capabilities` with `make_edit_capabilities(...)` (plan risk allowance: simpler than metadata for one-flag variations), so `make_layer_metadata` didn't change; `attachable_layer` advertises `Query,Update,Editing`. The `filterwarnings` guard stands in for the end-of-7.4 `-W error` run. Full suite green (1716). |
| 2026-12-04 | 7.5 | `feat/query-capabilities` `ceecb6a` | usage.md: "Checking capabilities" under Querying (`query_capabilities()`), statistics sentence points at its fields, Editing intro gains `edit_capabilities()` (not in the plan; new public API), Attachments uses `attachment_capabilities()`. models.md lists the three classes by topic. README untouched (no accessor mentions). Strict build: only the four known `**kwargs` warnings. |
| 2026-12-04 | 7.6 + Phase 7 | `feat/query-capabilities` `7a83f1f` → `feat/query` | `Added`: the three classes. `Deprecated`: the 9 accessors with replacements. User: unreleased entries drop their "X reports it" accessor clauses outright instead of naming `QueryCapabilities` fields; the Added entry covers them. Phase 7 complete; merged into the trunk. Phase 8 (8.0 discovery) next. |
| 2026-12-05 | 8.0 | none (no code) | Probes in `query-captures/paging.py` (G1–G4, G6, G3b) on City FS/MS + AGOL. OID never returned unless in outFields (geojson has no `id` either); ids honor non-OID order; `objectIds` chunks honor `orderByFields`, so no reorder; oversized `objectIds` → mrc rows + flag; ids page with resultOffset (so the window is sliced client-side); G5 docs conflict (FS 1M vs MS none); G7 skipped. User decisions: R1b (discard page 1 on overflow), R2, R5, R6 (no fallback; reject `resultPaginationToken`, which is an OpenSearch/Spatiotemporal 12.1 feature, not an edit fix), R7 halve-and-retry, 8.4 docs only. Rejected: ids in the layer before the operation; reusing `ids()`. 8.1 next on `feat/query-paging`. |
| 2026-12-05 | 8.1 | `feat/query-paging` | `ids_params` replaces `count_params`; page 1 discarded on overflow, window sliced from the ids, `objectIds` chunks of `min(len(page1), mrc)` fetched in parallel; `count_params`/`_remaining_pages`/`_fetch_parallel` deleted; `resultPaginationToken` rejected. `make_paging_side_effect` answers ids/`objectIds` requests; `get_request_bodies` replaces `get_count_request_params`; the integration paging test moved to the ids protocol. User raised chunk-error handling: anyio wraps a failed chunk in `ExceptionGroup` (also in v1.3.0) → new 8.1b (unwrap + `add_note`); partial results rejected; transient retry deferred, no issue (user). 8.1b next. |
| 2026-12-05 | 8.1b | `feat/query-paging` `0a56885`, `8d23c1b` | `_fetch_chunks` tasks catch their own `Exception`; the first is noted (`chunk i of n (object ids a-b) from <endpoint>`), cancels the scope, and is re-raised with its type after the group exits. User picked `nonlocal error` over an `errors` list and over unwrapping `except ExceptionGroup` (rejected: re-raising inside `except` chains the group into the traceback; `from None` would clear `__cause__`). `make_paging_side_effect` gained `failing={id: exc}`. No "first of two failures" test: trio task order is random. 8.2 next. |
| 2026-12-05 | 8.2 | `feat/query-paging` `0611fde` | No code: `_diff` already requests the OID, and R1b needs no add/strip. The test went in `tests/integration/test_feature_layer.py` (`TestDiffWhileEdited`), not the unit file: the integration `layer` serves real metadata over respx, so one `/query` route (`make_edited_query_route`, f=json, deletes a row after page 1, also answers count/offset requests) suffices. Fails on pre-8.1 pagination (Beta classified as an add). 8.3 next. |
| 2026-12-05 | 8.3 | `feat/query-paging` `c4c595c`, `3bbf2c0` | `_fetch_chunk` halves a chunk returned with `exceededTransferLimit` and recurses, fetching halves in turn so order holds. User chose a new `TruncatedResponseError(ServiceError)` over plain `ServiceError` (not an ESRI envelope; the caller can shrink the output), taking a message so 8.4 can reuse it; exported and in `docs/api/exceptions.md`. User amended 8.4 from docs-only to a `fetch_ids` guard (raise on a flagged ids response, used by `fetch_pages` and `ids()`); cap paging past 1M evaluated and deferred (unknown server behavior, keyset paging can't keep a custom `order_by` cheaply, weaker snapshot). `make_paging_side_effect` gained `transfer_limit`/`in_properties`. Fixed a trio-flaky chunk-size test from 8.1 (`41a1e32`: compare sorted sizes). 8.4 next. |
| 2026-12-05 | 8.4 | `feat/query-paging` `0c3409a`, `604d26d` | `fetch_ids(op, params)` in `_pagination.py` raises `TruncatedResponseError` on a flagged ids response; `fetch_pages` and `QueryIdsOperation` call it. `ids()`/`query()` docstrings note the FS 1M cap. User chose one direct `fetch_ids` test over a test per caller (the caller wiring is one line each and left untested). 8.5 next. |
| 2026-12-05 | 8.5 | `feat/query-paging` `c5f70b5` | `Unreleased`: Added `TruncatedResponseError`; new Changed section (`resultPaginationToken` rejected); three Fixed entries (consistent paging under edits incl. the `upsert`/`sync` duplicate, chunk errors raised unwrapped, truncated pages split / flagged ids raise). 8.6 (merge to `next-minor`) next. |
| 2026-12-05 | 8.4b | `feat/query-paging` `b7b3847`, `1c03898` | Added after 8.5 (user): `fetch_aggregate_pages` raises `TruncatedResponseError` instead of `LayerCapabilityError` (the layer supports the operation; only an oversized result fails), so one type covers every truncation. Unreleased, so no deprecation. Also raised with the user: the extent `count` caveat holds for Enterprise per Phase 0 (SAMPS 3797 vs 3778, 19 null geometries); 6.4 corrected only AGOL. Pending: a CHANGELOG trim (user found `Unreleased` too dense; detail defers to the usage guide). |
| 2026-12-05 | Pre-merge cleanup | `feat/query` `0234723`, `c847af9`, `d9590ab`, `d4f809e` | User found the CHANGELOG `Unreleased` too dense: trimmed from ~1,500 to ~730 words (Added says what and links the usage guide; Fixed states symptom and who it affected), with the two Phase 8 details moved into `docs/usage.md`. Smoke scripts fixed: Enterprise rounds `avg`/`stddev`/`var` to 6 decimals (tolerance 1e-6), the modes docstring names `TruncatedResponseError`, and the paging script accepts MapServer. `BaseLayer`/`FeatureLayer` methods grouped into topic sections (user). |
| 2026-12-05 | 8.6 | `next-minor` `c71c7c7` | `feat/query-paging` merged into `feat/query` at `b2a7192` (branch deleted). Full suite passes (1730, `--trio` 2356); both smoke scripts pass on City FS, City MS and AGOL. `feat/query` merged into local `next-minor` `--no-ff`; **not pushed** (user). Query feature complete; release is the `next-minor` → `main` PR. |
