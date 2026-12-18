# 1.6.0 Phase 6 (key-lookup): detailed plan, rev 5

> **For future chats:** the plan for Phase 6 only. The overview and progress log are `.claude/plans/1.6-plan.md`.
> Resume at the first unchecked Phase 6 bullet there.

## Context

`upsert` and `sync` read every feature in the layer, then compare keys as strings. That's slow on large layers
(21 rows into 196k features took about 99 requests). It's also wrong: a key written differently on each side
(a datetime vs epoch ms, `abcd` vs `{ABCD}`, `5.0` vs `5`) never matches, so the row is added again as a duplicate.

Phase 6 fixes both:

1. Convert the keys on both sides to the values the write would send, so equal keys compare equal.
2. Query only the incoming keys, in batches (`upsert`; `sync` still reads everything to find deletes).
3. Refuse keys that can't find their feature again (null, unconvertible, changed by the conversion, duplicated)
   before anything is written.

- **Branch:** `feat/1.6-key-lookup`, cut from the trunk `feat/1.6`.
- **Public API:** one new method, `Layer.time_zone(field=None)` (6.4).
- **Per bullet:** code → review → tests → review → commit when told.

| Bullet | Does |
|---|---|
| 6.3 | Convert and check the incoming keys |
| 6.4 | `Layer.time_zone()`; build the `where` clause for a batch of keys |
| 6.5 | `_diff`: batched lookup, convert the layer's keys, match |
| 6.6 | Docstrings, user guide, CHANGELOG |
| 6.7 | Draft the W2 issue for 1.6.1 (the user posts it) |

6.4 and 6.5 are re-planned after 6.3 is committed.

## Decisions

### Accepted (rev 1–3)

| ID | Decision |
|---|---|
| D1 | Batch the lookup in `_diff`: at most 1,000 values per query across all key fields (AGOL rejects ~4,000; Oracle caps a list at 1,000) |
| D2 | Single keys compare as float32 (`= 30.19` matches; the float64 form matches nothing) |
| D3 | TimestampOffset keys compare in UTC (the server compares instants) |
| D4 | Date literals are written in the field's time zone; a ±14 h range only when the zone is unknown |
| D5 | Keys with fractional seconds are looked up with a ±1 s range (`validate_date_literals` rejects fractional literals) |
| D7 | A small `upsert` costs one lookup request |
| D8 | Non-editable keys (OBJECTID, GlobalID, read-only) are allowed, but every row must match: an unmatched row can't be added with its key, so it would be re-added on every run |
| D9 | Integer keys with a fractional part are refused |
| D10 | String keys longer than the field are refused |

D6 (outbound coercers) is done. Date keys round to the second unless the field keeps milliseconds; TimeOnly keys always
round (overview DC10, R16-1).

### New for 6.3 (accepted 2026-12-17)

- **D11. `canonicalize_keys` in `serializers/_keys.py` converts; `Layer._resolve_keys` decides** (amended
  2026-12-18, user). `canonicalize_keys(df, fields)` runs each key through its write coercer, applies the D2/D3
  and rounding adjustments, and returns the converted keys plus one line per problem; it never raises, like the
  coercers' `(values, issues)`. `Layer._resolve_keys` checks the `key_fields` argument, recodes domains, calls it
  and raises on any line, matching every other `_resolve_*` (private, on the class that receives the argument).
  6.5 calls `canonicalize_keys` on the layer's keys and ignores the lines. `_coercions.py` is untouched.
- **D12. Non-ISO Date strings are refused.** The fallback guesses the format from the column's first string, so the
  key's value depends on row order. Today these keys never match anyway. *Alternative:* accept them with the write's
  `FutureWarning`.
- **D13. One error lists every bad key**, per field: the count and up to 5 examples. The caller fixes the frame in
  one pass. *Alternative:* stop at the first problem.
- **D14. Duplicates are found with `DataFrame.duplicated` on the converted keys.** Today's check joins values with
  `"||"`, so `("a||b", "c")` and `("a", "b||c")` collide. Checking after conversion also catches `5` and `"5"`.
  No joined key string at all: `duplicated` and 6.5's `merge` compare the key columns directly.
