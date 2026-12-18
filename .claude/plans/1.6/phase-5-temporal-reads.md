# 1.6.0 Phase 5 (temporal reads): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 5 only. The overview, the decision log
> (TR1–TR8 and the rest) and the progress log are in `.claude/plans/1.6-plan.md`; Phase 0's facts
> and discovery summary are in `1.6/phase-0-discovery.md` § Temporal reads and field precision.
> Resume at the first bullet below that isn't checked in the overview's § Phases.

## Context

`to_frame(parse_dtypes=True)` converts Date but returns DateOnly, TimeOnly and TimestampOffset as the
server's strings: `ESRI_TO_PANDAS` (`serializers/_coercions.py:27`) has no entry for them. Phase 5
adds the three parsers TR1–TR8 settled, so reads give the types the write path already accepts back.

Who reads it:
- callers of `query()`, `distinct()` and `statistics()` with `parse_dtypes=True` on layers with these
  field types (Pro 3.2+ / Enterprise 11.2+ data), and with `apply_coded_values=True` on a layer that
  has any coded-value domain (Phase 0 § Facts);
- 6.5, which builds canonical layer keys through `to_frame(parse_dtypes=True)` and then the
  `to_esri` coercers (UP2).

- **Branch:** `feat/1.6-temporal-reads`, cut from the trunk `feat/1.6` (at `ee68fe3`, Phase 4
  merged); merges back into it.
- **Behaviour change:** `### Changed` in 1.6.0 (TR7).
- **No public API**, no signature change. `QueryResult` and `StatisticsResult` share
  `decode_frame` → `enforce_types(direction="from_esri")`, so the map entries reach every read
  path.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(serializers): ...`, then `test(serializers): ...`; `docs(...)`, `docs(changelog): ...`).

## Findings while planning (checked 2026-12-17 on `ee68fe3`, prototypes in the scratchpad)

- **F-a. Server strings round-trip through the V1 lambdas** and back through today's
  `PANDAS_TO_ESRI` coercers with no issues: `"2024-03-05"` → `Timestamp('2024-03-05')` →
  `"2024-03-05"`; `"13:45:30.250"` → `time(13, 45, 30, 250000)` → `"13:45:30.250"`;
  `"2024-03-05T13:45:30.25-07:00"` → `Timestamp(..., tz='UTC-07:00')` → the same string. Enterprise's
  `.250` / `.100` come back trimmed (`.25`, `.1`), as the server itself renders them (TR3).
- **F-b. `_split_wall_offset` is too slow to reuse for reads.** 2.2 s for 200k strings on its own:
  it checks each value's type with `Series.map` before its regexes. The write path needs that (callers
  send mixed objects, strings and junk, and each value keeps its own offset: A–D); reads don't (the
  server sends one fixed format, TR5). `pd.to_datetime(format="ISO8601")` on the same strings: 0.14 s
  per 100k.
- **F-c. Measured, 200k–210k values, as the V1 lambdas:** DateOnly vectorized (Phase 0: 0.05 s);
  TimeOnly 0.22 s; TimestampOffset 0.2 s (`groupby` on the offset suffix). Rev 1's alternatives:
  `pd.concat` per offset 1.1 s; through `_split_wall_offset` 2.4 s (TimeOnly) and 5.4 s
  (TimestampOffset).
- **F-d. Edge cases checked on the V1 lambdas,** with warnings as errors (none raised): mixed
  offsets, one offset, one value, all-null, empty, a pandas `str` column with `nan`, a non-default
  index. `groupby(...).apply(...).droplevel(0)` fails on all-null and empty columns (no groups);
  `group_keys=False` doesn't.
- **F-e. Nulls need an explicit `None`.** Input nulls are `nan` in a pandas `str` column (U4);
  `.dt.time` and the regrouped result leave `NaT`/`nan`, so TimeOnly and TimestampOffset end with
  `.where(s.notna(), None)` (TR4).
- **F-f. Today's read dtypes,** for the docs table (5.3): Date `datetime64[ms, UTC]`; String, GUID,
  GlobalID and XML `str`, nulls `nan`; integers `Int16`/`Int32`/`Int64`; Single `float32`, Double
  `float64`.
- **F-g. Empty results aren't typed** (`QueryResult._construct_empty`: object columns from
  `fields.names`, no `decode_frame`). True of every field type today; unchanged here.

## Decisions (accepted 2026-12-17)

- **V1: inline lambdas in `ESRI_TO_PANDAS`, on `pd.to_datetime`** (amends TR6: no `parse_*`
  functions in `_temporal.py`; the map's `Series → Series` signature stands).
  - Rev 1 proposed three named parsers in `_temporal.py`; each is one pandas expression, so they sit
    in the map like Date's entry (user, 2026-12-17).
  - `_split_wall_offset` stays as it is for writes; the read lambdas don't use it (F-b).
  - The entries:

    ```python
    "esriFieldTypeDateOnly": lambda s: pd.to_datetime(s, format="%Y-%m-%d").dt.as_unit("ms"),
    "esriFieldTypeTimeOnly": lambda s: (
        pd.to_datetime("2000-01-01T" + s, format="ISO8601")
        .dt.time.astype(object).where(s.notna(), None)
    ),
    "esriFieldTypeTimestampOffset": lambda s: (
        s.groupby(s.str.slice(-6), group_keys=False)
        .apply(lambda g: pd.to_datetime(g, format="ISO8601").astype(object))
        .reindex(s.index).astype(object).where(s.notna(), None)
    ),
    ```

    DateOnly → naive `datetime64[ms]`, nulls `NaT` (TR1, TR4). TimeOnly → `datetime.time`
    objects, nulls `None` (TR2, TR4). TimestampOffset → `Timestamp`s grouped by the last six
    characters (`±HH:MM`; the server sends `Z` as `+00:00`, Phase 0), each keeping its offset,
    nulls `None` (TR3, TR4).
  - Cost: the TimestampOffset entry is denser than the rest of the map (a nested lambda over four
    lines); still one expression, no comment needed.
- **V2: tests in `tests/serializers/test_coercions.py`, through `enforce_types(..., "from_esri")`,**
  as Date's read tests are (`test_from_esri_converts_date_to_utc_datetime`). Phase 5 doesn't touch
  `test_temporal.py`. Uses the existing `temporal_fields_result` fixture. Cases:
  Phase 0's wire table (AGOL trimmed fractions, Enterprise 3-digit, whole seconds, `+05:30`,
  `+00:00`), mixed offsets in one column, nulls, all-null, dtype, index kept, and a round trip through
  `enforce_types(..., "to_esri")` to the same strings. No new `QueryResult` / `StatisticsResult`
  tests: they call `decode_frame`, already tested (memory: tests don't overlap across layers).
- **V3: docs, one table.** § Converting results gets a table of what `parse_dtypes=True` gives per
  field type (all types, F-f), replacing the "unix ms timestamps" comment in the example. The
  `apply_coded_values` sentence (`docs/usage.md:541`) is corrected as settled.
- **V4: the `_split_wall_offset` cost on the write path is a follow-up, not this phase.** Object
  and string temporal writes pay the 2.2 s / 200k (F-b); datetime64 columns take DC6's fast path.
  A fix would speed it up (say, skip the per-value type check when a column is all strings), not
  remove it. § Follow-ups.

## 5.1 Map entries

**`serializers/_coercions.py`:** the three `ESRI_TO_PANDAS` entries (V1), after Date's.

**Tests** (V2): `tests/serializers/test_coercions.py`, beside the existing `from_esri` tests.

**Done when:** Phase 0's wire table parses and round-trips; nulls are `NaT` / `None`; pyright clean
on `_coercions.py` (the file's older errors are out of scope).

## 5.2 Read-path docstrings

- `QueryResult.to_frame`, `QueryResult.to_geodataframe`, `StatisticsResult.to_frame`: the
  `parse_dtypes` arg says what dates and times become, in one sentence: "Date fields become UTC
  datetimes, DateOnly naive midnight datetimes, TimeOnly `datetime.time` objects and
  TimestampOffset `Timestamp`s with their own UTC offset."
- `enforce_types`: the `direction` arg's `from_esri` example list gains the three types.

## 5.3 User guide

**`docs/usage.md` § Converting results.** The example's comment becomes "Parse ESRI field types to
pandas types (table below)". Table after the example. Draft:

```markdown
With `parse_dtypes=True`, each field type becomes:

