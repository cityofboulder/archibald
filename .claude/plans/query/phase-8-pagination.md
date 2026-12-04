# Query Phase 8 (IDs-first pagination): detailed plan, rev 1

> **For future chats:** this is the detailed plan for Phase 8 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 7 merges into `feat/query` first. Phase 8 (`feat/query-paging`, off `feat/query`) makes
feature paging consistent under concurrent edits. The trunk then merges into `next-minor` (8.6,
moved from 6.6).

- **The bug (released).** `fetch_pages` sends page 1 (`orderByFields=<OID> ASC`), then a count,
  then parallel `resultOffset` pages. Offsets are positions, not keys, so the result is only
  consistent if nobody edits the layer while it's paging:
  - **A delete** during paging shifts later rows left. The row that crosses a page boundary is
    **skipped**.
  - **An insert** with an OID below the current boundary shifts rows right. The boundary row
    comes back **twice**. OIDs aren't guaranteed to increase: enterprise geodatabases hand out
    OID blocks per session.
  - **`upsert`/`sync`** (`FeatureLayer._diff` → `query()`): a skipped existing row has no key
    match, so it's classified as an **add**, which creates a duplicate feature. A twice-returned
    row gives `deletes_df` a duplicate row.

  It needs a concurrent writer, so it's rare. But it's silent, and a sync job against a live
  editing layer is exactly where it happens.
- **Evidence already captured** (`C:\Users\nestj1\query-captures\raw`):
  - `returnIdsOnly` honors `orderByFields=<OID> DESC` on City FS, City MS and AGOL
    (`006`/`053`/`097_ids_orderby_desc.json`).
  - `f=geojson` features carry a top-level `id` (`agol/129_page_geojson_0.json`,
    `city_fs/038_page_geojson_0.json`).
  - ids are uncapped up to 930,501 (City FS, Phase 0). Enterprise documents a 1M limit
    (unverified).
  - No short middle pages on any server in either format (Phase 0, 0.2).
  - `supportsPagination: false` only on raster layers, which have no OID (Phase 0, 0.2).
- **Folded in from the Phase 7 scoping (2026-12-04):** `supportsPagination` handling is moot,
  because id chunks don't use `resultOffset`. Per-page truncation detection becomes 8.3. The ids
  cap becomes 8.4.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`fix(query): ...`, `refactor(query): ...`, `test(query): ...`, `docs(changelog): ...`).

## Decisions

- **R3. DECIDED 2026-12-04 (user):** this is Phase 8 of the query feature, on the trunk, before
  the `next-minor` merge. It isn't a separate feature.
- **R4. DECIDED (follows from R3):** it lands through `next-minor`, not as a `fix/` on `main`.
  The code it touches exists only after the Phase 1 restructure.
- **R1. PROPOSED: fetch ids only after page 1 overflows.** This keeps the one-request fast path,
  and the ids request replaces today's count request, so the request count doesn't change. It
  needs the OIDs of the page-1 features (G1).
  - Rejected: ids up front on every query. Simpler and a cleaner snapshot, but it adds a request
    to every small query.
- **R2. PROPOSED: carry `order_by` into the ids request** and order the result by id-list
  position, if G2 shows a non-OID `orderByFields` is honored. Otherwise a custom `order_by` keeps
  offset paging.
- **R5. PROPOSED: the ids snapshot is the source of truth.** The result is every id in the
  window (`ids[offset : offset + record_count]`), each fetched at most once and ordered by its
  position in the id list:
  - A page-1 row whose id isn't in the snapshot (deleted between the two requests) is dropped.
  - A chunk that comes back short without `exceededTransferLimit` means its rows were deleted
    after the snapshot. That's fine.
- **R6. PROPOSED: fall back to today's offset paging** when the ids path can't apply:
  - a legacy extra that changes paging itself (`resultType`, `returnExceededLimitFeatures`,
    `resultPaginationToken`; G6);
  - a custom `order_by` that ids don't honor (R2/G2).

  `count_params` and `_remaining_pages` stay for the fallback. Q7's denylist rationale is
  unchanged.
