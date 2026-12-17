# Plan (draft): read DateOnly, TimeOnly and TimestampOffset with `parse_dtypes=True`

> **Status: draft, 2026-12-17.** Decisions R1–R8 for review. Phase 0 done 2026-12-17 (Enterprise 11.5 runs 1–4,
> AGOL, a public scan; U1–U5 answered; R1–R5 hold, R3 and R4 notes amended). W1's docs fix awaits review; W2 is a
> separate 1.x bug. Phase files are written when each phase starts.
>
> **Branch:** `feat/temporal-reads`, cut after `feat/date-coercion` merges into trunk `feat/upsert-sync-perf` (R8).

## Context

Date coercion (`date-coercion-plan.md`) gave the write path coercers for all four temporal field types. The
read path still knows only Date: `ESRI_TO_PANDAS` (`serializers/_coercions.py:27`) has no entry for DateOnly,
TimeOnly or TimestampOffset, so `to_frame(parse_dtypes=True)` returns the server's strings unchanged. The
date-coercion Phase 3 plan listed this as out of scope.

Who reads it: callers of `query()`, `distinct()` and `statistics()` on layers with these field types (ArcGIS Pro
3.2+ / Enterprise 11.2+ data), mostly City scripts that read with `parse_dtypes=True`, compare or compute on the
values, and write back through `append`/`apply_edits`/`upsert`/`sync`.

### Facts (checked 2026-12-17 on `e08c94b`)

- **Wire, AGOL `f=json`** (`discovery/upsert-sync-perf/README.md` § Coercer round trip): `"2024-03-05"`,
  `"13:45:30"` / `"13:45:30.250"`, `"2024-03-05T13:45:30.25-07:00"` (fraction trimmed, `Z` → `+00:00`). The
  write coercers re-render every stored value to the same string.
- **`Layer.query()` defaults to `return_geometry=True`, which requests `f=geojson`**
  (`operations/query/query.py:97`); `to_frame()` then reads `properties`. GeoJSON carries every temporal type
  exactly as `f=json` does (Phase 0).
- **Read path:** `decode_frame` → `enforce_types(direction="from_esri")` → one `ESRI_TO_PANDAS` lambda per field
  type, `Callable[[pd.Series], pd.Series]`. `QueryResult` (`to_frame`, `to_geodataframe`) and `StatisticsResult`
  share it, so `distinct()` and `statistics()` pick up new entries for free.
- **`apply_coded_values=True` converts every field's type, not only fields with a domain**, whenever any field
  in the result has a coded-value domain (`decode_frame`, `_coercions.py:556`). `docs/usage.md:539` says it
  applies "for any field that has a domain". Adding map entries therefore also changes `apply_coded_values=True`
  output on layers with a coded-value domain anywhere.
- **Upsert and sync read with `to_frame()`**, no `parse_dtypes` (`layer.py:1497`): unaffected.
- **pandas 3.0.3:** `pd.to_datetime` on ISO strings with mixed offsets raises `ValueError: Mixed timezones
  detected`; pandas has no time-of-day dtype and no column dtype for per-value fixed offsets.
- **Prototypes** (scratchpad, 2026-12-17), all through the current `PANDAS_TO_ESRI` coercers:
  - DateOnly as `datetime64[ms]` naive midnight → re-renders `"2024-03-05"`. 200k strings: 0.05 s.
  - TimeOnly as `datetime.time` objects → re-renders `"13:45:30"`, `"13:45:30.250"`. 200k: 0.18 s.
  - TimestampOffset as `Timestamp` objects with their own fixed offsets → re-renders every input string exactly
    (`.250` → `.25`, as the server does). Built per distinct offset from `_split_wall_offset`: 200k in 0.95 s
    (`Series.map(pd.Timestamp)`: 5.2 s).
  - TimestampOffset as `datetime64[us, UTC]` → re-renders as `"…T20:45:30.25+00:00"`: **a read-then-write
    changes every stored offset to `+00:00`.**

### Discovery summary (Phase 0, 2026-12-17)

Detail and raw files: `discovery/temporal-reads/README.md`. Probe runs add 7 known rows and delete them.

