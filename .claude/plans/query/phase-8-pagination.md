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
- **R1. SUPERSEDED by R1b (below): fetch ids only after page 1 overflows.** This keeps the one-request fast path,
  and the ids request replaces today's count request, so the request count doesn't change. It
  needs the OIDs of the page-1 features (G1).
  - Rejected: ids up front on every query. Simpler and a cleaner snapshot, but it adds a request
    to every small query.
- **R2. SETTLED after 8.0 (see below): carry `order_by` into the ids request** and order the result by id-list
  position, if G2 shows a non-OID `orderByFields` is honored. Otherwise a custom `order_by` keeps
  offset paging.
- **R5. SETTLED after 8.0 (see below): the ids snapshot is the source of truth.** The result is every id in the
  window (`ids[offset : offset + record_count]`), each fetched at most once and ordered by its
  position in the id list:
  - A page-1 row whose id isn't in the snapshot (deleted between the two requests) is dropped.
  - A chunk that comes back short without `exceededTransferLimit` means its rows were deleted
    after the snapshot. That's fine.
- **R6. SETTLED after 8.0 (see below): fall back to today's offset paging** when the ids path can't apply:
  - a legacy extra that changes paging itself (`resultType`, `returnExceededLimitFeatures`,
    `resultPaginationToken`; G6);
  - a custom `order_by` that ids don't honor (R2/G2).

  `count_params` and `_remaining_pages` stay for the fallback. Q7's denylist rationale is
  unchanged.
- **R7. SETTLED after 8.0 (see below): on a truncated chunk** (`exceededTransferLimit` on a chunk of at most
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

## 8.0 Findings (2026-12-04)

Script: `C:\Users\nestj1\query-captures\paging.py`. Raw captures are `raw/<server>/2NN_g*.json`
and the summary is `raw/summary_paging.txt`. Big layers: City FS BoulderHexagons (930,501),
City MS AddressPoints (70,730), AGOL Facilities (131,172). Every one has mrc 2000.

- **G1. No OID unless it's asked for, in either format.** `outFields=CAMPGUID` returns only
  `CAMPGUID` in json `attributes`. Geojson features have **no top-level `id`** either (all three
  servers, with and without geometry). The earlier `id` captures had the OID in `outFields`.
  So R1 as written needs the OID added to `outFields` on every page 1 and stripped from every
  result. That's the add/strip risk in Risks, on the fast path too. See R1b.
- **G2. ids honor a non-OID `orderByFields`** on all three (`H3INDEX`, `FULLADDR`,
  `parcel_num`, ASC and DESC). The first 4000 ids match offset paging's order exactly. Ties
  (up to 38 pairs) are broken by OID ASC in both. → R2 holds: custom `order_by` stays on the ids
  path.
- **G3. An `objectIds` query returns OID ASC order**, ignoring the request order, with or
  without `orderByFields`. → Reordering by snapshot position (R5) is required for DESC and for
  any non-OID order.
- **G4. An oversized `objectIds` list isn't rejected.** 4000–20000 ids (POST bodies up to
  ~109 KB) return mrc rows with `exceededTransferLimit: true`, and no error. → chunk size = mrc
  (or page 1's length). `objectIds` ∧ `where` intersect (50/50). `objectIds` also honors
  `resultOffset`. 2000-id chunks with full hexagon geometry weren't truncated (json or geojson),
  so R7 is still untested against heavy geometry.
- **G5. Unresolved.** The Esri docs disagree. The FeatureServer query page says "a limit of
  1 million to the number of object IDs", while the MapServer page says "no limit on the number
  of object IDs". Neither says what happens past the cap. No layer here has more than 1M rows
  (City FS has 930,501, uncapped).
- **G6. `resultType` and `returnExceededLimitFeatures` don't change an ids response** (same
  set, no flag). **But `resultOffset`/`resultRecordCount` DO page ids** (5 ids returned,
  `exceededTransferLimit: true`, all servers). → `ids_params` must drop the window (the
  `count_params` denylist already does), and the window is sliced client-side. Only
  `resultPaginationToken` is left as an R6 fallback trigger. It isn't an edit-consistency mechanism: Esri added it at 12.1 for OpenSearch, Elasticsearch and Spatiotemporal layers, to page past `max_result_window`, behind the layer flag `supportsResultPaginationToken`. None of our three layers advertises it. It is sequential (each page needs the previous token) and excludes `resultOffset`.
