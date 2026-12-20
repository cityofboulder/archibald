# 1.6.0 Phase 7 (time-zones): detailed plan

> **For future chats:** the plan for Phase 7 only. The overview and progress log are `.claude/plans/1.6-plan.md`.
> Resume at the first unchecked Phase 7 bullet there.

## Context

On a layer whose Date fields are stored in a zone other than UTC, the server returns `outStatistics` min/max and
`groupByFieldsForStatistics` values of a Date field as the field's wall-clock time written as UTC epoch ms (W2).
`statistics()` passes them through, so they're off by the zone's offset at that value: 6 or 7 h early on an
`America/Denver` layer. `query()` and `distinct()` are correct. Evidence: `1.6/phase-0-discovery.md` § Discovery
summary and `discovery/temporal-reads/`.

Phase 7 adds `Layer.time_zone(field)` and uses it to convert those values back to UTC.

- **Branch:** `feat/1.6-time-zones`, cut from the trunk `feat/1.6` after `feat/1.6-key-lookup` merges into it.
- **Public API:** `async Layer.time_zone(field=None) -> tzinfo | None` (new). `statistics()` returns different values
  on non-UTC layers (a fix).
- **Per bullet:** code → review → tests → review → commit when told.

| Bullet | Does |
|---|---|
| 7.0 | Discovery: is `percentile_discrete` on a Date field shifted too? (yes) |
| 7.1 | `serializers/_time_zones.py`: Windows → IANA table, `zone_from_time_reference` |
| 7.2 | `Layer.time_zone(field=None)` |
| 7.3 | `statistics()` converts the shifted Date values to UTC |
| 7.4 | Docstrings, `docs/usage.md`, CHANGELOG |

## Decisions

- **Z1. `async time_zone(field=None) -> tzinfo | None`, public, in the layer metadata section.** Async like
  `fields()`: it reads `_get_layer_metadata()`, which fetches once and then caches. It returns a
  `zoneinfo.ZoneInfo`, or a fixed `datetime.timezone` for an offset that isn't whole hours (Z2). `field` names any
  field; `creationDateField` and `editDateField` from `editFieldsInfo` use `editFieldsInfo.dateFieldsTimeReference`
  when it's there, every other field (and `None`) the layer's `dateFieldsTimeReference`. A field the layer
  doesn't have raises `InvalidParameterError`.
- **Z2. Time reference → zone:**

  | Time reference | Returns |
  |---|---|
  | `timeZoneIANA` set | that zone |
  | absent, null, `timeZone` `UTC`, or `timeZoneIANA` `Etc/UTC` | `ZoneInfo("UTC")` |
  | Windows name, `respectsDaylightSaving` true | the IANA zone it maps to |
  | Windows name, `respectsDaylightSaving` false | the zone's Windows base offset: `Etc/GMT±N` if whole hours, else a fixed `datetime.timezone` |
  | unknown Windows name, or the layer's `datesInUnknownTimezone` true | `None` |

- **Z3. The Windows table is vendored:** each name's IANA zone from CLDR `windowsZones.xml` (the `territory="001"`
  rows) and its base offset from the Windows time zone registry, as a dict in
  `serializers/_time_zones.py`, with the CLDR version and Windows build in its docstring. No new dependency: Windows has no system
  zone database, but pandas already requires `tzdata` there.
- **Z4. The fix lives in `QueryStatisticsOperation.execute`,** after the group-by renames and before
  `StatisticsResult` is built, so `to_frame()` with or without `parse_dtypes` gets the right values. Converted:
  `min`, `max` and `percentile_discrete` of a Date field, and Date group-by values (7.0: the percentile shifts too). Each value is read as wall time in the source field's zone (Z1) and converted to UTC epoch ms. Other
  statistics, other field types and nulls are left alone.
- **Z5. A wall time in the repeated fall-back hour converts to the earlier instant** (user, 2026-12-20). The true
  one can't be recovered. A wall time in the skipped spring-forward hour can't occur: the server only converts
  real instants.