| Run | Layer | Zone (declared / preferred / editor) | Covers |
|---|---|---|---|
| Enterprise 1 | `IT/APITesting/FeatureServer/0`, 11.5 | Denver / — / — | wire formats, GeoJSON, statistics (no Date field) |
| Enterprise 2 | same, `DateField` added | Denver / — / — | Date rounding, Date GeoJSON, W2 found |
| Enterprise 3 | same, republished | Denver / Los Angeles / — | preferred zone, group-by, distinct |
| Enterprise 4 | same, editor tracking added | Denver / Los Angeles / UTC | editor fields |
| Enterprise 5 | same, `DateField` migrated to high precision | Denver / Los Angeles / UTC | `precision: 1` Date |
| AGOL | `ArchibaldTestLayer/FeatureServer/0`, v12 | UTC / — / — | AGOL storage, `precision: 1` Date |
| Public scan | 46 layers, 92 Date fields (read-only) | null, UTC, Denver, GMT+7, Eastern | W2 across servers, precision in the wild |

**Wire formats** (`f=json` and `f=geojson` identical on both servers, every type; nulls are JSON `null`, which
`to_frame()` gives as `nan` in a pandas `str` column):

| Type | AGOL | Enterprise 11.5 |
|---|---|---|
| DateOnly | `"2024-03-05"` | same |
| TimeOnly | `"13:45:30"`, `"13:45:30.250"` | `"13:45:30"` (whole seconds) |
| TimestampOffset | `"2024-03-05T13:45:30.25-07:00"` (fraction trimmed), `Z` → `+00:00` | same, fraction always 3 digits (`.250`, `.100`) |
| Date | epoch ms, int | same |

**Stored precision** (sent → returned):

| Sent | Date, `precision: 1` (AGOL; Enterprise run 5) | Date, no `precision` (Enterprise runs 2–4) | TimeOnly, AGOL | TimeOnly, Enterprise | TimestampOffset (both) |
|---|---|---|---|---|---|
| `.250` | `.250` | `:30` | `.250` | `:30` | ms kept |
| `.499` | `.499` | `:30` | `.499` | `:30` | ms kept |
| `.500` | `.500` | `:31` | `.500` | `:31` | ms kept |
| `23:59:59.999` | `.999` | next day `00:00:00` | `.999` | `00:00:00` (wraps) | ms kept |

**For Date, `precision` predicts it:** the same Enterprise field rounded without the key and kept ms after its
migration to high precision (`"precision": 1`). The key exists only on Date fields. Public scan: 87 Date fields
without it never hold ms. TimeOnly never has the key, yet AGOL keeps ms and Enterprise rounds, so nothing
predicts TimeOnly.

**Date values by read path** (shift from the true instant; Enterprise runs 2–4 and the public scan):

| Read path | archibald method | Date field, non-UTC declared zone | Editor field (UTC reference) on that layer | null or UTC zone |
|---|---|---|---|---|
| query `f=json` / `f=geojson` | `query()` | 0 | 0 | 0 |
| `returnDistinctValues` | `distinct()` | 0 | 0 | 0 |
| `outStatistics` min/max | `statistics()` | **zone offset at the value** | 0 | 0 |
| `groupByFieldsForStatistics` values | `statistics(group_by=)` | **zone offset at the value** | 0 | 0 |

Public scan by declared zone: `null` 63 fields and UTC 18, no shift; Denver 5 (−6/−7 by DST), `Etc/GMT+7` 1
(−7), Eastern on 10.9.1 1 (−5). FeatureServer and MapServer alike. A preferred zone (Los Angeles, run 3) changes
nothing.

**Phase 0 questions:**

| # | Question | Answer |
|---|---|---|
| U1 | Enterprise `f=json` strings | AGOL's formats; TimestampOffset keeps 3 ms digits, TimeOnly whole seconds (W1) |
| U2 | `f=geojson` | identical to `f=json` for all four types |
| U3 | `outStatistics` min/max | same strings; returned fields keep the source type, so new map entries apply; TimestampOffset compares instants; Date shifted (W2) |
| U4 | Nulls | JSON `null`; `nan` in a pandas `str` column |
| U5 | `parse_dtypes=True` today | `str` columns with `nan` nulls on every read path |

Prototype parsers checked against that input (pandas `str` with `nan`, 3-digit and trimmed fractions,
`+05:30`): all parse, nulls → `NaT`.

**W1 (write side).** A Date field without `"precision": 1` stores the nearest second, half up; with it, ms are
kept (both servers). Enterprise TimeOnly rounds the same way; AGOL TimeOnly keeps ms; no metadata tells them
apart. The date-coercion Precision bullet (`docs/usage.md`, committed `a34b4c5`) said "drop the milliseconds";
reworded in the working tree on `feat/date-coercion` (uncommitted, for review). A write-side warning or
deliberate rounding for Date fields without `precision: 1` is possible now; that's a date-coercion follow-up,
not this plan.