- **D15. 6.3 wires `_resolve_keys` into `_diff`, but matching doesn't change until 6.5.** Bad keys are refused as
  soon as 6.3 lands. Matching on converted keys before the layer side is converted would break matches that work
  today (lowercase GUIDs on AGOL).
- **D16. Domain names are translated once, in `upsert` and `sync`** (user, 2026-12-18). With `apply_coded_values`,
  they recode `df` before `_diff` and write codes, so `apply_edits` gets `apply_coded_values=False`. Recoding in
  both the key check and the write gave `recode_domains`' unmapped-name warning twice. `_diff` and
  `_resolve_keys` take no `apply_coded_values`.

## Current state (`feat/1.6` @ `9a2fae3`)

- `services/layer.py`: `sync` (:905), `upsert` (:954), `_composite_key` (:1440), `_diff` (:1462),
  `_validate_key_fields` (:1844). `_diff` doesn't receive `apply_coded_values`.
- `serializers/_coercions.py`: `PANDAS_TO_ESRI` coercers return `(values, issues)`; `enforce_types` warns on them.
- `serializers/_temporal.py`: `round_epoch_ms`, `round_time_only`.
- Tests in `tests/services/test_layer.py`: `TestValidateKeyFields` (:1421), `TestUpsert` (:1795), `TestSync` (:1865),
  `TestDiff` (:1996).

## 6.3 Convert and check the incoming keys

**Code.**
- `serializers/_keys.py` (D11): `canonicalize_keys(df, fields) -> tuple[pd.DataFrame, list[str]]`: the
  converted keys on `df`'s index (nulls from the rounding and UTC helpers turned into `None`) and the problem
  lines for the value rows of the table below (D13).
- `Layer._resolve_keys(df, key_fields) -> pd.DataFrame`, async, reads `self.fields()`.
  Raises on the argument rows of the table, then on any problem line, all in one `InvalidParameterError`.
- `_diff(df, key_fields)` calls `_resolve_keys` in place of `_validate_key_fields` (D15). `upsert` and `sync`
  recode domain names first when `apply_coded_values` is set (D16).

| Refused | Why |
|---|---|
| `key_fields` empty; a key missing from `df` or the layer | nothing to compare |
| Geometry, Blob, Raster or XML key | can't be compared in a `where` clause |
| Null key | matches nothing; added again every run |
| Value that can't be converted (`"abc"` in Integer) | becomes null |
| Integer with a fractional part (D9) | `5.7` would match feature `5` |
| String longer than the field (D10) | truncation can make two keys equal |
| Non-ISO Date string (D12) | value depends on row order |
| Two rows with the same converted key (D14) | ambiguous update |

Naive datetimes are allowed: the lookup and the write both read them as UTC.

**Tests.**
- `tests/serializers/test_keys.py`, one class per piece of `_keys.py`: `_KeyProblem` renders its line (examples
  capped at 5); `_canonicalize_column` gives equal values for keys written differently (datetime and epoch ms;
  `abcd` and `{ABCD}`; `"5"`, `5.0`, `5`; Single `30.19` both ways; one instant in `-07:00` and `Z`; TimeOnly
  string and `time`), rounds (Date with and without `"precision": 1`; TimeOnly, including `23:59:59.500` →
  `00:00:00`), returns `None` for nulls and passes issues through; `_column_problems` gives one problem per
  refused issue kind and for nulls, none for `naive`; `_duplicate_problem` reports shared keys, skips rows already
  reported, ignores `("a||b", "c")` / `("a", "b||c")`, shows 5 shared keys; `canonicalize_keys` orders problems by
  column then duplicates, keeps the index, handles an empty frame, never warns.
- `tests/services/test_layer.py`, `TestResolveKeys` replaces `TestValidateKeyFields`: one case per argument row of
  the table; problem lines raise one error naming all of them; an OBJECTID key passes. `TestDiff`: a null key
  raises before any query. `TestEditWrappers`: with `apply_coded_values`, `upsert` and `sync` pass codes to
  `_diff` and don't ask `apply_edits` to translate again (D16).