- **Z6. When `time_zone()` gives `None` or UTC, values are left as the server sent them,** with no warning. There's
  no zone to convert from.
- **Z7. CHANGELOG:** `### Added` `time_zone()`; `### Fixed` the statistics shift, saying that callers who corrected
  these values themselves should stop.

## Where we stand (`feat/1.6-key-lookup` @ Phase 6 done)

- `statistics()` (`services/layer.py`) resolves the filter and calls `QueryStatisticsOperation.execute`
  (`operations/query/statistics.py`), which fetches the pages, renames qualified group-by fields, and builds
  `StatisticsResult(rows, fields)`. Each `StatisticSpec` carries `name`, `field`, `statistic` and `value`.
- Layer metadata is cached by `Layer._get_layer_metadata()`; `fields()` and `objectid_field()` read it.
- Captured metadata (`discovery/`) shows servers send `timeZoneIANA` `Etc/UTC` for UTC layers, and one layer sends
  a Windows name (`Eastern Standard Time`) with no `timeZoneIANA`, so the table is needed.
- `discovery/temporal-reads/probe_read_formats.py` already requests min/max over every temporal field, editor
  fields, and counts grouped by each Date field.

## 7.0 Discovery

Extend `probe_read_formats.py` to request `percentile_discrete` (0.5) over each Date field, next to min/max. The user
runs it on the Enterprise layer (`IT/APITesting/FeatureServer/0`, `America/Denver`). Record the result in
`discovery/temporal-reads/README.md` and settle Z4's percentile clause.

**Result (2026-12-20, run 6):** shifted like min/max (−7 h on a winter median); editor fields with a UTC reference
don't shift. Z4 converts it.

## 7.1 `_time_zones.py`

`serializers/_time_zones.py`: the vendored table (Z3) and `zone_from_time_reference(reference: dict | None) ->
tzinfo | None` (Z2). Pure; `datesInUnknownTimezone` is checked by the caller.

Tests (`tests/serializers/test_time_zones.py`, no mocks): one parametrized case per Z2 row, including a Windows
zone with daylight saving off (whole-hour and +5:30 base offsets).

## 7.2 `Layer.time_zone(field=None)`

Reads the cached metadata, picks the reference (Z1), returns `zone_from_time_reference`'s answer, or `None` for
`datesInUnknownTimezone`.

`make_layer_metadata` gains `date_fields_time_reference`, `edit_fields_info` and `dates_in_unknown_timezone`
keywords (default: absent, so existing tests are unchanged).

Tests (`TestTimeZone`): the layer's zone; an editor-tracking field with its own reference; an editor field without
one falls back to the layer's; `datesInUnknownTimezone` gives `None`; unknown field raises.

## 7.3 `statistics()` correction

In `execute` (Z4): for each converted column, `time_zone(source field)`; if it's a non-UTC zone, convert that
column's values (Z5, Z6). A private helper in `_time_zones.py` does the vectorized conversion, epoch ms in, epoch
ms out.

Tests:
- `tests/serializers/test_time_zones.py`: the conversion, a winter and a summer Denver value, a fall-back-hour value
  (earlier instant), nulls kept.
- `tests/operations/query/test_statistics.py`: min/max and group-by values converted on a Denver layer; untouched on a UTC
  layer and when the zone is `None`; `count` and non-Date fields untouched; an editor field uses its own zone.

## 7.4 Docs

Docstrings for `time_zone()` and `statistics()`. Guide: `time_zone()` under § Layer metadata, with a `tz_convert`
example; a line under § Statistics that Date values come back as UTC instants. CHANGELOG per Z7.

**Done when (each bullet):** its tests pass, pyright and Pylance are clean on the changed files, and the full suite
passes before commit.

## Out of scope

- Reading naive datetimes in the layer's zone (DC1, 2.0).
- Using `time_zone()` for upsert key lookup (keys use ±14 h ranges, R16-5).