- **G7. Skipped.** No writable scratch layer was used. The mechanism is deterministic.

### Reusing `BaseLayer.ids()` / `QueryIdsOperation` (asked 2026-12-04)

The premise that ids need paging mostly doesn't hold: an ids request is one response regardless
of maxRecordCount (930,501 in one call). It could only need paging past the FS doc's 1M cap
(G5). Calling `ids()` from `fetch_pages` still isn't worthwhile:
1. **Layering:** `fetch_pages` is operations-layer. `ids()` is a service method that
   re-resolves and re-validates a filter `fetch_pages` already holds as params.
2. **It sorts:** `QueryIdsOperation` returns `sorted(...)`, which throws away the custom
   `order_by` that G2 shows the server honors.
3. **It drops legacy extras:** `ids()` takes only a `QueryFilter`. `gdbVersion`, `time`,
   `historicMoment` and so on in `query(**kwargs)` change which rows match, so the snapshot
   would come from a different row set than page 1. That's a correctness bug.

What *is* worth sharing: if 8.4 lands (cap paging), put one `fetch_ids(op, params)` helper in
`_pagination.py` and use it from both `fetch_pages` and `QueryIdsOperation`, so the cap
handling lives in one place. Cap paging must be OID-range (`where … AND OID > last`), not
offsets: G6 shows ids page by offset, and that would bring back the same race.

- **G3b (2026-12-05). An `objectIds` chunk sent with the same `orderByFields` comes back in
  id-list order** (a shuffled 2000-id slice from position 2000, all three servers, non-OID
  ASC/DESC and OID DESC, json and geojson). → R5 needs no reordering code and no OID in the
  output: send the order with each chunk and concatenate the chunks in order.

### Decided after 8.0 (2026-12-05, user)

