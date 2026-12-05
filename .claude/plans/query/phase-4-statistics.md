# Query Phase 4 (statistics, with percentile): detailed plan

> **For future chats:** same branch as Phase 3 (`feat/query-aggregates`), which merges into
> `feat/query` after Phase 4. The overview is `.claude/plans/query-plan.md`. 4.0 is done;
> decisions are below; 4.1 details are in "4.1 design".

## Decisions (2026-12-03, after 4.0)

- **S1/S5 (amended 2026-12-03, 4.2 review):** tuples only, option (a). Percentiles are
  `(field, statistic, value)` with an optional 4th `"asc"`/`"desc"`. Each tuple becomes an
  internal frozen `StatisticSpec` (the `QueryFilter` pattern), so code past the parse step sees
  one shape. Was: a public `Percentile` class mixed with tuples (dropped, since two shapes in
  one dict hurt usability). Spatial aggregates (S6) would be more `StatisticSpec` variants.
- **S2:** pandas order, `{"n": ("OID", "count")}` → `(field, statistic)`.
- **S3 (amended with S1):** the optional 4th tuple element, `"asc"` (default) or `"desc"`.
- **S4:** no per-row item; `rows` plus `to_frame()`.
- **S7:** `statistics_fields` types `min`/`max` (and PERCENTILE_DISC, 4.2) outputs from the source
  layer field, overriding the response.
- **S8: (a).** When the response `fields` is empty, build them from the request.
- **S9:** client-side `InvalidParameterError` for percentile `value` outside [0, 1], CONT on a
  non-numeric field, and percentile + `having` (4.2).
- **O2 (amended by the user):** `apply_coded_values` goes **last**, since it's an archibald
  option rather than an ESRI one: `statistics(stats, *, group_by, having, where, geometry, in_sr,
  spatial_rel, relation_param, distance, units, apply_coded_values)`.
- **Q12:** the parsed `QueryCapabilities` is built in Phase 7, not here. Phase 4 adds individual
  `supports_*` accessors.

## Context

- Phase 3 brings `fetch_aggregate_pages` and `supports_pagination_on_aggregated_queries`; grouped
  statistics reuse both (P3, P5 in the Phase 3 plan). P2's default `orderByFields` applies to
  grouped statistics.
- **Percentile is now in scope** (2026-12-03; was out of scope in §9 and Q11).
- **Capability flags (2026-12-03):** `supportsStatistics`, `supportsHavingClause` and
  `supportsPercentileStatistics` are `true` on City FS, City MS (11.5) and AGOL.

## Esri docs on percentile (Enterprise query page, read 2026-12-03)

- `statisticType`: `PERCENTILE_CONT` (interpolated) or `PERCENTILE_DISC` (a value from the data).
- Extra key `statisticParameters: {"value": 0.9, "orderBy": "ASC" | "DESC"}`; `orderBy` defaults
  to ASC. Doc example: values 1–10 at 0.9 → ASC gives 9, DESC gives 2 (so DESC p is not ASC 1−p
  for DISC).
- Gated by `advancedQueryCapabilities.supportsPercentileStatistics`.
- **"Percentile statisticTypes cannot be used with the havingClause parameter."**
- Value range and allowed field types are not documented. Nothing said about group by.
- Since 10.8 (hosted, relational store) / 10.8.1 (Pro-published, enterprise gdb).

## 4.0 findings (probed 2026-12-03)

Script: `C:\Users\nestj1\query-captures\percentile.py`. Raw responses: `raw\percentile.json`.
Layers are the Phase 0 mode layers: SAMPS on City FS and MS (11.5), and the AGOL parcels layer.
FS and MS returned identical results on every probe.

- **Output type (`fields`):**

  | | Enterprise 11.5 | AGOL |
  |---|---|---|
  | `PERCENTILE_CONT` | Double | Double |
  | `PERCENTILE_DISC` | source type (Integer, SmallInteger, Date, GUID) | **always Double**, even when the value is a string (`'146319315004'` from a String field) |

  So AGOL's `fields` lies for DISC on non-numeric fields. Without a fix, `to_frame(parse_dtypes=True)`
  would coerce a string column to float (→ S7).
- **CONT vs DISC:** CONT interpolates (OIDs 1–4 at 0.5 → 2.5); DISC returns a data value (→ 2).
  JSON values can be integers even when typed Double (CONT at 0 → `1`).
