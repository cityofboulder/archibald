# 1.6.0 Phase 6 (key-lookup): detailed plan, rev 7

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
- **Public API:** none. `Layer.time_zone()` moved to 1.6.1 with W2 (R16-2).
- **Per bullet:** code → review → tests → review → commit when told.

| Bullet | Does |
|---|---|
| 6.3 | Convert and check the incoming keys (done) |
| 6.4 | Narrow the key types to an allow-list (D25) |
| 6.5 | Build the `where` clause for a batch of keys |
| 6.6 | `_diff`: batched lookup, convert the layer's keys, match |
| 6.7 | Docstrings, user guide, CHANGELOG |
| 6.8 | Draft the W2 issue for 1.6.1 (the user posts it) |

6.6 is re-planned after 6.5 is committed.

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

## Where we stand (`feat/1.6-key-lookup` @ `532cc44`)

- `serializers/_keys.py`: `canonicalize_keys(df, fields)` returns the converted keys and problem lines. It still
  has branches for Single, TimestampOffset and TimeOnly, which 6.4 removes.
- `services/layer.py`: `_resolve_keys` (:1611) refuses Geometry, Blob, Raster and XML keys by name (:1644), then
  bad values; `_diff` (:1466) calls it, then still matches with `_composite_key` (:1444).
- `serializers/_temporal.py`: `round_time_only` is used only by `_keys.py`.
- `query()` runs `validate_date_literals` on every `where` (`operations/query/base.py:131`): whole-second
  literals only, keywords per type.

## 6.3 Convert and check the incoming keys (done)

`canonicalize_keys` and `Layer._resolve_keys`; `upsert` and `sync` recode domain names before `_diff`. Tests in
`tests/serializers/test_keys.py` and `TestResolveKeys`.

## 6.4 Narrow the key types (D25)

**Code.**
- `Layer._resolve_keys`: replace the refused-type set with the allow-list. The error names the unsupported key
  fields and lists the supported types.
- `_canonicalize_column`: drop the Single, TimestampOffset and TimeOnly branches; `canonicalize_keys`' docstring
  follows.
- `_temporal.py`: remove `round_time_only` (no caller left).

**Tests.**
- `TestResolveKeys`: the refused-type cases cover one newly refused type of each kind (Double, TimeOnly) beside
  the existing Geometry and XML cases; match the new message.
- `tests/serializers/test_keys.py` and its fixtures: drop the Single, TimeOnly and TimestampOffset cases.
- `tests/serializers/test_temporal.py`: drop the `round_time_only` tests.

**Done when:** tests pass, pyright is clean on `layer.py`, `_keys.py` and `_temporal.py`, and the full suite
passes before commit.

## 6.5 The key `where` clause

**Code.** `key_where_clause(keys, fields)` in `serializers/_keys.py` renders the converted keys from
`canonicalize_keys`. One predicate per key field, AND-ed. Nothing calls it until 6.6.

| Type | Predicate |
|---|---|
| Integer types, OID | `f IN (5, 6)` |
| String | `f IN ('O''Brien')` |
| GUID, GlobalID | `f IN ('{ABCD-…}')` |
| DateOnly | `f IN (DATE '2024-03-05')` |
| Date | `(f BETWEEN TIMESTAMP '2024-03-04 23:45:30' AND TIMESTAMP '2024-03-06 03:45:31' OR …)`, merged (D20, D26, D27) |

A range counts as two values toward D1's 1,000; 6.6 sizes the batches.

**Tests.** `tests/serializers/test_keys.py`, `TestKeyWhereClause`: one case per row of the table; quote escaping;
a composite key AND-s two predicates; overlapping ranges merge, separate ones don't; a `precision: 1` key with ms
gets whole-second ends; every clause passes `validate_date_literals`.

**Done when:** tests pass, pyright is clean on `_keys.py`, and the full suite passes before commit.

## 6.6 `_diff`: lookup and match

Re-planned after 6.5. What's settled:

- `upsert` queries each batch of keys (D1) with `key_where_clause`; `sync` still queries everything.
- The layer's raw keys go straight through `canonicalize_keys`: the coercers already accept the server's values, so
  no `parse_dtypes` step. Null layer keys are dropped.
- Match with `merge` on the key columns; `_composite_key` goes away.
- Unmatched rows on a non-editable key raise before any write (D8).
- **Open:** two layer features with the same key. Today the last one wins silently.
- **Tests:** rework `TestDiff`. Each test patches `objectid_field`, `query` and a `to_frame` mock inline (user,
  2026-12-18: too much mocking); move the setup into fixtures, or a mocked HTTP route as the integration tests
  use, when `_diff` changes.

## 6.7 Docs

Docstrings for `upsert`, `sync`, `_diff`. User guide § Upsert: supported key types, lookup cost, which keys are
refused, non-editable keys. CHANGELOG: `### Changed` refused key types and values, and the filtered lookup;
`### Fixed` keys that used to duplicate.

## Risks

- Callers whose upserts "worked" by adding duplicates, or that key on a now-refused type, get errors. Intended:
  loud, before any write (R16-4, CHANGELOG `### Changed`).
- A Date-only key on dense data fetches up to 28 h of features per key. Still far fewer than today's full scan;
  a composite key's other fields narrow it.

## Out of scope

- `Layer.time_zone()`, the Windows → IANA table, per-field time references (1.6.1, with W2).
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