**W2 (a 1.x bug, outside this plan).** Statistics min/max and Date group-by values come back as the field's zone
wall clock written as UTC epoch ms; `statistics()` passes them through. The zone is the field's own: the layer's
`dateFieldsTimeReference`, or `editFieldsInfo.dateFieldsTimeReference` for editor fields. Esri's docs are silent
on statistics and say queries return UTC. Fixing it needs upsert 1.4's `Layer.time_zone(field)`. Decided (user, 2026-12-17):
its own GitHub issue, fixed in a 1.6.1 patch once `Layer.time_zone(field)` has shipped in 1.6.0.

## Decisions (R1–R8 approved 2026-12-17; R5 amended)

- **R1: DateOnly → `datetime64[ms]`, naive midnight.**
  - Options: (a) `datetime64[ms]` naive; (b) `datetime.date` objects; (c) pyarrow `date32` (pyarrow isn't a
    dependency).
  - **Recommend (a).** Vectorized, `.dt` works, sorts and compares; writes back the same date (prototype). Naive
    keeps it visibly different from Date, which reads as `datetime64[ms, UTC]`. Cost: a caller sees a midnight
    time component.
- **R2: TimeOnly → `datetime.time` objects (object column).**
  - Options: (a) `time` objects; (b) `timedelta64` since midnight; (c) pyarrow `time64`.
  - **Recommend (a).** The natural Python type, and the write path already accepts it. (b) is vectorized but the
    write path rejects `timedelta`, so a read-then-write would need a new accepted input.
- **R3: TimestampOffset → `Timestamp` objects, each with its own fixed offset (object column).**
  - Options: (a) per-value offsets in an object column; (b) `datetime64[ms, UTC]`; (c) a UTC column plus an
    offset column.
  - **Recommend (a).** Only (a) round-trips: (b) rewrites every stored offset to `+00:00` on write-back
    (prototype), silently. Enterprise returns `.250`, the write path sends `.25`; both store the same value
    (U1). (c) changes the frame's shape. Cost: no `.dt` accessor; the guide shows
    `pd.to_datetime(df[col], utc=True)` for callers who want instants.
- **R4: nulls are `NaT` (DateOnly) and `None` (TimeOnly, TimestampOffset).** As the write path's object
  columns. U4: they arrive as `nan` in a `str` column (pandas 3), never `""`.
- **R5: no error handling for unexpected values.** Amended by the user, 2026-12-17: the server's response is
  dependable (Phase 0, every run), and no other `ESRI_TO_PANDAS` entry handles errors, so the parsers don't either:
  no null-and-warn, no special raise. Nulls stay null (R4). Supersedes the rev-1 recommendation (null +
  `UserWarning`).
- **R6: placement.** Parsers `parse_date_only`, `parse_time_only`, `parse_timestamp_offset` in
  `serializers/_temporal.py` beside the `render_*` they invert, reusing `_split_wall_offset` and `_parse_offsets`;
  three entries in `ESRI_TO_PANDAS`. No new module; the map's signature stays `Series → Series`.
- **R7: versioning — `### Changed` in 1.6.0.**
  - It changes `parse_dtypes=True` output (strings → parsed values), and `apply_coded_values=True` output on
    layers with a coded-value domain (Facts). Code doing string operations on these columns breaks.
  - Options: (a) Changed in 1.6.0; (b) hold for 2.0; (c) opt-in flag in 1.x, default in 2.0.
  - **Recommend (a).** The field types are new and rare, `parse_dtypes=True` already promises "pandas types from
    the ESRI types", and today's strings are a gap in that promise. (c) adds a flag to deprecate later. Your call.
- **R8: branch.** `feat/temporal-reads` needs `serializers/_temporal.py`, which exists only on
  `feat/date-coercion`. Cut it from `feat/upsert-sync-perf` once date-coercion merges there, and merge it back
  for 1.6.0, as date-coercion did.

### Settled (user, 2026-12-17)

- **Field precision joins 1.6.0.** `layer.fields()` reports each field's precision, and the write coercers (and
  upsert's canonical keys) round where the server would: a Date field without `"precision": 1` to the nearest
  second, half up. This makes sent values equal stored values and replaces date-coercion decision 10's blanket
  whole-second keys. TimeOnly has no metadata (Enterprise rounds, AGOL keeps): open decision for that phase.

