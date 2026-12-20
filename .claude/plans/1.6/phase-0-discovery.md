# 1.6.0 Phase 0 (discovery): research notes

> **For future chats:** research gathered before and during 1.6.0, moved here from the three overview plans
> when they were merged into `.claude/plans/1.6-plan.md` (2026-12-17). Decisions live in the overview; raw
> captures in `discovery/upsert-sync-perf/`, `discovery/date-coercion/`, `discovery/temporal-reads/`. The upsert
> lookup's own findings (F1–F7) stay in `1.6/phase-6-key-lookup.md`.

## Upsert and sync: the problem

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
- No new result fields. Callers work out unchanged rows from counts they already have (see UP5).

## Date write path (phases 1–3)

`_coerce_datetime` (`serializers/_coercions.py`) turns a column bound for an `esriFieldTypeDate` field into epoch
ms for `applyEdits`. Upsert Phase 1 gives it a second job: canonical keys, where a key from the caller's frame and
one from the layer must be equal whenever they name the same instant. Bullet 6.2 adds coercers for `DateOnly`,
`TimeOnly` and `TimestampOffset` (in the working tree, uncommitted), built on a shared vectorized core
(`_split_wall_offset`: wall-clock time + UTC offset) that `_coerce_datetime` doesn't use.

### Facts

- **Wire (discovery F5 and the round trip, `discovery/upsert-sync-perf/README.md`):** `Date` accepts epoch ms and
  ISO `…Z`, returns UTC epoch ms. The three new types accept and return the ISO strings the new coercers send;
  all 15 round-trip cases through `Layer.append` were stored exactly as sent (2026-12-16).
- **Reads:** `to_frame()` gives Date as epoch ms (int, or float with nulls; a single raw row also came back
  float); `to_frame(parse_dtypes=True)` gives `datetime64[ms, UTC]`.
- **Literals** on Date are read in the layer's declared zone (F1, F7); 6.4 renders them in
  `Layer.time_zone()`.
- **Speed** (200k rows): the current `_coerce_datetime` takes 0.02 s on a tz-aware column. The new coercers take
  0.3–0.6 s on tz-aware columns and 1.2–2.5 s on strings or Python objects, where pandas runs regex string
  methods per element. pyarrow makes those 1.3–1.6× faster and is used automatically when installed.

### How `_coerce_datetime` works today

1. **Classify:** an all-number column is epoch ms; in any other column, numbers are unparseable.
2. **Parse** with one `pd.to_datetime(errors="coerce")` call; pandas infers one format from the first value.
3. **Zone:** aware → UTC; naive → assumed UTC, with a warning.
4. **Truncate** to ms. 5. **Encode** as int in an object Series, `None` for nulls.
6. **Warn**, gated by `warn` (6.1), at a hard-coded `stacklevel=5`.

### Defects (reproduced 2026-12-16)

| # | Input | Result | Kind |
|---|---|---|---|
| A | ISO strings with different offsets (any DST zone across the year) | `ValueError: Mixed timezones detected` | crash |
| B | aware objects in different zones | later zones → null, "could not be parsed" | valid data lost |
| C | naive and aware objects mixed | the aware one → null | valid data lost |
| D | `["2024-03-05", "03/06/2024"]`, and reversed | the second one → null | depends on row order |
| E | `"05/03/2024"` | May 3 (month first), no warning about it | silent guess |
| F | `1709671530` (epoch **seconds**) | 1970-01-20, no warning | silent wrong value |
| G | `"1709671530000"` (epoch ms as text) | null + warning | |
| H | `date(2024, 3, 5)` | midnight UTC = Mar 4 17:00 in Denver | naive policy |
| I | naive datetimes generally | assumed UTC, whatever the layer declares | naive policy |

Structural:
- **Parsing and policy are fused.** The write wants lenient + warn; 6.3 wants strict + raise. Today that's
  a `warn` flag, and 6.3 has to re-derive afterwards which `None`s were failures and which conversions were lossy.
- **`stacklevel` depends on call depth**, which differs between `serialize_features` and `_resolve_keys`.
- **Date doesn't share the temporal core** the three new types use.
- D and E are the column-wide form of the guessing rejected for `format="mixed"`; I contradicts 6.4's literals,
  which treat the declared zone as the meaning of a wall-clock time.

### Unknowns (discovery, not opinion)

Phase 0 results are in `discovery/date-coercion/README.md` (F8–F11), from `probe_declared_zone.py` on the City's
Enterprise 11.5 dev layer `IT/GoGovRequestsDev/FeatureServer/0`, republished as `America/Denver` (2026-12-16).

- **U1. Resolved (F8): epoch ms are read as UTC** on a layer declared `America/Denver`, in both DST seasons, by raw
  `applyEdits` and by `Layer.append`. Today's writes of aware values are right; the declared zone only affects
  literals (F1 confirmed there for written rows).
- **U2. Resolved (F9): Enterprise 11.5 rejects every ISO string for Date** (`…Z`, offset and naive alike: "Setting
  of value for CLOSEDT failed."); AGOL accepts `…Z`. Epoch ms is the only portable wire form, so Date strings must
  keep being converted, never passed through.
- **U3. Open, low priority.** What Esri's own clients do with naive datetimes. DC1 no longer waits on it.

### Found in Phase 0 (outside the coercer, but they change what it must guarantee)

| # | Finding | Effect |
|---|---|---|
| J | **F10:** the Enterprise layer stored whole seconds (`.250` → `.000`); AGOL keeps ms. Field JSON is the same either way (`length: 8`, no precision property). Later (temporal-reads runs 2–5): the server rounds half up, not truncates, and a field with `"precision": 1` keeps ms, so the precision property does tell them apart when present. | Writes lose ms silently on such layers (server side, nothing to fix). **Upsert keys with ms never match** after their first write: the incoming `…250` vs stored `…000` → an add on every run. DC10. |
| K | **F11:** `editFieldsInfo.dateFieldsTimeReference` is `UTC` while the layer declares `America/Denver`. | Editor-tracking fields (`created_date`, `last_edited_date`) take UTC literals; other Date fields take Denver ones. 6.4 assumes one zone per layer: wrong for a tracking-field key (allowed by D8) and for `Layer.time_zone()`'s docstring. DC11. |

## Temporal reads and field precision (phases 4–5)

Date coercion (`1.6-plan.md`) gave the write path coercers for all four temporal field types. The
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
reworded and committed (`d672b9c`, Phase 3.3). A write-side warning or
deliberate rounding for Date fields without `precision: 1` is possible now; that's a date-coercion follow-up,
not this plan.

**W2 (a 1.x bug, outside this plan).** Statistics min/max and Date group-by values come back as the field's zone
wall clock written as UTC epoch ms; `statistics()` passes them through. The zone is the field's own: the layer's
`dateFieldsTimeReference`, or `editFieldsInfo.dateFieldsTimeReference` for editor fields. Esri's docs are silent
on statistics and say queries return UTC. Fixing it needs 6.4's `Layer.time_zone(field)`. Decided (user, 2026-12-17):
its own GitHub issue, fixed in a 1.6.1 patch once `Layer.time_zone(field)` has shipped in 1.6.0. Revised
2026-12-20: fixed in 1.6.0, Phase 7 (R16-2).
