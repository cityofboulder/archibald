# Plan: key-filtered upsert lookup and `hash_field` (archibald 1.6.0)

## Context

`upsert` and `sync` have two costs that don't scale with the size of the edit:

1. **`upsert` scans the whole layer.** `Layer._diff` (`src/archibald/services/layer.py`) queries `OBJECTID, *key_fields` with `where="1=1"`, then matches in pandas. Upserting 21 rows into a layer of about 196,000 features took 1 `returnIdsOnly` request plus about 98 pages to find 17 matches. The cost grows with the layer, not the edit.
2. **Every matched row is sent as an update**, whether it changed or not. A caller that already keeps a content hash per row could let archibald skip unchanged rows by comparing it with the hash stored on the layer.

A third problem came up while planning:

3. **Some key types never match.** `_diff` compares `df[key].astype(str)` with the layer's raw ESRI JSON values. The two sides only agree when the pandas value happens to print the way ESRI JSON does. Examples:
   - A datetime key (`"2024-01-01 00:00:00+00:00"`) never equals epoch milliseconds (`"1704067200000"`).
   - A lowercase or unbraced GUID never equals `{UPPER}`.
   - A float-typed integer column (`5.0`) never equals `5`.
   - With `apply_coded_values=True`, a domain name never equals its code.

   Every such row becomes an add, so the layer gets duplicate features.

**Outcome for 1.6.0**
- `upsert` asks the server only for the incoming keys, in one filtered `query()`.
- Key values on both sides go through the coercers the write path already uses. Every key type now matches, and the lookup's SQL literals come from the same values.
- Null, unconvertible and unsupported keys are rejected before any request.
- `upsert` and `sync` take an optional, caller-computed `hash_field` and update only rows whose hash differs. archibald never computes a hash.
- No new result fields. Callers work out unchanged rows from counts they already have (see Decision 5).

## Decisions

1. **The invariant:** the lookup's `where` clause must return every layer row the pandas match could pair with an input row. Extra rows are harmless, because the pandas match decides. Every literal rule below follows from this.
2. **Canonical keys.** Before matching, both sides are converted to ESRI JSON form, in the same way the write pipeline converts them (`serializers/_coercions.py`):
   - **Incoming:** `recode_domains(..., "to_esri")` when `apply_coded_values` is set, then `enforce_types(..., "to_esri")` (`PANDAS_TO_ESRI`). That gives:
     - integers as `int`;
     - floats as `float`;
     - `Date` as epoch ms;
     - GUID and GlobalID as `{UPPER}`;
     - strings truncated to the field's length, as a write would truncate them.
   - **Layer:** `to_frame(parse_dtypes=True)` (`ESRI_TO_PANDAS`), then the same `to_esri` pass, so both sides go through one path.
   - **Literals** are rendered from the canonical incoming values (see Phase 1, step 3).
   - The coercers' warnings say values "will be sent as null", which is wrong for a lookup. They're suppressed during canonicalization; the write repeats them where they apply.