- **`apply_coded_values` gets a docs fix only.** `docs/usage.md:539` changes to say every column is converted
  when any field in the result has a coded-value domain. The code stays.

## Phases (sketch)

- **Phase 0: Enterprise discovery.** `discovery/temporal-reads/probe_read_formats.py`, run by the user on their
  Enterprise layer: adds 5 rows, reads them through `f=json`, `f=geojson`, `outStatistics` and archibald's
  `query`/`statistics` (both `parse_dtypes` settings), deletes them.
  - [x] 0.1 Probe script (ruff and pyright clean; not yet run against a server)
  - [x] 0.2 User runs it; findings U1–U5 into `discovery/temporal-reads/README.md`, R1–R5 amended
- **Phase 1: read parsers.** Details: `temporal-reads/phase-1-parsers.md` (written when it starts).
  - [ ] 1.1 Parsers in `_temporal.py`, `ESRI_TO_PANDAS` entries; tests in `tests/serializers/`
  - [ ] 1.2 Read-path docstrings (`to_frame`, `to_geodataframe`, `parse_dtypes` args) name the new types
- **Phase 2: docs and CHANGELOG.**
  - [ ] 2.1 `docs/usage.md`: types per field in § Converting results; the `apply_coded_values` sentence (settled)
  - [ ] 2.2 CHANGELOG `### Changed` (R7)

## Out of scope

- Changing `apply_coded_values` to convert only fields with a domain (settled: docs only).
- Read-side naive Date handling and declared zones (date-coercion decision 1; upsert 1.4).
- W2, the Date statistics shift (its own issue, after upsert 1.4).
- Upsert/sync key normalization for TimestampOffset (upsert 1.3/1.4), though it may reuse R3's parser.

## Progress log

- 2026-12-17: Plan drafted (R1–R8 for review). `apply_coded_values` settled as docs-only. Phase 0 probe written;
  waiting on the user's Enterprise run.
- 2026-12-17: Phase 0 done: the user ran the probe on Enterprise 11.5 (`IT/APITesting/FeatureServer/0`), 5 rows
  added and deleted. U1–U5 answered; GeoJSON and statistics match `f=json`. R1–R5 hold (R3, R4 notes amended).
  New: W1, Enterprise rounds TimeOnly to whole seconds and wraps `23:59:59.999` to `00:00:00`. Next: review
  R1–R8 and W1, then write the Phase 1 file.
- 2026-12-17: Second probe run with a Date field (7 rows, all deleted). W1 settled: Date and TimeOnly round to
  the nearest second, half up; usage Precision bullet reworded in the working tree on `feat/date-coercion`.
  New W2: Date `outStatistics` min/max come back as local wall time encoded as UTC (1.x bug, out of scope).
- 2026-12-17: Esri docs checked (silent on statistics; 11.2 `precision` property: 1 = ms kept). Public read-only
  scan `scan_public_statistics.py` confirmed W2 across 46 layers. Probe extended (all Date fields, precision,
  editor fields, group-by, distinct, `--anonymous`, per-run file names) for the republished Enterprise layer and
  AGOL. Precision still unconfirmed on Enterprise: needs a write to a `precision: 1` field.
- 2026-12-17: AGOL run (UTC layer): no rounding anywhere (Date `precision: 1`, TimeOnly, TimestampOffset keep ms);
  TimeOnly has no `precision` key on either server, so metadata can't predict its rounding. Enterprise run 3
  (preferred zone LA): preferred zone has no effect; W2 includes Date group-by values, not distinct. Still open:
  a `precision: 1` Date field on Enterprise; editor-tracking fields on a non-UTC layer.
- 2026-12-17: Enterprise run 4 (editor tracking, UTC reference): editor fields aren't shifted, so W2 follows each
  field's own time reference. Phase 0 findings consolidated into § Discovery summary.
- 2026-12-17: Enterprise run 5 (`DateField` migrated to high precision, `"precision": 1`): ms kept exactly. For
  Date, `precision` predicts rounding; TimeOnly stays unpredictable. Phase 0 digging complete.
- 2026-12-17: R1–R8 approved; R5 amended (no error handling, as the other `ESRI_TO_PANDAS` entries). W2 becomes a 1.6.1 issue after
  `Layer.time_zone(field)`. Field precision and targeted rounding added to 1.6.0. Plan reorganization proposed
  (one 1.6.0 plan, one trunk), pending the user's go-ahead.