| Field type | pandas type |
|---|---|
| SmallInteger, Integer, BigInteger, OID | `Int16`, `Int32`, `Int64`, `Int64` (nullable) |
| Single, Double | `float32`, `float64` |
| Date | `datetime64[ms, UTC]` |
| DateOnly | `datetime64[ms]`, midnight, no time zone |
| TimeOnly | `datetime.time` objects |
| TimestampOffset | `Timestamp` objects, each with its own UTC offset |
| String, GUID, GlobalID, XML | `str` |

Nulls are `NaT` in datetime columns and `None` in TimeOnly and TimestampOffset columns. A
TimestampOffset column keeps each value's own offset, so writing it back stores the same values.
Because the offsets can differ, it's an object column of `Timestamp`s, so the `.dt` accessor isn't
available.
```

**Line 541** becomes: "`apply_coded_values=True` also parses every column's type, as
`parse_dtypes=True` does, whenever any returned field has a coded-value domain: codes have to be
typed to match the domain's (integer `1`, not string `"1"`)."

**Done when:** `uv run mkdocs build --strict` passes.

## 5.4 CHANGELOG

**`CHANGELOG.md`, `## [Unreleased]`, new `### Changed`** (between Added and Deprecated). Draft:

```markdown
### Changed

- `to_frame(parse_dtypes=True)` and `to_geodataframe(parse_dtypes=True)` now parse DateOnly, TimeOnly and TimestampOffset fields, for `query()`, `distinct()` and `statistics()`: DateOnly to naive midnight datetimes, TimeOnly to `datetime.time` objects, TimestampOffset to `Timestamp`s that keep their UTC offset. Before, they stayed strings. The same applies with `apply_coded_values=True` on layers with a coded-value domain. Code that treats these columns as strings needs updating. See [Converting results](https://cityofboulder.github.io/archibald/usage/#converting-results).
```

**Done when:** the entry reads against 5.3 and the anchor resolves.

## Files touched

```
src/archibald/serializers/_coercions.py     (5.1, 5.2)
src/archibald/models/query_result.py        (5.2)
src/archibald/models/statistics_result.py   (5.2)
tests/serializers/test_coercions.py         (5.1)
docs/usage.md                               (5.3)
CHANGELOG.md                                (5.4)
```

## Risks

- **A server format Phase 0 didn't see** (another fraction length, an offset without a colon,
  `Z`) would raise from `to_datetime` or group wrongly. TR5 accepts it: Phase 0 covered AGOL and
  Enterprise 11.5 on every read path.
- **Callers doing string work on these columns** break (TR7, `### Changed`).

## Follow-ups (not this phase)

- `_split_wall_offset` on object/string writes: 2.2 s per 200k values (V4). Worth a look before a
  large `append` of string dates is common; measure with today's tests as the guard.

## Out of scope

- Typing empty results (F-g).
- Changing `apply_coded_values` to parse only domain fields (settled: docs only).
- Read-side time zones and W2 (6.4, 1.6.1).
- Upsert's layer-key canonicalization (6.5), which uses these parsers.