- **R7. PROPOSED: on a truncated chunk** (`exceededTransferLimit` on a chunk of at most
  `maxRecordCount` ids, so the server cut it for transfer size), **halve and retry**
  recursively, and raise `ServiceError` at a single id. Rejected: raising right away. Heavy
  geometry is exactly when halving works.

## Open questions → 8.0 probes

Scripts go in `C:\Users\nestj1\query-captures\` (`paging.py`), on City FS, City MS and AGOL, as in
Phase 0.

- **G1.** With `f=json` and `outFields` leaving out the OID, does each server put the OID in
  `attributes` anyway? If not, `fetch_pages` adds the OID to `outFields` internally and strips
  it from the attributes when the caller didn't ask for it. `QueryResult.to_frame` builds
  columns from the attributes, so it would otherwise leak. Also confirm the geojson `id` on FS
  and MS.
- **G2.** Does `returnIdsOnly` honor a non-OID `orderByFields` (`ADDRESS ASC`, `ADDRESS DESC`), and
  how are ties ordered? Compare with the order offset paging returns for the same `order_by`.
- **G3.** In what order does an `objectIds` query return rows: request order or OID order?
  R5 reorders either way; this decides whether that's a no-op.
- **G4.** The largest `objectIds` list per POST each server accepts (`maxRecordCount` is
  1000–5000 here). Also: does `objectIds` combined with `where` and a spatial filter behave as an
  intersection?
- **G5.** The ids cap: a layer above 1M rows, or an Esri doc stating the behavior
  (`exceededTransferLimit` on an ids response? a 400? silent truncation?). Decides 8.4.
- **G6.** Whether `resultType=standard` / `tile` or `returnExceededLimitFeatures=false` change
  the ids response at all. If not, they can stay on the ids path instead of forcing the fallback.
- **G7.** Reproduce the race once by deleting a row on a scratch layer between page 1 and page 2,
  if a writable layer is available. This confirms the skip before claiming it in the CHANGELOG.
  Optional; the mechanism is deterministic.

## Current state (`feat/query` after Phase 7)

- `_pagination.py`: `fetch_pages(op, params)` (page 1 → `count_params` count → `_remaining_pages`
  → `_fetch_parallel`), `fetch_aggregate_pages`, `count_params` (denylist), `_exceeded_transfer_limit`.
- `QueryOperation.execute` builds params via `_build_params` (filter, `feature_params`, default
  `orderByFields=<OID> ASC` or `order_by`, window, legacy `extra`), then `fetch_pages`.
- `QueryIdsOperation` sends `filter + returnIdsOnly` and sorts; `ids()` is uncapped.
- `FeatureLayer._diff` → `self.query(out_fields=[OID, *keys], return_geometry=False)`.
- Tests: `tests/operations/query/test_pagination.py` (`make_paging_side_effect(first_page=)`,
  `_remaining_pages` pure tests), `test_query.py`.

## 8.0 Discovery (no code)

G1–G7 above. Record the results in this file under a `## 8.0 Findings` section, then settle R1,
R2, R6 and R7 with the user before 8.1.

## 8.1 IDs-first `fetch_pages`

**Code** (`_pagination.py`; shape depends on 8.0)
- `ids_params(params) -> dict`: the request as `count_params` builds it, but with
  `returnIdsOnly`, and keeping `orderByFields` (R2). Shares `count_params`'s denylist, minus
  `orderByFields`, via one private set, so the two can't drift.
- `fetch_pages(op, params, *, oid_field)`:
  1. Page 1 as today. Return it if there's no overflow or the window is already filled.
  2. If R6's fallback applies, use today's path.
  3. `ids = (await op._post(ids_params(params))).get("objectIds") or []`, then slice to the window.
  4. `seen` = page-1 OIDs (geojson `id`; json `attributes[oid_field]`, G1).
  5. Remaining ids in chunks of `max_record_count`, fetched in parallel (`_fetch_parallel`
     generalized to take per-chunk extra params). Each chunk keeps page 1's params, minus
     `resultOffset`/`resultRecordCount`, plus `objectIds`. `gdbVersion`/`time` change values,
     not just membership, so the filter params stay.
  6. Merge, drop ids not in the snapshot, order by position (R5).
