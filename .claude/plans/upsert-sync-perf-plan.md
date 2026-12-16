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
- `upsert` asks the server only for the incoming keys, in filtered `query()` calls of at most 1,000 key values each.
- Key values on both sides go through the coercers the write path already uses. Every key type now matches, and the lookup's SQL literals come from the same values.
- Null, unconvertible, lossily converted and unsupported keys are rejected before any request. Non-editable keys (OBJECTID, GlobalID, read-only fields) work when every row matches; unmatched rows on them are rejected before any write.
- One public addition: `Layer.time_zone() -> ZoneInfo | None`, the zone `Date` fields are stored and queried in, with pre-11.4 Windows zone names converted through a vendored CLDR table.
- `upsert` and `sync` take an optional, caller-computed `hash_field` and update only rows whose hash differs. archibald never computes a hash.
- No new result fields. Callers work out unchanged rows from counts they already have (see Decision 5).

## Decisions

1. **The invariant:** the lookup's `where` clause must return every layer row the pandas match could pair with an input row. Extra rows are harmless, because the pandas match decides. Every literal rule below follows from this.
2. **Canonical keys.** Before matching, both sides are converted to ESRI JSON form, in the same way the write pipeline converts them (`serializers/_coercions.py`):
   - **Incoming:** `recode_domains(..., "to_esri")` when `apply_coded_values` is set, then each key field's `PANDAS_TO_ESRI` coercer, the ones `enforce_types(..., "to_esri")` uses. That gives:
     - integers as `int`;
     - floats as `float`;
     - `Date` as epoch ms;
     - GUID and GlobalID as `{UPPER}`;
     - strings as `str`; a String key longer than its field is an error, not truncated (Decision 6).
   - **Layer:** `to_frame(parse_dtypes=True)` (`ESRI_TO_PANDAS`), then the same `to_esri` pass, so both sides go through one path.
   - **Two adjustments** after the coercers (phase file D2, D3): `Single` keys compare as float32, and `TimestampOffset` keys compare by UTC instant, as the server does.
   - **Literals** are rendered from the canonical incoming values (phase file bullet 1.4).
   - The write's warnings say values "will be sent", which is wrong for a lookup. Since date-coercion decision 5 (`date-coercion-plan.md`), the coercers don't warn: they return `(values, issues)`, and only `enforce_types` (the write) turns issues into warnings. Canonicalization calls the coercers itself and raises on the issues that matter (Decision 6). This replaced the `warn=False` flag first planned as 1.1. `recode_domains` still warns on unmapped names; whether that matters for a lookup is open for 1.3 (phase file § Where we stand).
3. **Batched lookup, in the layer.** Revised 2026-12-15 after discovery (`upsert-sync-perf/phase-1-key-lookup.md` F4, D1). The original rule (one request, OR-ed 1,000-value `IN` lists) fails on AGOL, which rejects any clause with more than about 4,000 values in total ("SQL query is nested too deeply"); Enterprise 11.5 took 20,000, and Oracle caps each list at 1,000 (ORA-01795).
   - `_diff` splits the canonical rows into batches of at most 1,000 values across all key fields. Each batch runs its own `self.query()`, keeping its paging and truncation handling; batches run together through `fetch_all_or_raise`.
   - Not pushed into the query operation: that would make it take several filters and merge their results for one private caller.
4. **Composite keys use AND-ed per-field clauses** (`<a clause> AND <b clause>`), not one `(a = … AND b = …)` group per row. This can only return extra rows, so it satisfies the invariant. The clause also stays short.
5. **No `unchanged` field on `ApplyEditsResult`.**
   - The model is built only by applyEdits, and `_inputs` maps failures back to rows that were sent. Unchanged rows have no place in it.
   - Callers can work out the count as `len(df) - len(result.add_results) - len(result.update_results)`. That holds for `upsert` and `sync`, since deletes don't come from `df`. Document the recipe instead of adding a field.
6. **Key fields must be real keys.** A key that can't reliably find its feature again is an error, raised before anything is written. This applies to `upsert` and `sync` alike and goes under CHANGELOG `### Changed`. Today such rows are quietly added, often with a null key, and duplicated on every run, so rejecting them only refuses input that was already broken.
   - **Before the lookup** (`_resolve_keys`): null keys, values that can't be converted to the field's type, integer keys with a fractional part (phase file D9), and String keys longer than the field (D10).
   - **After the lookup** (`_diff`): non-editable keys (OBJECTID, GlobalID, read-only fields) are allowed, but every row must match. An add can't carry a non-editable key, so an unmatched row would be re-added on every run. Revised 2026-12-15 from "key fields must be editable", which blocked valid update-only use (D8, with the add/skip/raise reasoning).

## Branching