- **`orderBy: DESC`** works on all three; lowercase `desc` is accepted. Matches the docs example:
  1–10 at 0.9 → ASC 9, DESC 2. For DISC, DESC at p is not ASC at 1−p (that gives 1).
- **`value`:** `0` and `1` work (min and max). `1.5` and `-0.1` → 400 with generic messages
  ("Unable to complete operation" / "Unable to perform query"), so validate the range client-side.
  A string `"0.9"` is accepted. Missing `statisticParameters` → 400.
- **`statisticType` casing:** lowercase `percentile_cont` is accepted on all three.
- **Field types:** CONT on a String, GUID or Date field → 400 (generic). DISC works on String,
  GUID and Date (Date as epoch ms typed `Date` on Enterprise). Both work on SmallInteger and Double.
- **Group by:** works on all three; one value per group. Group-by field first (Enterprise) or last
  (AGOL) in `fields`, as Phase 0 found.
- **`having` + percentile:** 400 on all three (generic message), as documented. Raise client-side.
- **Mixing:** percentile, a second percentile on the same field, and basic types in one request
  all work.
- **No match (corrects Phase 0, which tested only basic statistics without group by):**

  | Request (`where=1=0`) | Enterprise 11.5 | AGOL |
  |---|---|---|
  | basic only, ungrouped | `fields` + one row (`n=0`) | same |
  | with a percentile, ungrouped | `fields`, **zero rows** | **`fields: []`**, zero rows |
  | grouped (basic or percentile) | `fields`, zero rows | **`fields: []`**, zero rows |

  So Q16's "`fields` is always present" is false for AGOL whenever the result is empty (→ S8).
- **Qualified group-by names on joined layers** (City MS `util/CISAreaInfo/MapServer/0`, 11.5,
  ad hoc probes 2026-12-03). Enterprise renames each qualified group-by field
  (`UTIL.CISWaterArea.HANDSHAKE`) to `<letter>_<last segment>` (`b_HANDSHAKE`) in both `fields`
  and row attributes:
  - The letter is the **source table's alias**, not the field's position: CISWaterArea → `b`,
    CISWaterInterface → `c`, in any group-by order. Two fields from one table share a letter
    (`c_ACCOUNTTYPE`, `c_ACCOUNTSTATUS`).
  - Response `fields` keep the `group_by` order (`c_ACCOUNTTYPE, b_HANDSHAKE, n`), so two fields
    with the same last segment (`b_OBJECTID`, `c_OBJECTID`) are told apart by order.
  - The `fields` entry keeps the type but loses the domain, and its alias is the renamed name.
  - `orderByFields` and `havingClause` take the **qualified** name; the renamed name in
    `orderByFields` → 400.
  - An output name equal to the renamed name (`b_HANDSHAKE`) gives two `fields` entries with one
    name and only one value per row, so **data is silently lost**.
  - Ungrouped `min`/`max` on qualified fields return the output name and the source type.
- **Not probed:** `supportsApproxPercentileStatistics` (AGOL only, not in the Enterprise docs).
  Out of scope, like spatial aggregates.

## Spatial aggregates (probed 2026-12-03; out of scope, S6)

Not in the Enterprise query docs. Probed live on the AGOL layer (read-only, ad hoc script not kept):
- Types `EnvelopeAggregate`, `CentroidAggregate`, `ConvexHullAggregate`. Advertised by
  `advancedQueryCapabilities.supportsSpatialAggregationStatistics` plus the list
  `supportedSpatialAggregationStatistics`. **AGOL only**: City FS/MS 11.5 have neither key.
- `onStatisticField` is ignored (a non-field value works); `outStatisticFieldName` names the output.
- Response: `geometryFields` (each `esriFieldTypeGeometry` with its own `geometryType`: Envelope,
  Point, Polygon) separate from `fields`; each row has `aggregateGeometries: {name: ESRI JSON}`
  next to `attributes`. Top-level `spatialReference`; `outSR` honored.
- Mixes with regular statistics; several aggregates per request; `groupByFieldsForStatistics` →
  one geometry per group; `having` works. No match → one row, geometry `null`.
- `f=geojson` drops them (`geometry: null`), so `f=json` only (already enforced).

## Planned bullets

