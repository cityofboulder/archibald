# Phase 0: Discovery (query response modes)

Read-only captures, no branch, no repo code. Run 2026-12-02.

## Tooling

Scripts live outside the repo in `C:\Users\nestj1\query-captures\`. Raw responses are in `raw\`.
- `capture_modes.py` writes `raw\<server>\NNN_<probe>.json` and `raw\summary.txt`. It covers 0.1
  per server, 0.2 per server's dense layer, and 0.3 (raw `orderByFields` plus archibald's own
  `layer.query()`).
- `followups.py` / `followups2.py` write `raw\followups*.json`. They cover null geometry vs extent
  count, `havingClause`, aggregate and distinct paging, domains on group-by fields, and
  date/string/GUID statistics.
- `scout.py` writes `catalog.json`, which records pagination, `maxRecordCount` and OID fields for
  all 228 City layers.

Run any of them with `uv run python C:/Users/nestj1/query-captures/<script>.py` from the repo.

| Server | Mode layer | Dense layer (0.2) |
|---|---|---|
| City Enterprise 11.5 FS | `IT/SAMPSPublic/FeatureServer/0` (point, OID `OID`, 3797 rows, 19 null geometries) | `general/BoulderHexagons/FeatureServer/0` (930,501 polygons) |
| City Enterprise 11.5 MS | `IT/SAMPSPublic/MapServer/0` (same data as the FS) | `plan/AddressPoints/MapServer/0` (70,730) |
| AGOL hosted | `Facilities_Tax_Revenue_Estimates/FeatureServer/0` (parcel polygons, OID `fid`, 131,172) | same layer |

## 0.1 Response shapes

### count (`returnCountOnly`)
- `{"count": n}` on all three servers, including `0` for no match.
- `returnIdsOnly` + `returnCountOnly` returns only `{"count"}` (count wins).

### ids (`returnIdsOnly`)
- `{objectIdFieldName, objectIds}` on all three.
- **No match:** `objectIds: null` on Enterprise FS and MS, `[]` on AGOL.
- **Order:** not guaranteed. Small City sets come back sorted. AGOL and large City sets (hexagons,
  address points) do not. `orderByFields` affects the order.
- **No `maxRecordCount` cap:** there's no `exceededTransferLimit` even at 930,501 ids (City FS),
  70,730 (MS) or 131,172 (AGOL). The Enterprise docs give a separate **1 million** limit on the
  ID array (not reached here).

### extent (`returnExtentOnly`)
- `{extent}`, or `{count, extent}` when combined with `returnCountOnly`. `extent` includes
  `spatialReference` (AGOL: `{"wkid": 102100, "latestWkid": 3857}`). `outSR` is honored.
- **The combined count excludes null-geometry rows.** SAMPS returns `count` 3797 but extent+count
  returns 3778, and the layer has exactly 19 rows with null geometry (FS and MS). So
  `ExtentResult.count` is "features with geometry", not `count()`.
- **No match:**
  - Enterprise FS: `{"xmin": "NaN", ...}` with no `spatialReference`.
  - Enterprise MS: the `NaN` strings plus `spatialReference`.
  - AGOL: `"extent": null`.
- **AGOL:** extent alone and extent+count return slightly different bounds (xmin −11765852 vs
  −11765952). Possibly a cached layer extent. We always send them combined.
- `f=geojson` differs per server (FS: a `bbox` FeatureCollection; MS: `{count, extent: {bbox}}`).
  Modes send `f=json`, so this doesn't matter.

### statistics (`outStatistics`)
- **`fields` array:** present on all three servers, including no-match and grouped responses.
  (**Corrected in Phase 4.0:** AGOL returns `fields: []` for grouped no-match and for no-match
  with a percentile. See `phase-4-statistics.md`.)
- **Names:** `outStatisticFieldName` comes back exactly as sent (`n_Count`, `MAX_NUM`). If it's
  omitted, servers generate different names (Enterprise `COUNT_EXPR0`/`AVG_EXPR1`, AGOL
  `COUNT_fid`/`AVG_actual_value`).
- **Types** (from the `fields` array):

  | Statistic | Enterprise | AGOL |
  |---|---|---|
  | `count` | Integer | Integer |
  | `sum` | **Integer** over a SmallInteger field | Double over a Double field |
  | `min` / `max` | source type (SmallInteger, Date, GUID) | source type (Double, String) |
  | `avg` / `stddev` / `var` | Double | Double |

  Date statistics are epoch-ms integers typed `esriFieldTypeDate`.
- **No match (ungrouped):** one row with `count` 0 and every other statistic `null`. Never zero
  rows.
- **Group by:**
  - The group-by field comes **first** in `fields` on Enterprise and **last** on AGOL. The
    `fields` array carries no `domain`.
  - On the joined CISAreaInfo layer, Enterprise renames the group-by field
    `UTIL.CISWaterArea.HANDSHAKE` → `b_HANDSHAKE`. Distinct keeps the qualified name.
- **Ignored params:** `outFields` and `returnGeometry=true` are ignored. A geometry filter works.
- **`orderByFields`:** on the group-by field or on an output name, works on all three.
- **HAVING: the parameter name differs by server** (corrected 2026-12-02 after the user
  reproduced it in the AGOL query form, which sends `having=`):

  | Server | `havingClause=COUNT(x) > n` | `having=COUNT(x) > n` | `COUNT(x > n)` |
  |---|---|---|---|
  | AGOL | **silently ignored** (all 24 groups) | filters (14788, 92741) | 400 with `having`, ignored with `havingClause` |
  | Enterprise 11.5 FS/MS | filters (2587) | filters (2587) | 400 |

  - The Enterprise docs document only `havingClause`. Their note "must be set as
    `AVG(housing_price > 1000)`" contradicts their own example (`COUNT(houses) > 1000`), and every
    server rejects that form. `AGG(field) > n` is the correct syntax.
  - The docs say HAVING doesn't support `outStatisticFieldName`. On AGOL, `having=n > 10000` was
    not tested; with `havingClause` it was just ignored like everything else.
- **More groups than `maxRecordCount`:**
  - All three servers return 2000 groups with `exceededTransferLimit: true`.
  - AGOL (`supportsPaginationOnAggregatedQueries: true`) pages correctly with
    `resultOffset`/`resultRecordCount`.
  - **Enterprise ignores `resultOffset` and `resultRecordCount`** on statistics and returns the
    same first 2000 groups every time (3 pages, 4000 duplicates). It doesn't advertise
    `supportsPaginationOnAggregatedQueries`.

### distinct (`returnDistinctValues`)
- **Shape:** a normal feature response with `fields` (the requested fields, types kept) and
  `features[].attributes`.
- **With geometry:**
  - Enterprise FS: 400 "Unable to complete operation".
  - Enterprise MS: 400 "Geometry is not supported with DISTINCT".
  - **AGOL returns non-distinct rows** (2000, `exceededTransferLimit`) with no error.
- **`orderByFields`:**
  - **`<OID> ASC` (what `query()` injects): 400 on all three.**
  - On the distinct field: works.
- **No match:** `features: []`. **`fields` is missing** on Enterprise FS and AGOL, and present on
  MS.
- **Domains:** none on the response field (CISAreaInfo `HANDSHAKE` has one in layer metadata).
- **More values than `maxRecordCount`:** `exceededTransferLimit: true`.
  - `resultOffset` pages correctly when `orderByFields` names the distinct fields.
  - Without `orderByFields`, Enterprise 400s on an offset page. AGOL works either way.
- **`returnDistinctValues` + `returnCountOnly` is inconsistent:**
  - Enterprise FS ignores the distinct (3797).
  - MS 400s.
  - AGOL returns the distinct count (24).

## 0.2 Pagination

- **Page lengths:** no short middle pages anywhere: hexagons (FS), address points (MS) and AGOL
  parcel polygons, in both `f=json` and `f=geojson`, at offsets 0, 2000, the middle and
  total−1000. Only the last page is short. Truncation from heavy polygons was **not reproduced**,
  but AGOL parcels are the heaviest geometry tested.
- **`exceededTransferLimit`:**
  - It's **absent** (not `false`) on the last page.
  - In geojson it's under `properties`.
  - `resultRecordCount` above `maxRecordCount` is capped at `maxRecordCount` with the flag set.
- **`maxRecordCount`:** the layer value equals the service value on all 173 City vector
  layers/tables and on AGOL. Values seen: 1000, 2000, 2001, 4000, 5000.
  `standardMaxRecordCount` exists on hosted-style layers (hexagons 4000, AGOL 2000) and isn't used.
- **`supportsPagination: false`:** occurs only on City raster/mosaic layers (55), which also have
  no OID field. Every vector layer supports pagination, so this isn't reachable here.

## 0.3 OID field

- **Enterprise 11.5 MapServer layers omit `objectIdField`** (all 154 City MS layers). FeatureServer
  layers include it. `BaseLayer.objectid_field()` then falls back to `"OBJECTID"`.
- 26 of 173 City vector layers have an OID field not named `OBJECTID` (`OID`, `OBJECTID_1`, and
  joined `UTIL.CISWater/StormArea.OBJECTID`). Raw probes and archibald's own `layer.query()`:

  | Layer (MS) | OID field | `orderByFields=OBJECTID` | `MapLayer.query()` today |
  |---|---|---|---|
  | `IT/SAMPSPublic/MapServer/0` | `OID` | 400 | **`ServiceError` 400** |
  | `util/CISAreaInfo/MapServer/0` (joined) | `UTIL.CISWaterArea.OBJECTID` | 400 | **`ServiceError` 400** |
  | `trans/CurbsideTypology/MapServer/0` | `OBJECTID_1` | ok, but orders by a different field | 3 rows, **paged by a non-OID key** |

  This is a **released bug** in `MapLayer.query()`, separate from #10. It affects every query on
  those layers, and the last row can page silently wrong.
- No reachable layer lacks an OID field entirely, apart from rasters.

## Implications for later phases

These are proposals. Decided Qs stay unchanged until confirmed.

1. **OID fallback (decided 2026-12-02):** a `fix/` patch on `main`, since released
   `MapLayer.query()` fails on real layers. `objectid_field()` uses the `objectIdField` key, then
   the `esriFieldTypeOID` field, and otherwise raises. There's no `"OBJECTID"` fallback.
2. **ids (Q10 holds):** map `null` → `[]` and always sort. No paging is needed.
3. **extent (Q10):** `ExtentResult.count` counts features with geometry. Document that it can be
   less than `count()`. Parse `NaN` strings and `null` as "no extent". With no match the FS omits
   `spatialReference`, so fall back to `outSR` or the layer SR. `convert_sr` already maps
   `{"wkid": 102100, "latestWkid": 3857}` → 3857.
4. **statistics (Q11/Q16):**
   - Require output names (Q11's dict already does).
   - Build from the response `fields` array. It's always present, so the synthesis fallback in
     Q16 is unneeded. Drop it, or keep it untested? Its "sum → double" rule is wrong for
     Enterprise integer sums anyway.
   - Look up columns by name, never by position.
   - Merge group-by domains from the layer by name. A joined-layer rename (`b_HANDSHAKE`) just
     won't match, so no domain is applied there.
   - Don't send `outFields` or `returnGeometry`.
   - **`having`:** send the HAVING clause as `having`, which works on AGOL and Enterprise 11.5.
     Older Enterprise versions may know only `havingClause`; sending both names is harmless on
     every server tested. **Decided 2026-12-02: send both** (Q11). Q6's key list now includes
     `having` too.
   - **Paging docs:** the Enterprise query page requires `supportsPaginationOnAggregatedQueries`
     for aggregated-query paging (`returnDistinctValues`, or `outStatistics` with
     `groupByFieldsForStatistics`), but scopes that rule to *hosted* Enterprise services. It says
     nothing about non-hosted layers, which don't advertise the flag. The feature-layer resource
     page doesn't document the flag at all. An Esri Community thread asks why it's missing on
     non-hosted services. Its accepted answer (relayed by the user 2026-12-02) quotes Esri support:
     "pagination is not supported with outStatistics or returnDistinctValues on feature layers".
     Those queries are meant for a handful of records, and Esri offers no workaround. So on
     non-hosted layers, aggregated paging is **unsupported by design**. In our captures,
     statistics ignore the offset. Distinct happened to page correctly once ordered by its fields,
     but that's unsupported behavior and we shouldn't rely on it.
   - **Consequence:** gate paging on `supportsPaginationOnAggregatedQueries` for **both**
     statistics and distinct. Without the flag, `exceededTransferLimit` means truncated results.
   - **Paging:** page with `resultOffset` only when `supportsPaginationOnAggregatedQueries` is
     true. Otherwise `exceededTransferLimit` means truncated results that can't be recovered, so
     raise `LayerCapabilityError` (decided 2026-12-02).
5. **distinct (Q10):**
   - Always send `returnGeometry=false`.
   - Never inject OID `orderByFields`. Default to ordering by the distinct fields, which paging
     needs on Enterprise.
   - Page on `exceededTransferLimit` only when `supportsPaginationOnAggregatedQueries` is true
     (Esri: unsupported otherwise). Without the flag, handle it like truncated statistics, with
     raising `LayerCapabilityError` (decided 2026-12-02).
   - Type the result from layer fields, since the response `fields` can be missing.
   - Don't combine with `returnCountOnly`.
6. **Pagination (Phase 7):**
   - `supportsPagination` handling and per-page truncation detection weren't reproduced. Keep
     them as candidates only if another environment shows them.
   - The `maxRecordCount` source (service vs layer) doesn't matter here.