Trunk `feat/upsert-sync-perf` off `next-minor`. Phase branches `feat/upsert-key-lookup` and `feat/upsert-hash-field` merge into the trunk. `feat/date-coercion` (the coercer rebuild Phase 1 paused for) merges into the trunk first; `feat/upsert-key-lookup` is then cut fresh from the trunk (the first one, holding only the superseded 1.1 commits, was deleted 2026-12-16). When both are done, merge the trunk into `next-minor`, then open the release PR `next-minor` → `main` and tag `v1.6.0`. Each bullet goes through code → review → tests → commit, and feat, test and changelog changes are separate commits.

## Phase 1: canonical keys and a key-filtered lookup

Branch `feat/upsert-key-lookup`, recut from the trunk once `feat/date-coercion` is merged. No signature change; one public addition, `Layer.time_zone()`. Detail, discovery findings (F1–F7) and decisions (D1–D10): [`upsert-sync-perf/phase-1-key-lookup.md`](upsert-sync-perf/phase-1-key-lookup.md).

- [x] 1.0 Discovery (`discovery/upsert-sync-perf/`): time references, literal semantics, `IN` limits, wire formats of the three date types.
- [x] ~~1.1 `warn` flag on `enforce_types`, `recode_domains` and the `to_esri` coercers.~~ Superseded by date-coercion decision 5 (coercers return issues); the flag was never merged.
- [x] 1.2 Outbound coercers for `DateOnly`, `TimeOnly` and `TimestampOffset`. Done as date-coercion 2.1 (`8ffae50`, `b95ce9e`).
- [ ] 1.3 `_resolve_keys`: canonical incoming keys; reject null, unconvertible, fractional-integer, over-length, unsupported and duplicate keys.
- [ ] 1.4 `Layer.time_zone()` (vendored Windows → IANA table) and `_build_key_where_clause`: per-type literals, date literals in the declared zone.
- [ ] 1.5 `_diff`: batched key lookup, canonical layer keys, unmatched non-editable keys rejected, `apply_coded_values` passed through.
- [ ] 1.6 Docstrings, `docs/usage.md`, CHANGELOG.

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

- **Localize naive datetimes to the declared zone.** `_coerce_datetime` assumes UTC for naive values; on a layer declaring `America/Denver`, local time is the likelier intent. It changes every write of a naive datetime, so it's a separate fix after 1.6, and it depends on the `applyEdits` question below.
- **`applyEdits` on a non-UTC layer.** Untested: does `applyEdits` read `Date` epoch ms as UTC when `dateFieldsTimeReference` names another zone? It affects writes in general, not the lookup. Raise it separately if it matters.

## Verification

- `uv run pyright` on the changed source files, and `uv run pytest` (add `--trio` before committing).
- Live, with a script in `discovery/upsert-sync-perf/`, against an editable dev layer with many features and a string hash field:
  - A small `upsert` takes 1 lookup request instead of a full scan.
  - A date or GUID key that duplicated on 1.5.0 now updates.
  - Upsert the same frame twice with `hash_field`. The second call sends no `applyEdits`, and the unchanged recipe equals `len(df)`.

## Progress log

- 2026-12-15: plan written.
- 2026-12-15: canonical keys through the coercers, every key type considered, null keys rejected, `IN` cap traced to Oracle, request-count test added.
- 2026-12-15: outbound `DateOnly`, `TimeOnly` and `TimestampOffset` coercers added to Phase 1.
- 2026-12-15: `dateFieldsTimeReference` research added to discovery.
- 2026-12-15: Phase 1 discovery done; Decision 3 revised to batched lookups in the layer; Phase 1 detail moved to `upsert-sync-perf/phase-1-key-lookup.md`.
- 2026-12-15: found and fixed epoch-ms Date writes (1970 dates) on `main` as 1.5.1 (PR #14), merged down to the trunk. 1.2 gains the editable-key and fractional-integer rules; warning suppression kept, with the reason verified in the write path.
- 2026-12-15: phase file streamlined. Non-editable keys allowed when every row matches (D8 revised); over-length String keys rejected (D10); warnings silenced by a `warn=False` flag (new bullet 1.1, bullets renumbered 1.1–1.6); `dateFieldsTimeReference` found to be layer-only (F6), so `Layer.date_time_reference()` becomes public.
- 2026-12-15: getter becomes `Layer.time_zone() -> ZoneInfo | None` (no new model). 10.9.1 sample server shows pre-11.4 layers give only a Windows name and read literals in it (F7), so a vendored CLDR Windows → IANA table converts it; the ±14 h range stays only for zones that can't be known (D4 revised).
- 2026-12-16: Phase 1 paused at 1.2 for the date coercion rebuild (`date-coercion-plan.md`), on `feat/date-coercion`.
- 2026-12-16: 1.1 superseded by date-coercion decision 5 (coercers return issues; the `warn` flag commits and
  the first `feat/upsert-key-lookup` deleted); 1.2 done as date-coercion 2.1. Amendments for 1.3–1.5 listed in the
  phase file's § Where we stand; Phase 1 resumes at 1.3 after date coercion merges into the trunk.