**Done when:** tests pass, pyright is clean on `layer.py` and `_keys.py`, and the full suite passes before
commit.

## 6.4 `Layer.time_zone()` and the key `where` clause

Re-planned after 6.3. What's settled:

- `time_zone(field=None) -> ZoneInfo | None`, read from the cached layer metadata. An editor-tracking field uses
  `editFieldsInfo`'s time reference; other fields use the layer's.
- Pre-11.4 servers give a Windows zone name; a vendored CLDR table (`serializers/_time_zones.py`) maps it to IANA.
  No new dependency.

| `dateFieldsTimeReference` | `time_zone()` returns |
|---|---|
| `timeZoneIANA` set | that zone |
| absent, null, or `UTC` | UTC |
| Windows name, DST respected | the mapped IANA zone |
| Windows name, DST not respected | its standard offset as `Etc/GMT±N` |
| unknown name, or `datesInUnknownTimezone` | `None` |

- The clause is one `IN` list per key field, AND-ed together.

| Type | Literal |
|---|---|
| Integer types, OID | `5` |
| Double | `repr(v)` |
| Single | `str(np.float32(v))` |
| String | `'O''Brien'` |
| GUID, GlobalID | `'{ABCD-…}'` |
| Date | `TIMESTAMP '2024-03-05 13:45:30'` in the field's zone; ±14 h range if unknown; ±1 s range if fractional |
| DateOnly | `DATE '2024-03-05'` |
| TimeOnly | `TIME '13:45:30'` |
| TimestampOffset | `TIMESTAMP '2024-03-05 20:45:30 +00:00'`; ±1 s range if fractional |

## 6.5 `_diff`: lookup and match

Re-planned after 6.4. What's settled:

- `upsert` queries each batch of keys (D1); `sync` still queries everything.
- The layer's raw keys go straight through `canonicalize_keys`: the coercers already accept the server's values, so
  no `parse_dtypes` step. Null layer keys are dropped.
- Match with `merge` on the key columns; `_composite_key` goes away.
- Unmatched rows on a non-editable key raise before any write (D8).
- **Open:** two layer features with the same key. Today the last one wins silently.
- **Tests:** rework `TestDiff`. Each test patches `objectid_field`, `query` and a `to_frame` mock inline (user,
  2026-12-18: too much mocking); move the setup into fixtures, or a mocked HTTP route as the integration tests
  use, when `_diff` changes.

## 6.6 Docs

Docstrings for `upsert`, `sync`, `_diff`. User guide § Upsert: lookup cost, which keys are refused, non-editable
keys. `time_zone()` in the metadata section. CHANGELOG: `### Added` `time_zone()`; `### Changed` refused keys and
the filtered lookup; `### Fixed` keys that used to duplicate.

## Files touched (6.3)

```
src/archibald/serializers/_keys.py   (new)
src/archibald/services/layer.py
tests/serializers/test_keys.py       (new)
tests/services/test_layer.py
```

## Risks

- Callers whose upserts "worked" by adding duplicates will now get errors. Intended (CHANGELOG `### Changed`).
- A Date field without `precision` that keeps milliseconds would get rounded keys that never match.
- On AGOL, TimeOnly keeps milliseconds, so two incoming keys in the same second are refused as duplicates.

## Out of scope

- Rounding values on write (writes go as given).
- Reading naive datetimes in the layer's zone (2.0).

## Reference: server findings

Captures in gitignored `discovery/upsert-sync-perf/`.

- **F1** Date literals are read in the layer's declared zone; UTC when none. Responses are UTC epoch ms.
- **F2** Any GUID form matches; AGOL returns them lowercase without braces.
- **F3** Single: `= 30.19` matched 58 rows, `= 30.190000534057617` matched none.
- **F4** AGOL fails above ~4,000 `IN` values per clause; Enterprise took 20,000; Oracle caps a list at 1,000.
- **F5** DateOnly, TimeOnly and TimestampOffset take `DATE`, `TIME` and `TIMESTAMP '… ±HH:MM'` literals;
  TimestampOffset compares instants.
- **F6** The time reference is only in the layer JSON, not the service.
- **F7** Pre-11.4 servers give only a Windows zone name, and read literals in it.
