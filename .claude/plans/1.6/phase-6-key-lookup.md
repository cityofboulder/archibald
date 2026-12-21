# 1.6.0 Phase 6 (key-lookup): detailed plan, rev 9

> **For future chats:** the plan for Phase 6 only. The overview and progress log are `.claude/plans/1.6-plan.md`.
> Resume at the first unchecked Phase 6 bullet there.

## Context

`upsert` and `sync` read every feature in the layer, then compare keys as strings. That's slow on large layers
(21 rows into 196k features took about 99 requests). It's also wrong: a key written differently on each side
(a datetime vs epoch ms, `abcd` vs `{ABCD}`) never matches, so the row is added again as a duplicate.

Phase 6 fixes both:

1. Convert the keys on both sides to the values the write would send, so equal keys compare equal.
2. Query only the incoming keys, in batches (`upsert`; `sync` still reads everything to find deletes).
3. Refuse keys that can't find their feature again (unsupported type, null, unconvertible, changed by the
   conversion, duplicated) before anything is written.

- **Branch:** `feat/1.6-key-lookup`, cut from the trunk `feat/1.6`.
- **Public API:** none. `Layer.time_zone()` and W2 are Phase 7 (R16-2).
- **Per bullet:** code → review → tests → review → commit when told.

| Bullet | Does |
|---|---|
| 6.3 | Convert and check the incoming keys (done) |
| 6.4 | Narrow the key types to an allow-list (D25) |
| 6.5 | Build the `where` clause for a batch of keys |
| 6.6.1 | `_diff` matches on converted keys (still reads every feature) |
| 6.6.2 | `_query_keys`: the batched key lookup |
| 6.6.3 | `find_deletes`: `upsert` reads only its keys |
| 6.7 | Docstrings, user guide, CHANGELOG |
| 6.8 | ~~Draft the W2 issue for 1.6.1~~ superseded: W2 ships in 1.6.0 as Phase 7 |

6.6 is planned below (D28–D33 accepted 2026-12-18, D34 2026-12-20).

## Decisions

### Accepted