- **R1b (replaces R1): on overflow, discard page 1's rows and build the whole result from the
  snapshot.** Page 1 stays the probe (the fast path is unchanged, and the OID isn't needed). Then
  ids, then every chunk including the first. This removes G1's add/strip, the `seen` set, and
  the "page-1 row not in snapshot" case. Cost: one extra mrc-row request, only on queries that
  already need N+1 requests. Chunk size = `min(len(page1), mrc)`, which already absorbs
  transfer-size trimming the way `_remaining_pages` does today.
  - Rejected: calling ids in the layer before the operation (user-raised). It costs an extra
    request on every small query, and downloads every id on a large layer even for a small
    window. `ids()` sorts and drops legacy extras, and paging would split across two layers.
    R1b gives the same snapshot, but only when paging is needed.
  - Rejected: reusing `BaseLayer.ids()`/`QueryIdsOperation` inside `fetch_pages` (see above).
- **R2: keep `orderByFields` on the ids request** (G2), and on every chunk request (G3b).
- **R5: the result is the snapshot window in snapshot order**: `ids[offset : offset + count]`,
  chunked and concatenated. No client-side reorder (G3b). A chunk that comes back short without
  `exceededTransferLimit` means rows were deleted after the snapshot, which is fine. Accepted
  edge: a row whose sort value changes between the ids request and its chunk request may move
  within its chunk, but it's still returned exactly once.
- **R6: no fallback. Reject `resultPaginationToken` in `_validate_extra`.** It isn't an
  edit-consistency mechanism (see G6). Every other legacy paging extra is harmless on the ids
  path (G6). With no fallback left, delete `count_params`, `_remaining_pages` and the
  offset-based `_fetch_parallel`.
- **R7: halve and retry** a chunk that comes back with `exceededTransferLimit`, recursively,
  and raise `TruncatedResponseError` (a `ServiceError` subclass; amended 2026-12-05, user) at a
  single id. This is a guard, not the expected path (G4 couldn't trigger it).
- **8.4: docs only.** Note the FS docs' 1M ids cap in `ids()` and `query()`. No cap-paging code
  and no `fetch_ids` helper. *Amended 2026-12-05 (user): a `fetch_ids` guard that raises
  `TruncatedResponseError` on a flagged ids response; still no cap paging (see 8.4).*

## 8.1 IDs-first `fetch_pages`

**Code** (`_pagination.py`, `query.py`)
- `ids_params(params) -> dict`: page-1 params minus the window (`resultOffset`,
  `resultRecordCount`) and the output-shaping keys (`outFields`, `returnGeometry`, `outSR`, the
  geometry-shaping set), plus `returnIdsOnly=true` and `f=json`. Keeps `orderByFields` (R2) and
  every filter/version/time param. This is today's `count_params` denylist minus
  `orderByFields`, plus `outFields`, under one private set.
- `fetch_pages(op, params)`:
  1. Page 1 as today. Return it if there's no overflow or the window is already filled.
  2. `ids = (await op._post(ids_params(params))).get("objectIds") or []`, then slice it to the
     window client-side (G6: never send the window on the ids request).
  3. Chunk size = `min(len(page1), max_record_count)`.
  4. Fetch the chunks in parallel. Each chunk request is page 1's params minus the window,
     plus `objectIds`. Concatenate in chunk order (R5).
- Delete `count_params`, `_remaining_pages` and offset `_fetch_parallel`. `_fetch_parallel`
  becomes chunk-based.
- `_validate_extra`: reject `resultPaginationToken` with a message that `query()` already pages
  consistently (R6).
- Docstrings: `fetch_pages` describes the snapshot guarantee. `query()`'s docstring gets one line:
  results reflect a single point in time even while the layer is edited.

**Tests** (`tests/operations/query/test_pagination.py`, `test_query.py`)
- Fast path unchanged (one request).
- Overflow → ids request (params: `returnIdsOnly`, ordering kept, window/output keys dropped),
  then chunk requests with `objectIds`, `orderByFields`, no offset. Page 1's rows aren't in the
  result. Parametrized over geojson/json.
- Window slicing: `result_offset` / `result_record_count` over the id list.
- **The race, as regression tests:** a page-1 row missing from the id list (deleted) → not
  returned; a short chunk → no error, no duplicate.
- `resultPaginationToken` in extra → `InvalidParameterError` (type + message).
- Remove the `count_params` / `_remaining_pages` tests.
- Extend `make_paging_side_effect` to answer ids and `objectIds` requests rather than adding a
  second builder. Flag it if the side effect grows past a lookup on the request's mode keys.

## 8.1b Chunk errors (added 2026-12-05, user)

**Problem (released in v1.3.0's `_fetch_parallel` too):** anyio 4 task groups always wrap a
child's exception in an `ExceptionGroup`, so a failed chunk surfaces from `query()` as an
`ExceptionGroup`, not the `ArchieError` (or `httpx` error) `_request` raised. `except
ServiceError` around `query()` misses it.

**Code:** in `_fetch_chunks`, each task catches its own exception, keeps the first, and cancels
the scope. After the group exits, the first exception is re-raised with its original type and an
`add_note` naming the chunk (index of total, first–last id, the layer's query endpoint).
Fail-fast: no partial result.
- Rejected: wrapping in a new `ServiceError` (loses `NotFoundError`/`AuthorizationError` types).
- Rejected: applyEdits-style partial results. Reads have nothing to reconcile, and a partial
  result would make `_diff` classify missing rows as adds, which is the Phase 8 bug.
- Deferred: transient retry (5xx/timeouts). It's a client-wide policy (`ArchieClient`), not a
  paging one.

**Tests:** a failing chunk → `query()` raises the original type (type + message), not an
`ExceptionGroup`, and the note names the chunk.

**CHANGELOG (8.5):** its own `Fixed` entry.

## 8.2 `upsert`/`sync` regression

**Code:** none expected. `_diff` goes through `query()`. Confirm at review that `_diff`'s
`out_fields` includes the OID, so G1's internal add/strip is a no-op there.

**Tests:** one `test_feature_layer.py` test that `_diff` makes no add for a row the offset path
would have skipped. Mock at the `QueryOperation` boundary with an overflowing first page and an
id list. If that needs more than one `client.post` side effect, flag it: a pagination unit test
may already cover it.

## 8.3 Truncated-chunk handling

**Code:** in the chunk fetch, `exceededTransferLimit` on a chunk → halve and retry, recursively
(R7). Halves of a contiguous slice keep snapshot order. `TruncatedResponseError` (a
`ServiceError` subclass taking a message, so 8.4 can reuse it; amended 2026-12-05, user) at a
single id, naming the layer and the id and how to shrink the output.

**Tests:** a chunk truncated once → split → all rows, in order; a single-id chunk truncated →
raises (type + message).

## 8.4 ids cap guard (amended 2026-12-05, user: was docs only)

**Code:** `fetch_ids(op, params) -> list[int]` in `_pagination.py` sends the ids request and
raises `TruncatedResponseError` when the response sets `exceededTransferLimit`, instead of
returning a partial list. `fetch_pages` and `QueryIdsOperation.execute` both call it, so a
flagged cap can't silently drop rows from `query()` (and so from `_diff`) or from `ids()`. If a
layer past the cap ever shows up, OID-range paging goes inside `fetch_ids` alone.
- Not caught: a server that truncates the ids list without the flag (needs a count request).
- Deferred: cap paging itself (unknown server behavior past 1M, and keyset paging can't keep a
  custom `order_by` without per-type `where` comparisons).

**Docs:** `ids()` and `query()` docstrings: FeatureServer docs state a 1M limit on ids responses
(MapServer docs say there is none; behavior past it is undocumented), and a flagged cap raises
`TruncatedResponseError`.

**Tests:** a flagged ids response raises `TruncatedResponseError` (type + message) from `query()`
on overflow and from `ids()`.

## 8.4b Aggregate truncation raises `TruncatedResponseError` (added 2026-12-05, user)

**Code:** `fetch_aggregate_pages` raises `TruncatedResponseError` instead of `LayerCapabilityError`
when an aggregated query is truncated on a layer that can't page aggregates. The layer can run
`distinct()`/`statistics()`; only an oversized result fails, so it's a truncated response, not a
missing capability. One type now covers every "cut short, can't fetch the rest" case. Free to
change: `distinct()`/`statistics()` are unreleased. Docstrings (`distinct()`, `statistics()`, both
operations) and the usage guide follow.

**Tests:** the existing `fetch_aggregate_pages` truncation test expects the new type.

## 8.5 CHANGELOG

`Unreleased` → `Fixed`: `query()` (and through it `upsert()`/`sync()`) no longer skips or repeats
rows when the layer is edited while results are paged. It pages by object id, so results reflect
one point in time; previously a delete during paging could make `upsert()` add a duplicate
feature. Plus a `Changed` entry: `query()` rejects the `resultPaginationToken` kwarg. Plus an `Added`
entry: `TruncatedResponseError`, raised when a single row's response is still truncated (8.3).

## 8.6 Merge `feat/query` → `next-minor`

Moved from 6.6. Full suite (`uv run pytest`, plus `--trio`), smoke script on City FS, City MS and
AGOL, then merge `--no-ff`.

## Files touched

```
src/archibald/operations/query/_pagination.py      (8.1, 8.3, 8.4)
src/archibald/operations/query/ids.py              (8.4: use fetch_ids)
src/archibald/exceptions.py                        (8.3: TruncatedResponseError)
src/archibald/__init__.py, docs/api/exceptions.md  (8.3: export + reference)
src/archibald/operations/query/query.py            (8.1: resultPaginationToken rejection)
src/archibald/services/layers/base.py              (8.1, 8.4: docstrings)
tests/operations/query/test_pagination.py          (8.1, 8.3)
tests/operations/query/test_query.py               (8.1)
tests/services/layers/test_feature_layer.py        (8.2)
tests/helpers.py                                   (make_paging_side_effect)
scripts/smoke_test_query_modes.py                  (8.6: a paged query() check, if missing)
CHANGELOG.md                                       (8.5)
```

## Risks

- **Mock growth** in `make_paging_side_effect` (page 1, ids, chunks, retries). If it turns into a
  fake server, stop and propose a small in-memory fake layer for paging tests instead.
- **Big id lists:** an unwindowed overflow downloads every matching id (~7 MB at 930k). That's
  acceptable next to the features themselves; a windowed query still downloads the full list,
  since the window can't go on the ids request (G6).
- **Untested servers:** G3b (chunk order) is verified on 11.5 and AGOL only. A server that
  ignores `orderByFields` on `objectIds` would return chunks in OID order. No guard is planned.