- **4.0 Discovery** (no code; scripts in `C:\Users\nestj1\query-captures\`): percentile response
  shapes on City FS, City MS and AGOL. Output field type; CONT vs DISC on an integer field;
  DESC; value `0`, `1` and out-of-range (`1.5`, `-0.1`); date and string fields; with group by;
  with `having`/`havingClause` (expect 400); no match.
- **4.1** `decode_frame` refactor (P4) + `StatisticType` + `StatisticsResult` +
  `statistics_params` / `statistics_fields` + `QueryStatisticsOperation` + `statistics()` for
  the basic types (`count, sum, min, max, avg, stddev, var`), `group_by`, `having` (sent as both
  `having` and `havingClause`, Q11). Capabilities: `supports_statistics`,
  `supports_having_clause`. Details carried over from Phase 3 rev 1:
  - `StatisticsResult`: `rows`, `fields: FieldsResult`, `apply_coded_values`; `to_frame(*,
    parse_dtypes=False)` via `decode_frame` (moved out of `QueryResult._parse_and_decode`).
  - `statistics_fields(response_fields, layer_fields, group_by)` (Q16): response `fields`, with
    group-by domains merged from the layer by name.
  - `_resolve_stats`: non-empty; valid types; fields exist; output names don't collide with
    group-by names.
- **4.2** Percentile: `percentile_cont` / `percentile_disc` in the stats spec, serialized with
  `statisticParameters`; `supports_percentile_statistics`; percentile + `having` →
  `InvalidParameterError`.
- **4.3** CHANGELOG `Unreleased` `Added`: `statistics()`, `StatisticsResult`.

## 4.1 design

Commits: `refactor(models)` for `decode_frame`, `refactor(query)` for the paging return, then
`feat(query)` for statistics. Tests follow review (lifecycle).

1. **`decode_frame` (P4).** `QueryResult._parse_and_decode` → `decode_frame(df, fields, *,
   parse_dtypes, apply_coded_values)` in `serializers/_coercions.py`, beside `enforce_types` and
   `recode_domains`. Same logic; `QueryResult` calls it. No behavior change.
2. **`fetch_aggregate_pages` returns `(fields, features)`**, where `fields` is a `FieldsResult`
   built from the first page's `fields` (empty when it's missing). Statistics needs only that,
   so returning the whole first response would expose more than callers use (user,
   2026-12-03). Distinct ignores it.
3. **`StatisticType`** in `models/_literals.py`: `count, sum, min, max, avg, stddev, var`.
   Validated with `validate_literal_values`. Sent lowercase (4.0: casing accepted everywhere).
4. **`serializers/_query.py`:**
   - `statistics_params(stats, group_by, having) -> dict`: `outStatistics` as JSON
     (`statisticType`, `onStatisticField`, `outStatisticFieldName` = the dict key, in dict
     order); with group_by, `groupByFieldsForStatistics` and `orderByFields` = group_by (P2); with
     having, both `having` and `havingClause` (Q11). No `outFields`/`returnGeometry` (Phase 0:
     ignored).
   - `group_by_renames(response_fields, group_by) -> dict[str, str]` (served name → requested
     name): for each `group_by` name in order, the first unclaimed response field that either
     equals it or, for a qualified name, matches `^[a-z]_<last segment>$`. Empty on AGOL and
     unjoined layers. The op renames row keys and response `fields` with it before anything
     else, so columns are the names the caller asked for and the domain merge below finds them.
   - `statistics_fields(response_fields, layer_fields, stats, group_by) -> FieldsResult`, ordered
     group-by fields first, then outputs in `stats` order:
     - group-by: the layer's field definition (brings `domain`; Q16).
     - `min`/`max`: the response entry, with `type` taken from the source layer field (S7).
     - others: the response entry by name; when `fields` is empty (S8a), synthesize `{name,
       type}` with `count` → Integer, else Double. Types only matter for non-empty rows, and S8
       happens only when rows are empty.
     - Response fields arrive already renamed by `group_by_renames`, so qualified group-by
       fields on joined layers get their layer definition and domain too.
5. **`models/statistics_result.py`, `StatisticsResult`** (`@dataclass`): `rows: list[dict]`
   (attributes), `fields: FieldsResult`, `apply_coded_values: bool = False`. `to_frame(*,
   parse_dtypes=False)`: columns in `fields.names` order, so column order is the same on every
   server (Enterprise puts the group-by first, AGOL last). Empty → an empty frame with those
   columns, as with `QueryResult`. Exported from `archibald.models`.
6. **`operations/query/statistics.py`, `QueryStatisticsOperation.execute(query_filter, *, stats,
   group_by, having)`:** `_resolve_stats` → `_resolve_filter` → `statistics_params` →
   `fetch_aggregate_pages` → `group_by_renames` (applied to rows and fields) →
   `statistics_fields` → `StatisticsResult`.
   - `_resolve_stats(stats, group_by, having) -> (stats, group_by)`, following the distinct
     precedent (value checks and layer checks together in the op): stats is a non-empty dict;
     each value is a 2-tuple with a valid `StatisticType`; fields exist; `avg`/`stddev`/`sum`/`var`
     only on numeric fields (added 2026-12-03 by the user; probed the same day: those on Date,
     GUID and String fields give a generic 400 on City FS/MS and AGOL, while `count`/`min`/`max`
     work); group_by isn't `"*"` and
     its fields exist (via `_resolve_out_fields`); output names don't collide with group-by names,
     **or with a qualified group-by's possible rename** (`^[a-z]_<last segment>$`, which loses
     data silently on Enterprise);
     `having` without `group_by` raises (O1).
7. **`BaseLayer`:** `statistics()` (O2 order). Builds the filter with `_resolve_query_filter`,
   then `_check_statistics_capabilities(having)`, which needs `supports_statistics` and, with
   having, `supports_having_clause`. Delegates to `_statistics_op` (made in `__init__`).
   `apply_coded_values` is applied with `dataclasses.replace`, as in `distinct()`.

## 4.2 design (rev 2, approved 2026-12-03)

Option B (S1 amended). One `feat(query)` commit; tests follow review. Mirrors `QueryFilter`:
`BaseLayer` builds and self-validates the specs, then the op runs the checks that need the layer.

1. **Simple names (like `SpatialRel`/`DistanceUnit`).** `StatisticType` gains
   `"percentile_continuous"` (PERCENTILE_CONT) and `"percentile_discrete"` (PERCENTILE_DISC).
   - **P3 (decided 2026-12-03):** `continuous`/`discrete`, Esri's words spelled out (the user's
     pick over `interpolated`/`observed`).
   - `serializers/_query.py`: `ESRI_PERCENTILE_TYPES = {"percentile_continuous":
     "percentile_cont", "percentile_discrete": "percentile_disc"}`. Only percentiles differ, so
     the basic types (already Esri names) need no table entries.
   - An Esri name (`percentile_cont`, any case) raises with a "did you mean" hint, as
     `QueryFilter` does for `spatial_rel`/`units`.
2. **`models/statistics.py`** (also home for spatial aggregates later):
   - `StatisticTuple` (public alias, exported beside `StatisticType`):
     `tuple[str, StatisticType] | tuple[str, StatisticType, float] | tuple[str, StatisticType,
     float, Literal["asc", "desc"]]`. Public `stats` is `dict[str, StatisticTuple]`.
   - `StatisticSpec` (internal, not exported; `@dataclass(frozen=True)`): `name`, `field`,
     `statistic: StatisticType`, `value: float | None = None`, `order: Literal["asc", "desc"] =
     "asc"`. Property `is_percentile`. Built as `StatisticSpec(name, *tuple)`.
   - `__post_init__` (P1): Esri-name hint; `statistic` via `validate_literal_values`; a
     percentile needs `value`, a real number (not `bool`) in [0, 1], and a valid `order`; a basic
     statistic takes no `value`.
3. **`BaseLayer`:**
   - `_resolve_stat_specs(stats) -> list[StatisticSpec]`: stats is a non-empty dict; each value
     a tuple of 2–4 items; build each spec (in dict order).
   - `statistics()`: `_resolve_query_filter` → `_resolve_stat_specs` →
     `_check_statistics_capabilities(specs, having)` → op. The capability check also needs
     `supports_percentile_statistics()` (new accessor, `advancedQueryCapabilities.
     supportsPercentileStatistics`) when any spec is a percentile. No `isinstance` guard needed,
     since specs are already parsed.
   - Docstring: a percentile example; Raises updated.
4. **Op:** `execute(query_filter, *, specs: list[StatisticSpec], group_by, having)`.
   `_resolve_stats(specs, group_by, having) -> list[str]` (group fields) keeps only the checks
   that need the layer or other params: fields exist; numeric-only for `avg`/`stddev`/`sum`/
   `var`/`percentile_continuous` (S9; message suggests `percentile_discrete`); group_by
   checks and name collisions as now; having needs group_by; **percentile + having** raises (S9).
   The shape and literal checks move out to step 3/`__post_init__`.
5. **`statistics_params(specs, group_by, having)`:** `statisticType` via
   `ESRI_PERCENTILE_TYPES.get(s, s)`; percentiles add `statisticParameters: {"value": v,
   "orderBy": "ASC"|"DESC"}` (always sent).
6. **`statistics_fields(response_fields, layer_fields, specs, group_by)`:** `percentile_discrete`
   takes the source layer type, like `min`/`max` (S7; fixes AGOL's Double).
   `percentile_continuous` keeps the response entry, or Double when missing (S8a).

## Open questions (resolved above, kept for history)

- **S1. Stats spec shape with percentile.** Q11 has `dict[str, tuple[StatisticType, str]]`.
  Options:
  - (a) Variable-length tuples: `("percentile_cont", "VALUE", 0.9)`, optional 4th `"desc"`.
    Smallest change; positional meaning gets murky.
  - (b) Tuples for the basic types, plus a small frozen `Percentile(field, value, *,
    method="cont", descending=False)` spec for percentiles.
  - (c) One spec type for everything: `Stat("avg", "VALUE")`, `Stat("percentile_cont", "VALUE",
    value=0.9)`.
  Leaning (b): basic calls stay pandas-like, and percentile params are named.
- **S2. Tuple order.** Q11 is `(type, field)`; pandas named aggregation is `(column, aggfunc)`.
  Match pandas?
- **S3. `orderBy: DESC`.** Expose it, or drop it (callers can compute 1−p for CONT; not exact for
  DISC)? Depends on 4.0. **4.0:** DESC works everywhere and DISC DESC can't be derived from ASC.
  Recommend exposing it as `descending: bool = False`.
- **S7. AGOL DISC types (4.0).** AGOL types every DISC output as Double. Recommend that
  `statistics_fields` take PERCENTILE_DISC (and `min`/`max`) output types from the source layer
  field, overriding the response. Enterprise already agrees, so that changes nothing there.
- **S8. Empty AGOL responses lose `fields` (4.0).** Rows are always empty when this happens, so
  types matter only for column names and empty-frame dtypes. Options: (a) when `fields` is empty,
  build them from the request (group-by layer fields, then output names, with types from the
  layer for min/max/DISC and Double/Integer for the others); (b) build fields from the request
  every time and ignore the response `fields`. (b) brings back the synthesis that Q16 dropped,
  but it gives one code path. Recommend (a).
- **S9. Client-side percentile validation (4.0).** Servers return generic 400s, so recommend
  raising `InvalidParameterError` for: `value` outside [0, 1]; CONT on a non-numeric field
  (String, GUID, Date, ...); percentile with `having`.
- **O1. DECIDED 2026-12-03:** `having` without `group_by` → `InvalidParameterError` in
  `_resolve_stats`.
- **S4. `StatisticsResultItem`?** (raised 2026-12-03) One item per output row, like
  `EditResultItem`: e.g. `group: dict` (group-by values) and `values: dict` (output name →
  value). Weigh against `to_frame()` plus a scalar accessor for the ungrouped case.
- **S5. A class per statistic type?** (raised 2026-12-03) e.g. `Count("F")`, `Avg("F")`,
  `Percentile("F", 0.9, ...)`, each serializing and validating itself. Related to S1 (c).
- **S6. DECIDED 2026-12-03: spatial aggregates stay out of scope.** Niche for City data (AGOL/hosted
  only; a client can get the same from `query()` + geopandas `dissolve`). Phase 4 designs so they
  can slot in later: statistic spec classes (S5) and `StatisticsResult` reading the response's
  `geometryFields` as well as `fields`.
- **O2. Param order:** `statistics(stats, *, group_by, having, apply_coded_values, where, ...filter)`.
- **Q12 threshold: DECIDED 2026-12-03:** the parsed `QueryCapabilities` is built in Phase 7.
- **`_post_mode` revisit (2.3 note): DECIDED 2026-12-03 at 4.3: no helper.** count/ids/extent
  share only the filter-merge + post (two lines); a helper would hide each op's request.