3. **The `IN` cap: where it comes from.** The ArcGIS REST query docs set no limit on the number of `IN` values.
   - The ~1,000 figure is Oracle's per-list limit (ORA-01795). It applies to Enterprise layers on Oracle geodatabases. Esri community reports put it at 1,000 items on ArcGIS Server 10.4 ([thread](https://community.esri.com/t5/arcgis-rest-apis-and-services-questions/where-quot-in-quot-clause-limits/td-p/105508)).
   - Esri bug [BUG-000112056](https://support.esri.com/en-us/bug/get-queries-to-the-rest-endpoint-of-esrihosted-feature-bug-000112056) limited GET queries on hosted layers to 97 values. archibald POSTs queries, so it doesn't apply.
   - Other databases limit total statement size, not the number of list values. A [community thread](https://community.esri.com/t5/arcgis-enterprise-questions/what-is-the-maximum-length-for-a-feature-layer/m-p/1154929) reports a 116,535-character clause failing on 10.9.
   - **Response:** no request batching and no fallback. Each field's values are split into `IN` lists of at most `_IN_LIST_MAX_VALUES = 1000`, OR-ed together in one clause: `(f IN (…1000…) OR f IN (…))`. That's valid on Oracle, and one request covers it. The docstring cites ORA-01795.
   - **Tradeoff:** a very large input makes a very long clause. Discovery measures where that fails (Phase 1, step 1).
4. **Composite keys use AND-ed per-field clauses** (`<a clause> AND <b clause>`), not one `(a = … AND b = …)` group per row. This can only return extra rows, so it satisfies the invariant. The clause also stays short.
5. **No `unchanged` field on `ApplyEditsResult`.**
   - The model is built only by applyEdits, and `_inputs` maps failures back to rows that were sent. Unchanged rows have no place in it.
   - Callers can work out the count as `len(df) - len(result.add_results) - len(result.update_results)`. That holds for `upsert` and `sync`, since deletes don't come from `df`. Document the recipe instead of adding a field.
6. **Key fields must be real keys.** A null key, or one that can't be converted to its field's type, can't identify a feature, so it's rejected. This applies to `upsert` and `sync` alike. Today such rows are quietly added with a null key. Rejecting them changes behaviour, but only by refusing input that was already broken. Record it under CHANGELOG `### Changed`.

## Branching

Trunk `feat/upsert-sync-perf` off `next-minor`. Phase branches `feat/upsert-key-lookup` and `feat/upsert-hash-field` merge into the trunk. When both are done, merge the trunk into `next-minor`, then open the release PR `next-minor` → `main` and tag `v1.6.0`. Each bullet goes through code → review → tests → commit, and feat, test and changelog changes are separate commits.

## Phase 1: canonical keys and a key-filtered lookup

Branch `feat/upsert-key-lookup`. No public signature change.

1. **Discovery first** (`discovery/upsert-sync-perf/`, gitignored), against an editable dev layer:
   - The wire formats of `DateOnly`, `TimeOnly` and `TimestampOffset` in query responses and in `applyEdits`. Step 2's coercers are built from these.
   - **How layers declare time zones**, from Esri's REST docs and live layer JSON captured on both AGOL and Enterprise. Questions to answer:
     - **Shape:** what `dateFieldsTimeReference` looks like (`timeZone`, `respectsDaylightSaving`). Are the zone names Windows (`"Mountain Standard Time"`) or IANA, and do they differ by server version?
     - **Related properties:** how it relates to `preferredTimeReference`, `datesInUnknownTimezone`, and the query parameter `timeReferenceUnknownClient`.
     - **Reads:** when it's set, are the epoch ms in query responses UTC, or local time presented as UTC? The same question for layers where `datesInUnknownTimezone` is true.
     - **`where` literals:** is a `TIMESTAMP` literal on a `Date` field read as UTC or in the declared zone? Test on a layer with the property set, one without it, and one with `datesInUnknownTimezone` set.
     - **Writes:** does `applyEdits` read incoming epoch ms as UTC and convert them to the declared zone? That decides whether `_coerce_datetime`'s UTC output already lines up with the layer side of Decision 2.
     - **Other date types:** does the property affect `DateOnly`, `TimeOnly` or `TimestampOffset` at all? The expectation is that it doesn't, since those carry no implied zone or bring their own offset.
   - Record the findings in `discovery/upsert-sync-perf/README.md`. They decide the `Date` literal rule in step 4. They may also show that `_coerce_datetime` or the `Date` reads need a change; if so, raise it as a separate fix rather than folding it into 1.6.
   - Whether `GlobalID IN ('{…}')` with uppercase, braced GUIDs matches, on both AGOL and Enterprise.
   - Whether a literal holding the exact float32 value (as a double) matches a `Single` field.
   - How many values (for example 1k, 5k, 20k string and integer keys) the OR-ed `IN` lists can carry before the server rejects them.
2. **Outbound coercers for `DateOnly`, `TimeOnly` and `TimestampOffset`** in `serializers/_coercions.py`, registered in `PANDAS_TO_ESRI`.
   - They are `_coerce_date_only`, `_coerce_time_only` and `_coerce_timestamp_offset`, modelled on `_coerce_datetime`:
     - object input is parsed with `errors="coerce"`;
     - values that can't be parsed become `None`, with a `UserWarning` giving the count and examples;
     - nulls become `None`;
     - the result is an object Series in the wire format found in discovery.
   - **Accepted input:**
     - `DateOnly`: `datetime.date`, datetimes (the time is dropped; a tz-aware value keeps its local date) and ISO strings.
     - `TimeOnly`: `datetime.time`, datetimes (only the time is kept) and `HH:MM:SS` strings.
     - `TimestampOffset`: **tz-aware** datetimes and ISO strings with an offset. A naive value has no offset to send, so it's treated as unparseable (warn and send null). It isn't quietly given UTC.
   - **Idempotent on wire values.** A value already in the wire format passes through unchanged. That's what lets the layer side of Decision 2 canonicalize these types, even though `ESRI_TO_PANDAS` has no inbound entries for them.
   - Adding inbound parsing is out of scope. It would change `to_frame(parse_dtypes=True)` output.
   - **This changes writes.** `append`, `apply_edits`, `upsert` and `sync` used to send whatever pandas held for these types, and a `date` or `Timestamp` couldn't be serialized. Record it under `### Fixed`.
3. **`_resolve_keys(df, key_fields, fields, *, apply_coded_values) -> pd.DataFrame`.** This replaces `_validate_key_fields`. Following the resolve pattern, it validates and returns the canonical incoming key frame. It raises `InvalidParameterError` when:
   - `key_fields` is empty;
   - a key is missing from `df`;
   - a key is missing from the layer;
   - a key's type can't be compared in SQL (`Geometry`, `Blob`, `Raster`, `XML`);
   - **any key value is null** (the message names the field and gives example row indexes);
   - **a non-null value can't be converted** to its field's type, so the coercer returns null (the message gives examples);
   - two rows share a canonical key. This is checked **after** coercion, because string truncation or GUID normalization can make two distinct raw keys equal.
4. **`_build_key_where_clause(keys, field_types) -> str`**, static. It renders the clause from the canonical key frame. For each key field, it takes the distinct values and renders each as a literal:

   | ESRI type | Literal |
   |---|---|
   | SmallInteger, Integer, BigInteger, OID | `str(int)`, so BigInteger values keep their exact digits |
   | Double | `repr(float)` |
   | Single | `repr(float(np.float32(v)))`, so the literal equals the stored value once it's promoted to double (confirmed in discovery) |
   | String | `'…'`, with `'` doubled |
   | GUID, GlobalID | `'{UPPER}'` |
   | Date | `TIMESTAMP 'YYYY-MM-DD HH:MM:SS'`, from epoch ms, converted to the layer's declared zone when discovery shows literals are read in it. Read the zone from cached layer metadata through a private `_date_time_reference()` helper; no new public API |
   | DateOnly, TimeOnly, TimestampOffset | `DATE`, `TIME` and `TIMESTAMP '… ±HH:MM'`, in the formats from `serializers/_date_literals.py`, rendered from step 2's canonical values |

   - Each field's values become OR-ed `IN` lists of at most 1,000 values (Decision 3). The fields are AND-ed together (Decision 4).
   - A date literal whose fractional seconds can't be expressed is padded to a `BETWEEN` range of ±1 second, so it still satisfies the invariant.
   - Validate the clause with `validate_date_literals` in tests only, not at runtime.
5. **Restructure `_diff(df, key_fields, *, apply_coded_values, find_deletes)`:**
   - Resolve the keys, then run the lookup query: `where = "1=1"` under `sync` (`find_deletes=True`, which needs every feature), otherwise `_build_key_where_clause(...)`.
   - Canonicalize the layer's key columns as in Decision 2.
   - Match on `_composite_key` of the two canonical frames, as today.
   - Updates take the **original** `df` rows (OBJECTID injected), not the canonical frame. The write path still does its own serialization.
   - `upsert` with an empty `df` makes no lookup request.
   - Both `upsert` and `sync` now pass `apply_coded_values` through to `_diff`.
6. **Docstrings:** `upsert`, `sync` and `_diff`.
7. **Docs:**
   - `docs/usage.md` § Upsert: the lookup cost, the key rules (non-null, convertible, unique after conversion), and that domain names in key columns are matched when `apply_coded_values=True`.
   - CHANGELOG:
     - `### Changed`: key-filtered lookup; null and unconvertible keys rejected.
     - `### Fixed`: date, GUID, float-typed integer and domain-name keys now match instead of creating duplicates.
     - `### Fixed`: `DateOnly`, `TimeOnly` and `TimestampOffset` columns are converted on write.
   - `docs/usage.md` § What happens automatically: add the three types to the type-coercion list.

### Tests

`tests/serializers/test_coercions.py` for the coercers, and `tests/services/test_layer.py` for the rest, with case lists in `tests/helpers.py`. Parametrize with `ids=` throughout.

- **Coercers**, one parametrized table per type:
  - each accepted input type gives the wire value;
  - a wire value passes through unchanged;
  - nulls become `None`;
  - an unparseable value becomes `None` with `pytest.warns(UserWarning, match=...)`;
  - a naive `TimestampOffset` value warns and becomes `None`.
- **`enforce_types(..., "to_esri")`** routes the three types to their coercers.
- **Write path:** a frame with a `DateOnly` column serializes in `serialize_features` (`tests/serializers/test_features.py`).

- **`_resolve_keys` raises** `InvalidParameterError` with a matching message when:
  - `key_fields` is empty;
  - a key is missing from `df`;
  - a key is missing from the layer;
  - a key has an unsupported type (one case per type);
  - **a key column has a null** (`None`, `NaN`, `pd.NA` or `NaT`, one case each);
  - a value can't be converted (`"abc"` in an integer field, `"not-a-date"` in a date field);
  - two keys are duplicates only after coercion (`"abc"` and `"ABC"` as GUIDs; two strings that become equal once truncated).
- **`_resolve_keys` returns** canonical values for each supported type. For example, a datetime gives epoch ms, `"5"` and `5.0` give `5`, a domain name gives its code, and a lowercase GUID gives `{UPPER}`.
- **`_build_key_where_clause`:**
  - one literal case per ESRI type;
  - `'` is doubled;
  - BigInteger values above 2^53 keep their exact digits;
  - 2,500 values give three OR-ed `IN` lists;
  - a composite key gives an AND of per-field clauses;
  - the date clauses pass `validate_date_literals`.
- **`_diff` matching, the fix:** one parametrized case each for a date, GUID, float-typed integer and domain-name key whose layer feature exists. Each gives an update, not an add.
- **Lookup request count, the headline test:**
  - Set up a fake server for a layer of **10,000** features, where 20 match the incoming keys: `returnIdsOnly` answers by `where`, and pages return features. Put the response builder in `helpers.py` and the fixture in `conftest.py`.
  - `upsert` of 20 rows sends the key clause and fetches 20 features in 2 query requests (ids plus one page).
  - `sync` of the same rows sends `"1=1"` and fetches all 10,000 features.
- **Other cases:**
  - Extra rows from the server (as from case-insensitive matching) don't change the adds or updates.
  - An empty `df` under `upsert` makes no query.
  - `sync` still computes deletes.

## Phase 2: `hash_field` on `upsert` and `sync`

Branch `feat/upsert-hash-field`, built on Phase 1.

1. **Signature:** `upsert(df, key_fields, *, hash_field: str | None = None, ...)`, and the same for `sync`. `None` keeps Phase 1's behaviour exactly.
2. **Validation in `_resolve_keys`:** it raises `InvalidParameterError` when `hash_field`:
   - is not a column of `df`;
   - is in `key_fields`;
   - is not an **editable** field of the layer. Without that check, the serializer would drop the column with a warning, the hash would never be stored, and every row would update on every run.
3. **Lookup:** add `hash_field` to `out_fields`.
4. **Diff:**
   - Adds are unchanged.
   - Updates are matched rows where `incoming.isna() | existing.isna() | (incoming.astype(str) != existing.astype(str))`.
   - The null checks have to be explicit. `astype(str)` turns NaN into `"nan"` on both sides, which would wrongly count as equal.
   - A null on the layer backfills the hash. A null in the source is never skipped.
   - Matched rows with equal hashes are dropped. Deletes (under `sync`) are unchanged.
5. **Writes carry the hash.** `hash_field` is an ordinary column of `df`, so adds and updates write it. This needs no code, only a test.
6. **All rows unchanged:** `apply_edits` already returns an empty `ApplyEditsResult` without a request (`operations/apply_edits.py`). Test that no `applyEdits` request is sent.
7. **Docs:**
   - `docs/usage.md`: a "Skipping unchanged rows" subsection under Editing. It covers the caller-computed hash, the null rules, the editable-field rule, the unchanged-count recipe from Decision 5, and a warning that **only columns in the hash count as changes** (geometry included).
   - CHANGELOG `### Added`.

### Tests

- A hash that differs gives an update, and an equal hash isn't sent.
- A null hash on the layer, in the source, or on both sides gives an update.
- These raise `InvalidParameterError` with a matching message: `hash_field` missing from `df`, equal to a key field, or not editable on the layer. Each check runs before any query.
- The lookup's `out_fields` includes `hash_field`, and the update payload includes the incoming hash.
- `sync` with `hash_field` still adds and deletes.
- When every row is unchanged, `upsert` makes no `applyEdits` request.

## Phase 3: release 1.6.0

1. Move CHANGELOG `[Unreleased]` to `[1.6.0]` and bump the version. Use a `chore(release)` commit.
2. Merge the trunk into `next-minor`, then open the PR `next-minor` → `main`.
3. Tag `v1.6.0`. This needs explicit confirmation, because the tag push publishes to PyPI.

## Open questions

- **Clause length.** If discovery shows a practical length limit well below what real inputs need, revisit Decision 3: either cap the input size with a clear error, or bring back batched requests.
- **`Date` time reference.** This waits on the `dateFieldsTimeReference` research in discovery (step 1).
  - If the declared zone reliably predicts how literals are read, convert to it.
  - If it doesn't, for example because Windows zone names can't be mapped or `datesInUnknownTimezone` layers behave inconsistently, use a ±14-hour `BETWEEN` range per value. It returns extra rows but never misses one, so it satisfies the invariant.
  - Mapping Windows zone names to IANA may need `tzdata` or a small table. Check what the standard library covers before adding a dependency.

## Verification

- `uv run pyright` on the changed source files, and `uv run pytest` (add `--trio` before committing).
- Live, with a script in `discovery/upsert-sync-perf/`, against an editable dev layer with many features and a string hash field:
  - A small `upsert` takes 2 lookup requests (ids plus one page) instead of a full scan.
  - A date or GUID key that duplicated on 1.5.0 now updates.
  - Upsert the same frame twice with `hash_field`. The second call sends no `applyEdits`, and the unchanged recipe equals `len(df)`.

## Progress log

- 2026-12-15: plan written.
- 2026-12-15: canonical keys through the coercers, every key type considered, null keys rejected, `IN` cap traced to Oracle, request-count test added.
- 2026-12-15: outbound `DateOnly`, `TimeOnly` and `TimestampOffset` coercers added to Phase 1.
- 2026-12-15: `dateFieldsTimeReference` research added to discovery.
