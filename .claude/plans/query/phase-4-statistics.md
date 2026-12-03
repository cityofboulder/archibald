# Query Phase 4 (statistics, with percentile): detailed plan, draft

> **For future chats:** draft written 2026-12-03 when statistics split out of Phase 3. Settle the
> open questions and finish this plan when Phase 3 is done. Same branch as Phase 3
> (`feat/query-aggregates`). The overview is `.claude/plans/query-plan.md`.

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

## Open questions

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
  DISC)? Depends on 4.0.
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
- **Q12 threshold:** this phase brings `BaseLayer` to about 10 `advancedQueryCapabilities`
  accessors. Decide at 4.3 whether to build a parsed `QueryCapabilities` now or in Phase 7.
- **`_post_mode` revisit (2.3 note):** decide at 4.3 whether count/ids/extent share a helper.
