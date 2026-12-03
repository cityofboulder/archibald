# Query Phase 2 (count and ids): detailed plan, rev 1

> **For future chats:** this is the detailed plan for Phase 2 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 1 is merged into `feat/query` (`7ea3a8c`). Phase 2 (`feat/query-count-ids`, branched off
`feat/query`) adds the first two mode operations on top of `BaseQueryOperation` and
`QueryFilter`, and promotes `relation_param` to a named filter field (Q8).

- **Response shapes (Phase 0, 0.1):**
  - count: `{"count": n}` on every server with `f=json`, including `0`.
  - ids: `{objectIdFieldName, objectIds}`. No match → `objectIds: null` (Enterprise) or `[]`
    (AGOL). Unsorted on AGOL and on large sets. No `exceededTransferLimit` even at 930k ids.
- **`f=json`:** the client already enforces it on every request (`ArchieClient`), so the mode
  operations send no `f` at all.
- **No mode-specific capability flag:** `returnCountOnly` and `returnIdsOnly` are base `/query`
  features. `supports_query()` plus the filter capability checks are all that apply.
- **AGOL `relation` / `disjoint` (geocode D21/D22):** honored only with `returnCountOnly`; ids,
  json and geojson feature queries all 400. `count()` makes them usable on AGOL.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(query): ...`, `refactor(query): ...`, `test(query): ...`, `docs(changelog): ...`).

## Bullet order change from the overview

The overview has `relation_param` as 2.3, after `count()` and `ids()`. This plan moves it first:
- `count()` and `ids()` take no `**kwargs` (Q5), so without a named `relation_param`,
  `count(spatial_rel="relation")` can't be called correctly. 2.1 would have to reject
  `"relation"` in `count()` and 2.3 would undo it.
- `count()` is the main reason `relation` exists on AGOL, so it should ship able to use it.

New order:
- **2.1** `relation_param` named on `QueryFilter` and `query()` (Q8).
- **2.2** `QueryCountOperation` + `BaseLayer.count()`, plus the shared layer helper and the
  `spatial_rel` docstring pointing AGOL users to `count()` (the docstring half of old 2.3).
- **2.3** `QueryIdsOperation` + `BaseLayer.ids()`.
- **2.4** CHANGELOG.

## Current state (`feat/query` @ `7ea3a8c`)

- `QueryFilter` (`operations/query/_filter.py`): `where`, `geometry`, `in_sr`, `spatial_rel`,
  `distance`, `units`. No `relation_param`.
- `QueryOperation._validate_extra` holds every `relationParam` rule:
  - `relationParam` kwarg without `relation` (named, or the raw `spatialRel` kwarg) → raise;
  - named `spatial_rel="relation"` without a `relationParam` kwarg → raise;
  - a `relationParam` that isn't `[TF*012]{9}` → raise (only checked on the named path).
- `filter_params` (`serializers/_query.py`) emits no `relationParam`; the kwarg reaches the server
  through `extra`.
- `BaseLayer.query`: `supports_query` check → `QueryFilter(...)` →
  `_check_filter_capabilities` → `_query_op.execute(...)`.
- Tests: `tests/operations/query/test_query.py` (the three `relationParam` groups under
  `_validate_extra`), `test_filter.py`, `tests/serializers/test_query.py::TestFilterParams`,
  `tests/services/layers/test_base.py::TestQuery`. Fixtures `base_query_op`, `query_op`,
  `query_filter` in `tests/conftest.py`.

## 2.1 `relation_param` named (Q8)

**Code**
- **`QueryFilter`** gains `relation_param: str | None = None`, after `spatial_rel`.
  - Check 2 ("require a geometry") adds `relation_param` to its list and message.
  - After check 9 (`spatial_rel` is known), new check 10, in this order:
    1. `spatial_rel == "relation"` without `relation_param` → "spatial_rel='relation' requires
       relation_param."
    2. `relation_param` with any other `spatial_rel` → "relation_param has no effect unless
       spatial_rel='relation'."
    3. `relation_param` not a str matching `[TF*012]{9}` → today's DE-9IM message, naming
       `relation_param`.
  - Docstring `Attributes` and `Raises` updated.
- **`filter_params`** emits `relationParam` when set.
- **`QueryOperation._validate_extra`**:
  - The duplicate check gains `("relation_param", qf.relation_param, "relationParam")`.
  - The named-`relation` block (kwarg required + pattern) is deleted; `QueryFilter` owns it.
  - The "`relationParam` kwarg without relation" check stays for the raw legacy path, now
    keyed only on the raw `spatialRel` kwarg (a named `"relation"` always has `relation_param`,
    so the duplicate check catches a kwarg there).
  - The raw `spatialRel=esriSpatialRelRelation, relationParam=...` pair passes through unchecked,
    as today (released 1.x kwargs, Q5/Q8).
- **`BaseLayer.query`** gains `relation_param: str | None = None` after `spatial_rel` and passes
  it to `QueryFilter`. This shifts `distance`/`units` positionally; both are unreleased (§3), and
  Q15 already makes them keyword-only. Docstring: `spatial_rel` says "requires relation_param";
  new `relation_param` Arg; `Raises` items for the kwarg rules become `relation_param` rules,
  plus the remaining raw-kwarg item.

**Behavior change (unreleased only):** `spatial_rel="relation"` with a raw `relationParam`
kwarg worked; it now raises "requires relation_param". Both pieces are `next-minor`-only, so no
deprecation.

**Tests**
- `tests/operations/query/test_filter.py::TestQueryFilter`: the named-relation cases move here
  from `test_query.py` (requires, pattern, no effect), ids kept, `match` strings updated. Add
  `relation_param` without a geometry to the "require a geometry" parametrization.
- `tests/operations/query/test_query.py`: `_validate_extra` keeps the raw-kwarg cases; add
  `relation_param_and_relationParam_kwarg` to the duplicate parametrization; delete moved cases.
- `tests/serializers/test_query.py::TestFilterParams`: `relationParam` emitted when set,
  omitted otherwise.
- `tests/services/layers/test_base.py::TestQuery`: the delegate-all-args expectation includes
  `relation_param`.

## 2.2 `QueryCountOperation` + `BaseLayer.count()`

**Code**
- **`operations/query/count.py`**, `class QueryCountOperation(BaseQueryOperation)`:
  ```python
  async def execute(self, query_filter: QueryFilter) -> int:
      params = {**await self._resolve_filter(query_filter), "returnCountOnly": "true"}
      return (await self._post(params))["count"]
  ```
  No `orderByFields`, `outFields` or pagination.
- Re-exported from `operations/query/__init__.py` and `archibald.operations` (same as
  `QueryOperation`; still internal per Q17).
- **`BaseLayer`**:
  - `__init__`: `self._count_op = QueryCountOperation(self)`.
  - New private `_resolve_query_filter(where, *, geometry, in_sr, spatial_rel, relation_param,
    distance, units) -> QueryFilter`: the `supports_query` check, `QueryFilter(...)`, then
    `_check_filter_capabilities`. Resolve convention (§1): raw args in, canonical filter out,
    raises if invalid. `query()` switches to it with no behavior change (same check order).
    `ids()`, `extent()`, `statistics()` and `distinct()` reuse it.
  - `count(where="1=1", *, geometry=None, in_sr=None, spatial_rel=None, relation_param=None,
    distance=None, units=None) -> int` (Q2). Filter `Args` say "See ``query()``". The
    docstring notes that ArcGIS Online honors `"relation"` and `"disjoint"` here. `Raises`
    lists every filter and capability error, one item each (1.6 convention).
  - `query()`'s `spatial_rel` docstring: AGOL hosted layers honor `"relation"` and
    `"disjoint"` only in `count()`.

**Tests**
- New `tests/operations/query/test_count.py::TestExecute`:
  - Posts `where` + `returnCountOnly="true"` to `<layer>/query`, with no `orderByFields` or
    `outFields`.
  - Returns the count, parametrized over `0` and `n` (ids `no_match`, `matches`).
  - Filter params from a geometry filter are included (one case; the serialization itself is
    covered by `TestFilterParams`).
- `tests/conftest.py`: `count_op(mock_layer)`.
- `tests/services/layers/test_base.py`:
  - New `TestResolveQueryFilter`: the `supports_query` raise and the capability cases move here
    from `TestQuery` (they now test the helper), plus a "builds the filter" case.
  - `TestQuery` keeps its delegation tests; add one asserting it goes through
    `_resolve_query_filter` only if the moved tests leave `query()`'s path uncovered (decide at
    review).
  - New `TestCount`: delegates the built `QueryFilter` to `_count_op.execute` and returns its
    value (patch `execute`). If `TestCount` and `TestIds` (2.3) end up identical in shape, merge
    them into one test parametrized over `(method, op attribute)` with `ids=`.

## 2.3 `QueryIdsOperation` + `BaseLayer.ids()`

**Code**
- **`operations/query/ids.py`**, `class QueryIdsOperation(BaseQueryOperation)`:
  ```python
  async def execute(self, query_filter: QueryFilter) -> list[int]:
      params = {**await self._resolve_filter(query_filter), "returnIdsOnly": "true"}
      return sorted((await self._post(params)).get("objectIds") or [])
  ```
  Sorted because the order isn't guaranteed (Phase 0). `null` and `[]` both become `[]`.
- Re-exported like `QueryCountOperation`.
- **`BaseLayer`**: `self._ids_op = QueryIdsOperation(self)`; `ids(where="1=1", *, ...filter)
  -> list[int]` via `_resolve_query_filter`. Docstring: ascending order; ArcGIS Online 400s on
  `"relation"` / `"disjoint"` here (use `count()`); no paging, because servers don't cap the id
  list (Enterprise documents a 1 million limit, not reached in Phase 0; Phase 7 candidate).

**Tests**
- New `tests/operations/query/test_ids.py::TestExecute`: posts `returnIdsOnly="true"` (no
  `orderByFields`); returns sorted ids, parametrized over `null` → `[]`, `[]` → `[]`, unsorted →
  sorted (ids `null`, `empty`, `unsorted`).
- `tests/conftest.py`: `ids_op(mock_layer)`.
- `tests/services/layers/test_base.py::TestIds` (or the merged parametrized test from 2.2).

## 2.4 CHANGELOG

`Unreleased` → `Added`: `count()` and `ids()` on feature and map layers, taking the same filter
as `query()`.

`relation_param` gets no entry here. `spatial_rel` and its `relationParam` rule are unreleased
geocode work with no CHANGELOG entry yet; geocode's CHANGELOG bullet (geocode 7.3) must describe
`relation_param`, not the `relationParam` kwarg from D21. Note this in the geocode plan's
progress log when 2.1 lands.

## Files touched

```
src/archibald/operations/query/_filter.py       (2.1)
src/archibald/operations/query/query.py         (2.1: _validate_extra)
src/archibald/operations/query/count.py         (new, 2.2)
src/archibald/operations/query/ids.py           (new, 2.3)
src/archibald/operations/query/__init__.py      (2.2, 2.3)
src/archibald/operations/__init__.py            (2.2, 2.3)
src/archibald/serializers/_query.py             (2.1: relationParam)
src/archibald/services/layers/base.py           (2.1–2.3)
tests/operations/query/test_filter.py           (2.1)
tests/operations/query/test_query.py            (2.1)
tests/operations/query/test_count.py            (new, 2.2)
tests/operations/query/test_ids.py              (new, 2.3)
tests/serializers/test_query.py                 (2.1)
tests/services/layers/test_base.py              (2.1–2.3)
tests/conftest.py                               (2.2, 2.3: count_op, ids_op)
CHANGELOG.md                                    (2.4)
```

## Risks

- **Filter-param repetition:** every public mode method spells out seven filter params (Q2), and
  so does `_resolve_query_filter`. That's the cost Q2 accepted; the helper keeps the logic in
  one place.
- **Similar names:** `BaseLayer._resolve_query_filter` (build + capabilities) vs
  `BaseQueryOperation._resolve_filter` (metadata validation + serialization). Different classes
  and stages, but easy to confuse; the docstrings say which stage each is.
- **ids above 1 million:** untested and unhandled. Left to Phase 7.