- `QueryOperation.execute` passes `oid_field` (it already resolves it for the default order). If
  G1 needs it, the internal OID column is added to `outFields` and stripped here.
- Docstrings: `fetch_pages` describes the snapshot guarantee. `query()`'s docstring gets one line:
  results are consistent with a single point in time even while the layer is edited.

**Tests** (`tests/operations/query/test_pagination.py`)
- Fast path unchanged (one request).
- Overflow → ids request (params: `returnIdsOnly`, ordering kept, output keys dropped), then
  chunk requests with `objectIds` and no offset. Parametrized over geojson/json page 1 (ids).
- Window slicing: `result_offset` / `result_record_count` over the id list.
- **The race, as regression tests** (ids): an id list missing a page-1 row (deleted) → dropped;
  a short chunk → no error, no duplicate; a page-1 row also in a chunk → fetched once.
- Fallback paths (R6) still use offsets.
- Extend `make_paging_side_effect` to answer ids and `objectIds` requests rather than adding a
  second builder. Flag it if the side effect grows past a lookup on the request's mode keys.

## 8.2 `upsert`/`sync` regression

**Code:** none expected. `_diff` goes through `query()`. Confirm at review that `_diff`'s
`out_fields` includes the OID, so G1's internal add/strip is a no-op there.

**Tests:** one `test_feature_layer.py` test that `_diff` makes no add for a row the offset path
would have skipped. Mock at the `QueryOperation` boundary with an overflowing first page and an
id list. If that needs more than one `client.post` side effect, flag it: a pagination unit test
may already cover it.

## 8.3 Truncated-chunk handling

**Code:** in the chunk fetch, `exceededTransferLimit` on a chunk → halve and retry (R7).
`ServiceError` at a single id, naming the layer and the id.

**Tests:** a chunk truncated once → split → all rows; a single-id chunk truncated → raises
(type + message).

## 8.4 ids cap (depends on G5)

- If servers signal the cap (`exceededTransferLimit` on the ids response): `ids()` and
  `fetch_pages` page ids by OID range (`where=(<filter>) AND <OID> > <last>`, ordered by OID).
  This applies only with OID ordering; a custom `order_by` beyond the cap falls back (R6).
- If servers truncate silently: compare `len(ids)` with a count only when `len(ids)` reaches the
  documented cap.
- If G5 finds nothing: document the 1M limit in `ids()` and drop this bullet.

## 8.5 CHANGELOG

`Unreleased` → `Fixed`: `query()` (and through it `upsert()`/`sync()`) no longer skips or repeats
rows when the layer is edited while results are paged. It pages by object id, so results reflect
one point in time; previously a delete during paging could make `upsert()` add a duplicate
feature. Plus an `ids()` entry if 8.4 lands.

## 8.6 Merge `feat/query` → `next-minor`

Moved from 6.6. Full suite (`uv run pytest`, plus `--trio`), smoke script on City FS, City MS and
AGOL, then merge `--no-ff`.

## Files touched

```
src/archibald/operations/query/_pagination.py      (8.1, 8.3, 8.4)
src/archibald/operations/query/query.py            (8.1: oid_field, G1 strip)
src/archibald/operations/query/ids.py              (8.4, if needed)
tests/operations/query/test_pagination.py          (8.1, 8.3, 8.4)
tests/services/layers/test_feature_layer.py        (8.2)
tests/helpers.py                                   (make_paging_side_effect)
scripts/smoke_test_query_modes.py                  (8.6: a paged query() check, if missing)
CHANGELOG.md                                       (8.5)
```

## Risks

- **G1 strip logic** touches result shape. If the internal OID leaks, every paged `to_frame()`
  gains a column. A test must pin it for both formats.
- **Mock growth** in `make_paging_side_effect` (page 1, ids, chunks, retries). If it turns into a
  fake server, stop and propose a small in-memory fake layer for paging tests instead.
- **Custom `order_by`** may stay on offset paging (G2), so it keeps the race. Document that if so.
- **Request size:** `objectIds` lists of 5000 ids in a POST body. G4 decides the chunk size; it
  may need to be smaller than `maxRecordCount`.
