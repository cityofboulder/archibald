# Query Phase 3 (extent, distinct): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 3 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 2 is merged into `feat/query` (`d6f327a`). Phase 3 (`feat/query-aggregates`, branched off
`feat/query`) adds extent and distinct. Statistics moved to Phase 4 (rev 2, 2026-12-03) so it can
include percentile statistics; Phase 4 runs on the same branch, and the branch merges into
`feat/query` after Phase 4.

- **Capability flags (checked 2026-12-03 on the three Phase 0 layers):** all live under
  `advancedQueryCapabilities`. `supportsReturningQueryExtent` and `supportsDistinct` are `true` on
  City FS, City MS and AGOL. `supportsPaginationOnAggregatedQueries` is `true` on AGOL only; City
  FS/MS omit it.
- **Response shapes:** Phase 0 §0.1. The ones that drive design:
  - extent + count: the count **excludes null-geometry rows**; no match → `NaN` strings (FS, no
    `spatialReference`), `NaN` strings + SR (MS), or `extent: null` (AGOL).
  - distinct: OID `orderByFields` 400s everywhere; geometry 400s (Enterprise) or silently
    returns non-distinct rows (AGOL); no-match can omit `fields`.
  - Aggregated paging (distinct here; statistics with group by in Phase 4) is supported only when
    `supportsPaginationOnAggregatedQueries` is true; otherwise `exceededTransferLimit` means
    truncated results → raise `LayerCapabilityError` (decided 2026-12-02).