| ID | Decision |
|---|---|
| D1 | Batch the lookup in `_diff`: at most 1,000 values per query across all key fields (AGOL rejects ~4,000; Oracle caps a list at 1,000) |
| D7 | A small `upsert` costs one lookup request |
| D8 | Non-editable keys (OBJECTID, GlobalID, read-only) are allowed, but every row must match |
| D9 | Integer keys with a fractional part are refused |
| D10 | String keys longer than the field are refused |
| D11 | `canonicalize_keys` (`serializers/_keys.py`) converts and lists problems; `Layer._resolve_keys` raises |
| D12 | Non-ISO Date strings are refused |
| D13 | One error lists every bad key, per field, with up to 5 examples |
| D14 | Duplicates are found with `DataFrame.duplicated` on the converted keys |
| D15 | `_diff` calls `_resolve_keys` now; matching changes in 6.6 |
| D16 | Domain names are translated once, in `upsert` and `sync` |
| D17 | The clause may fetch extra features, never miss one; 6.6's exact match on converted keys drops the extras |
| D25 | Key fields must be SmallInteger, Integer, BigInteger, OID, String, GUID, GlobalID, DateOnly or Date. Double, Single, TimeOnly and TimestampOffset are refused with the other unsupported types (user, 2026-12-18) |
| D26 | Every Date key is looked up with a range ±14 h around its UTC wall time, so the lookup needs no time zone (user, 2026-12-18) |
| D20 | Overlapping Date ranges on one field merge into one `BETWEEN` (1,000 separate ones nest AGOL's SQL too deeply) |
| D21 | `key_where_clause(keys, fields) -> str` is a pure function in `serializers/_keys.py`; its tests need no mocks |
| D27 | Range ends are whole seconds, start floored and end ceiled, so `validate_date_literals` accepts them and a `precision: 1` key stays inside |

Date keys round to the second unless the field has `"precision": 1` (R16-1). D2–D6 and D18–D24 were dropped by
D25 and D26.

## Where we stand (`feat/1.6-key-lookup` @ `47e8ac3`)

- `serializers/_keys.py`: `canonicalize_keys(df, fields)` converts keys and lists problems;
  `key_where_clause(keys, fields)` renders them (6.5).
- `services/layer.py`: `_resolve_keys` (:1611) refuses unsupported types and bad values and returns the converted
  keys; `_diff` (:1466) calls it but ignores the result, queries every feature and matches with `_composite_key`
  (:1444). `upsert` (:957) and `sync` (:907) both call `_diff` and use its three frames.
- `query()` returns a small result in one request; it pages only when the server says the transfer limit was
  exceeded. `fetch_all_or_raise` (`errors.py:158`) runs reads together, first failure cancels the rest.
- `TestDiff` (`tests/services/test_layer.py:2052`): 8 tests, 5 patch `objectid_field`, `query` and a `MagicMock`
  result inline, on String fields only. `TestDiffWhileEdited` (`tests/integration/test_feature_layer.py:90`)
  drives `_diff` through respx; its route ignores `where`.

## 6.3–6.5 (done)

- 6.3: `canonicalize_keys`, `Layer._resolve_keys`; `upsert` and `sync` recode domain names before `_diff`.
- 6.4: key types narrowed to the allow-list (D25); `round_time_only` removed.
- 6.5: `key_where_clause`, with `IN` lists and merged ±14 h Date ranges (D20, D26, D27).

## 6.6 `_diff`: lookup and match

### Decisions

- **D28. Batch by rows.** Each batch holds `1000 // width` incoming rows, where `width` counts 1 per key field
  and 2 per Date key field (a range is two values). A one-field Integer key gives 1,000 rows a batch; Integer
  plus Date gives 333. *Alternative:* count the values in each built clause and pack batches to the limit;
  fewer batches for composite keys with repeated values, but the batching then depends on the clause text.
- **D29. `_diff` takes `find_deletes: bool`, keyword-only.** `sync` passes True and queries every feature;
  `upsert` passes False, queries only its keys, and gets an empty deletes frame. *Alternative:* two methods; they
  would share everything but the query.
- **D30. An incoming row that matches more than one feature raises before any write.** The error lists up to 5
  keys with their OBJECTIDs. Layer duplicates no incoming row matches are left alone by `upsert` and deleted by
  `sync`, as unmatched features. These duplicates are often what 1.5's string matching left behind, so the
  error tells the caller which features to clean up. *Alternatives:* update every matching feature; keep
  today's silent last-wins.
- **D31. Features returned by two batches are kept once,** by OBJECTID. Composite keys and wide Date ranges can
  return the same feature from more than one batch.
- **D32. Layer features with a null key never match.** `sync` deletes them, since `df` can't hold a null key.
- **D33. An empty `df` sends no lookup from `upsert`.** `sync` still reads everything and deletes it, as today.
- **D34. Matching is inline in `_diff`** (user, 2026-12-20, after review of the first code's `match_keys`). The
  layer's keys go through `canonicalize_keys`, problem lines ignored: they don't apply to the layer (null keys
  don't match, D32; duplicates matter only when a row matches them, D30). An inner `merge` with the incoming keys
  on `key_fields` gives each row its OBJECTIDs. Incoming keys have no nulls, so a null layer key matches nothing
  with no extra code (D32).

### What `_diff` does

1. Resolve: `keys = await self._resolve_keys(df, key_fields)` (done in 6.3).
2. Read `[oid, *key_fields]`, no geometry: every feature (`sync`), or only the keys' batches (`upsert`).
3. Convert the layer's keys: `canonicalize_keys`, indexed by OBJECTID (D34).
4. Match: inner `merge` of `keys` and the layer's keys; each row gets 0, 1 or more OBJECTIDs.
5. Refuse: a row with more than one raises, up to 5 keys with their OBJECTIDs (`_check_multiple_matches`, D30);
   a row with none raises when a key field is OID, GlobalID, or not editable by the write's rule
   (`fields.filter(editable=True)`, so a field with no `editable` entry counts as not editable)
   (`_check_unmatched_keys`, D8; user, 2026-12-20).
6. Split: adds are rows with none; updates are rows with one, OBJECTID set; deletes (`sync` only) are features no
   row matched, raw values, OBJECTID then key fields, as today.

### 6.6.1 Match on converted keys

`_diff` does steps 1 and 3–6, still reading every feature with one `query()`. Adds `_check_multiple_matches` and
`_check_unmatched_keys`, removes `_composite_key`. Fixes keys written differently; no change to the requests sent.

Tests:

- `tests/conftest.py`: `diff_layer` (`feature_layer` with `fields` patched to `key_fields_result`,
  `objectid_field` to `"OBJECTID"`); `stub_diff_query`, a factory that patches `query` to return a
  `create_autospec(QueryResult)` whose `to_frame` gives the rows passed, whatever the `where` (D17). Replaces
  `diff_fields` and `diff_query`, so `make_fields_result` (no `editable` entry) no longer feeds `_diff` tests.
- `TestDiff`, rewritten on those fixtures:
  - Adds, updates with their OBJECTID, deletes.
  - The layer's keys are converted too: a Date datetime matches its epoch ms (the other forms are covered by
    `TestCanonicalizeColumn`).
  - A composite key needs every field to match.
  - D30 raises naming the key and both OBJECTIDs; a layer duplicate no row matches is deleted, no raise.
  - D32: a null-key feature matches nothing and is a delete.
  - An OBJECTID key updates; an unmatched one raises (D8 wiring).
  - Kept: deletes' column order; the query asks for OBJECTID then key fields (once when OBJECTID is the key);
    raises before querying on a null key.
- `TestCheckUnmatchedKeys` (D8 rule, no mocks): raises for OID, GlobalID even when reported editable, read-only,
  and no `editable` entry; names only the unwritable fields of a composite key; no raise for an editable key or
  when every row matched.

### 6.6.2 `_query_keys`

`Layer._query_keys(keys, out_fields) -> pd.DataFrame`: splits `keys` into batches (D28), runs one
`query(key_where_clause(...), ...)` per batch through `fetch_all_or_raise`, concatenates, drops repeated
OBJECTIDs (D31). No query when `keys` is empty (D33). Not called yet.

Tests (`TestQueryKeys`, on `diff_layer`):

- Each query's `where` is `key_where_clause`'s clause for its batch.
- 1,001 Integer keys send two queries; 334 Integer + Date rows send two (D28).
- Empty keys send none.
- A feature returned by two batches is kept once (D31).

### 6.6.3 `find_deletes`

`_diff(df, key_fields, *, find_deletes)` (D29): True reads every feature and returns deletes; False reads with
`_query_keys` and returns an empty deletes frame without working one out. `sync` passes True, `upsert` False.

Tests:

- `TestDiff`: `find_deletes=False` sends the key clause and returns no deletes. True sending no `where` is the
  existing query-fields test; an empty `df` sending no query is `TestQueryKeys`'.
- `TestEditWrappers` (parametrized): `upsert` passes `find_deletes=False`, `sync` True.
- `tests/integration/test_feature_layer.py`: D7, a 3-row `_diff(..., find_deletes=False)` makes one query
  request, whose `where` is the key clause (`TestDiffLookup`). `TestDiffWhileEdited` passes `find_deletes=True`.

**Done when (each bullet):** its tests pass, pyright is clean on `layer.py` (the two old errors go with
`_composite_key` in 6.6.1), and the full suite passes before commit.

## 6.7 Docs

Docstrings for `upsert`, `sync`, `_diff`. User guide § Upsert: supported key types, lookup cost, which keys are
refused, non-editable keys. CHANGELOG: `### Changed` refused key types and values, and the filtered lookup;
`### Fixed` keys that used to duplicate.

## Risks

- Callers whose upserts "worked" by adding duplicates, or that key on a now-refused type, get errors. Intended:
  loud, before any write (R16-4, CHANGELOG `### Changed`). Layers that 1.5 filled with duplicates raise (D30)
  until cleaned up.
- Each batch is its own snapshot. A key edited on the layer between two batches can be missed and re-added, as
  with any edit made during an upsert.
- A Date-only key on dense data fetches up to 28 h of features per key. Still far fewer than today's full scan;
  a composite key's other fields narrow it.

## Out of scope

- `Layer.time_zone()`, the Windows → IANA table, per-field time references (Phase 7, with W2).
- Rounding values on write (writes go as given).
- Reading naive datetimes in the layer's zone (2.0).

## Reference: server findings

Captures in gitignored `discovery/upsert-sync-perf/` and `discovery/date-coercion/`.

- **F1** Date literals are read in the layer's declared zone; UTC when none. Responses are UTC epoch ms.
- **F2** Any GUID form matches; AGOL returns them lowercase without braces.
- **F4** AGOL fails above ~4,000 `IN` values per clause; Enterprise took 20,000; Oracle caps a list at 1,000.
- **F5** DateOnly takes `DATE '…'` literals.
- **F6** The time reference is only in the layer JSON, not the service.
- **F7** Pre-11.4 servers give only a Windows zone name, and read literals in it.
- **F8** Editor-tracking fields can have their own reference in `editFieldsInfo` (UTC beside a Denver layer).