- **`f=json`:** enforced by the client; neither op sends `f`.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(query): ...`, `refactor(query): ...`, `test(query): ...`, `docs(changelog): ...`).

## Decisions (approved 2026-12-03)

- **P1. `ExtentResult` when nothing matches:** always returned, never None. Bounds are `None`,
  `count` is `0`, and `to_shapely()` returns an empty `Polygon()`. `is_empty` property.
- **P2. Default `orderByFields` for aggregates (amends Q11 "No `orderByFields` default"):**
  distinct (and grouped statistics, Phase 4) send `orderByFields=<distinct/group fields>`. Phase
  0: it works on all three servers, makes offset paging deterministic, and Enterprise distinct
  400s on an offset page without it. No `order_by` param here.
- **P3. Aggregate paging is sequential:** the number of values/groups isn't known up front, so
  `fetch_aggregate_pages` follows `exceededTransferLimit` one page at a time,
  `resultOffset += len(page)`. Parallel paging stays feature-only.
- **P4.** (Phase 4: `StatisticsResult` shares coercion with `QueryResult` via `decode_frame`.)
- **P5. The truncation check runs in the operation** (it depends on the response). The
  accessor `supports_pagination_on_aggregated_queries` lives on `BaseLayer` (Q12).

## Current state (`feat/query` @ `d6f327a`)

- `BaseQueryOperation` (`base.py`): `_resolve_filter`, `_post`, `_validate_filter`,
  `_validate_spatial_rel`.
- `QueryOperation` (`query.py`) owns `_resolve_out_fields` and `_resolve_out_sr` (WKID-only,
  because geojson).
- `_pagination.py`: `fetch_pages` (parallel, feature-only), `count_params`, helpers.
- `BaseLayer`: `_count_op`, `_ids_op`, `_query_op`; `_resolve_query_filter`;
  `supports_query_with_distance` is the pattern for new `advancedQueryCapabilities` accessors.
- Tests: `tests/operations/query/test_{count,ids}.py`, `tests/services/layers/test_base.py`
  (`TestResolveQueryFilter`, `TestFilterOnlyModes`), `make_layer_metadata` / `queryable_layer`
  / `DEFAULT_FILTER_KWARGS` in helpers and conftest.

## 3.1 `ExtentResult` + `QueryExtentOperation` + `BaseLayer.extent()`

**Code**
- **`models/extent_result.py`**, `@dataclass(frozen=True) class ExtentResult`:
  `xmin, ymin, xmax, ymax: float | None`, `crs: int | str | None`, `count: int`.
  - `is_empty` property: bounds are None.
  - `to_shapely() -> Polygon`: `shapely.box(...)`, or `Polygon()` when empty (P1).
  - Docstring: `count` is features **with geometry**, so it can be less than `count()`.
  - Exported from `archibald.models` (public, like `QueryResult`).
- **`operations/query/extent.py`**, `QueryExtentOperation.execute(query_filter, *, out_sr=None)
  -> ExtentResult`:
  - params = filter + `returnExtentOnly=true` + `returnCountOnly=true` + `outSR` via
    `sr_param(out_sr)` when given (WKT allowed: the response is ESRI JSON, not geojson).
  - Parses `extent`: `None` or any `NaN` bound → empty. `NaN` arrives as the string `"NaN"`, so
    convert with `float()` and test `math.isnan`.
  - `crs`: `convert_sr(extent["spatialReference"], direction="from_esri")`, falling back to
    `out_sr`, then `await layer.crs()` (FS omits the SR on no match).
- **`BaseLayer`**:
  - `self._extent_op = QueryExtentOperation(self)`.
  - `supports_returning_query_extent()` accessor.
  - `extent(where="1=1", *, ...filter, out_sr=None) -> ExtentResult`: `_resolve_query_filter`,
    then capability checks: layer has geometry (`geometry_type()` is None →
    `LayerCapabilityError`, "a table has no extent"), and `supports_returning_query_extent`.
    `out_sr` validated by `sr_param` in the op (values-only, raises `InvalidParameterError`).

**Tests**
- `tests/models/test_extent_result.py`: `to_shapely` bounds; empty → empty polygon; `is_empty`.
- `tests/operations/query/test_extent.py::TestExecute`: posts both mode flags and no
  `orderByFields`; `outSR` sent only when given (WKID and WKT ids); parses bounds/crs/count;
  empty parametrized over `nan_no_sr` (FS), `nan_with_sr` (MS), `null` (AGOL); crs fallback to
  `out_sr` then layer crs.
- `tests/conftest.py`: `extent_op`. `test_base.py`: delegation plus the two capability raises.

## 3.2 `QueryDistinctOperation` + `BaseLayer.distinct()`

**Code**
- **Refactor first:** `_resolve_out_fields` moves from `QueryOperation` to `BaseQueryOperation`
  (unchanged), so distinct reuses it.
- **`operations/query/_pagination.py`:** `fetch_aggregate_pages(op, params) -> tuple[dict,
  list[dict]]` (first response, all features). Sequential (P3); stops when the flag is gone or a
  page comes back empty. On `exceededTransferLimit`: if `await
  layer.supports_pagination_on_aggregated_queries()` → next offset; else raise
  `LayerCapabilityError` naming the layer, saying results would be truncated and suggesting a
  narrower `where` (P5). Phase 4 reuses it for grouped statistics.
- **`operations/query/distinct.py`**, `QueryDistinctOperation.execute(query_filter, *, fields)
  -> QueryResult`:
  - `fields` via `_resolve_out_fields`; `None`/`"*"` rejected (`InvalidParameterError`):
    distinct over every field includes the OID, so nothing is distinct.
  - params = filter + `returnDistinctValues=true`, `outFields`, `returnGeometry=false`,
    `orderByFields=<fields>` (P2). Never the OID order.
  - Pages via `fetch_aggregate_pages`.
  - `QueryResult(features, fields=layer fields filtered to the requested names, geojson=False)`
    (Q10: the response can omit `fields`).
- **`BaseLayer`**: `self._distinct_op`; `supports_distinct()` and
  `supports_pagination_on_aggregated_queries()` accessors; `distinct(fields, *,
  apply_coded_values=False, where="1=1", ...filter) -> QueryResult` (Q2: `fields` positional).
  Capability check `supports_distinct`. `apply_coded_values` applied like `query()`. Keyword
  params follow `query()`'s order: output (`apply_coded_values`), then the filter block.

**Tests**
- `tests/operations/query/test_query.py`: `_resolve_out_fields` tests move to a base-op test
  file (or stay, pointed at `base_query_op`); assertions unchanged.
- `tests/operations/query/test_pagination.py`: `fetch_aggregate_pages` — single page; pages
  while flag set; stops on an empty page; raises without the capability.
- `tests/operations/query/test_distinct.py`: params (no OID order, `returnGeometry=false`),
  `"*"` rejected, result fields from the layer when the response lacks them, paging delegation.
- `test_base.py`: delegation, `apply_coded_values`, capability raise.

## 3.3 CHANGELOG

`Unreleased` → `Added`: `extent()` and `distinct()` on feature and map layers, and the
`ExtentResult` model. Mention: extent's `count` counts features with geometry; `distinct()`
raises `LayerCapabilityError` when the server would truncate and can't page (most ArcGIS
Enterprise layers).

## Files touched

```
src/archibald/models/extent_result.py            (new, 3.1)
src/archibald/models/__init__.py                 (3.1)
src/archibald/operations/query/base.py           (3.2: _resolve_out_fields)
src/archibald/operations/query/query.py          (3.2: _resolve_out_fields moves out)
src/archibald/operations/query/extent.py         (new, 3.1)
src/archibald/operations/query/distinct.py       (new, 3.2)
src/archibald/operations/query/_pagination.py    (3.2: fetch_aggregate_pages)
src/archibald/operations/query/__init__.py       (3.1, 3.2)
src/archibald/operations/__init__.py             (3.1, 3.2)
src/archibald/services/layers/base.py            (3.1, 3.2)
tests/...                                        (per bullet above)
CHANGELOG.md                                     (3.3)
```

## Risks

- **Aggregate paging is only proven on AGOL** (the one server advertising the flag). The loop
  trusts `exceededTransferLimit`, with an empty-page guard against a server that sets it forever.
- **Distinct with geometry** is impossible by construction (`returnGeometry=false`, no
  `return_geometry` param), so the AGOL silent-non-distinct case can't happen.
