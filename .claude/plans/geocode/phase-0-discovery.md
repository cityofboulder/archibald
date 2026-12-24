# Geocode Phase 0 (discovery): how the locators behave

> **For future chats:** API facts behind `.claude/plans/geocode-plan.md`, moved here from its § 3 and § 11 on
> 2026-12-23. Decisions (D-numbers) live in the overview. Raw captures are in the gitignored `discovery/geocode/`.

## Re-check, 2026-12-23

Read-only requests to the same public servers.

- **City and County locators are unchanged.** Their service metadata is identical to the November captures.
- **The four classic locators are gone.** Boulder County's server moved from 10.91 to 11.5, and they now answer
  404 "Service not found". No other folder on that server lists a locator besides BRETSA. Classic behavior can
  only be tested against the captures now (D29).
- **BRETSA (modern) is still up**, on 11.5.

## World geocoder (2026-12-23)

`https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer`, version 12.1. Metadata, plus one anonymous
request per case. Sources marked (docs) are Esri's REST reference, not tested here.

- **It is a modern locator:** `LocatorVersion` `"11.0"`, field `SingleLine`, the same 10 `addressFields`, WGS84
  (4326). `locatorProperties.isAGOWorldLocator` is true; the key also exists on City, County and BRETSA.
- Responses to `suggest`, `findAddressCandidates` and `reverseGeocode` have the shapes described below.
- Some `locatorProperties` numbers are strings (`MinimumMatchScore: "75"`), as on classic locators. `MaxBatchSize`
  (1000) and `SuggestedBatchSize` (150) are ints. `IntersectionConnectors` is `"& @ | and"`.
- **Anonymous requests:** `suggest`, `findAddressCandidates` and `reverseGeocode` work. `geocodeAddresses`, and
  `findAddressCandidates` with `forStorage=true`, answer 499 "Token required".
- **Cost (docs):** geocoding addresses costs 40 ArcGIS Online credits per 1,000; single-address and place searches
  cost none. Results may not be stored unless the request had `forStorage=true` and a token.
- **`forStorage`** is listed for `findAddressCandidates` and `reverseGeocode` only, not `geocodeAddresses`.
- **Metadata has a `parameters` list** naming each option and the operations that take it. City, County and BRETSA
  have no such list, so it can't drive validation in general.
- **Limits (docs):** 50 candidates and 15 suggestions. `suggest` takes only `postalCity` or `localCity` in
  `preferredLabelValues`, one per request.
- A reverse geocode in open ocean returns "Pacific Ocean", not a miss.
- World-only options include `searchWithin`, `matchID`, `returnMatchNarrative`, `comprehensiveZoneMatch`,
  `interpolatePointAddress`, `excludeIntersectionType` and `partialHouseNumber`.

## Local locators

Verified 2026-11-24 against the two reference locators (both public, ArcGIS Server 11.5, no auth):
- **City:** `locators/City_Of_Boulder_Address_Locator/GeocodeServer`
- **County:** `locators/Boulder_County_Address_Locator/GeocodeServer`

Both are under `https://gis.bouldercolorado.gov/ags_svr1/rest/services`. Raw captures are at
`discovery\geocode\{city,county}`, made by the Phase 0 script (§ Tooling). Anything still
unverified is marked ⚠.

Also verified against five Boulder County locators. These are public, run on ArcGIS Server 10.91,
and live under `https://maps.bouldercounty.org/arcgis/rest/services/GeocodingServices`; captures
are in `discovery\geocode\bocounty\<name>`. Four are **classic** (built with the legacy Create Address Locator tool: `AddrParcels_…`,
`ParcelLocator_with_SitusAddress_ArcMap`, `…_ArcMap2`, `TRANSPORTATION_Loc_Centerlines_AliasSt_wCity`),
and one is **modern** (built with Create Locator: `BRETSA_StreetCenterline_…`). How far to support classic locators is D29.

**Family = locator format, not authoring app.** ESRI calls Create Address Locator output *classic locators*. That tool existed in ArcMap and in Pro up to 2.6–2.9, was deprecated in favor of Create Locator (Pro 2.2+, Enterprise 10.6.1+), and Pro 3.0 removed classic support. `AddrParcels_20220907_created_w_pro_2_6_3` was apparently built in Pro 2.6.3, yet it is classic and behaves exactly like the ArcMap-built ones. Modern locators carry `locatorProperties.LocatorVersion`; BRETSA reports `"11.0"` on a 10.91 server, so the key describes the locator format, not the server.

| Behavior | Modern (City, County, BRETSA) | Classic (4 County locators) |
|---|---|---|
| Single-line field | `SingleLine` | `Single Line Input` |
| `addressFields` | World-style | `Street, City[, ZIP]` |
| Unmatched `location` | key absent | `{"x": "NaN", "y": "NaN"}` (strings) |
| `attributes.X/Y` when U | `0` | `0` |
| `locatorProperties` scalars | ints / bools | **strings** (`"93"`, `"true"`), except `MaxBatchSize`/`SuggestedBatchSize`, which are ints |
| `IntersectionConnectors` | absent | TRANSPORTATION: `"& @ \| and at"` (space-separated) |
| Intersection input | U | TRANSPORTATION: T, `StreetInt`, score 95.76 |
| Bad `locationType` / `preferredLabelValues` / `featureTypes` | 400 / 400 / ignored | all silently ignored |
| Reverse `address` keys | rich (`Match_addr`, `Addr_type`, `LongLabel`, …) | `Street, City[, ZIP], Match_addr`, **no `Addr_type`** |
| Scores | ints in practice | floats (93.13, 94.95) |
| `MinimumMatchScore` | 75 | 85–93 |
| Response SR | `{wkid, latestWkid}`; BRETSA `wkid 102653`, `latestWkid 2231` | TRANSPORTATION: **`{"wkt": …}` only, no wkid** |
| Response order | shuffled | sometimes in input order, sometimes shuffled |

**Suggest support is unreliable:**
- `AddrParcels` advertises `Suggest` but `/suggest` returns 400 `"Invalid URL."` (details
  `"Server environment property not found: requestProperties"`).
- `ParcelLocator_…_ArcMap` and `TRANSPORTATION` don't advertise it and fail the same way.
- `…_ArcMap2` advertises it and it works, including the magicKey round-trip.
- So a capability check can't promise a working endpoint; the server's 400 propagates as
  `ServiceError`.

**Service resource `GeocodeServer`:**
- `capabilities`: `"Geocode,ReverseGeocode,Suggest"`, or `"Geocode,ReverseGeocode"` on two classic
  locators. Split on commas, because `"geocode" in "reversegeocode"` is true.
- `singleLineAddressField.name`: `SingleLine` (modern) or `Single Line Input` (classic). Always read
  the name from metadata.
- `addressFields`: World-style on both (`Address, Address2, Address3, Neighborhood, City,
  Subregion, Region, Postal, PostalExt, CountryCode`), all `required: false`. These fit
  `FieldsResult` as-is.
- `candidateFields`: 58 on both; these are the valid `outFields`. County also lists
  `locatorProperties.enabledOutputFields`.
- `spatialReference`: City is `2876` (State Plane CO North, ftUS); County is `4326`.
- `locatorProperties`:

  | Locator | MaxBatchSize | SuggestedBatchSize | MinimumMatchScore | MinimumCandidateScore |
  |---|---|---|---|---|
  | City | 500 | 150 | 75 | 70 |
  | County | 1000 | 1000 | 75 | 70 |

  Both also have `supportsBatchOutFields: "True"` (a string). **Neither has
  `IntersectionConnectors`**, so the fallback connector list is what gets used. `MaxBatchSize` is
  treated as the batch-support signal; there is no no-batch locator to compare against ⚠.

**findAddressCandidates:** `SingleLine` | multiline fields | `SingleLine`+`magicKey`; all three
verified.
- Returns `{spatialReference, candidates:[{address, location, score, attributes, extent}]}`, and a
  miss returns empty `candidates`.
- Ambiguous input ("Broadway, Boulder, CO") returns 5 candidates, all scoring 100 with
  `Addr_type` StreetName.
- `Addr_type` and the other attributes are absent unless `outFields` asks for them.

**geocodeAddresses:** `addresses={"records":[{"attributes":{"OBJECTID":n, ...}}]}`.
- Each record's `OBJECTID` is echoed as `attributes.ResultID`; non-sequential IDs were verified.
- **Response order is shuffled on both locators**, so map by `ResultID` only.
- `Status` is M/T/U.
- **An unmatched (`U`) location has no `location` key at all, and `attributes.X`/`Y` are `0.0`.**
  Use `Status`; never read coordinates from `X`/`Y`.
- Response keys are `{locations, spatialReference}`, and each location has
  `{address, score, attributes[, location]}`.
- An oversize batch was not captured; a hand-built fixture is used instead (batch_size is
  validated before sending).
- There is no async/statusUrl mode.

**reverseGeocode:**
- A hit returns `{address: {...Match_addr, Addr_type...}, location: {x, y, spatialReference}}`.
- A miss is verified as `{"error": {"code": 400, "message": "Cannot perform query. Invalid query
  parameters.", "details": ["Unable to find address for the specified location."]}}`. Other 400s
  read "Unable to complete operation." with their own details, so the D8 regex does not catch them.
- **A plain `"x,y"` location without a spatialReference is read in the locator's SR, not WGS84.** A
  lon/lat pair missed on City (2876) and hit on County (4326). This confirms the SR rule; always
  send `spatialReference`.
- **The search radius works differently by locator family** (verified 2026-11-24 with sweeps and
  a 16-point walk into open space; the Enterprise reverseGeocode reference documents the modern
  rules):
  - **Modern locators: `featureTypes` controls the radius, and `distance` does not exist.**
    The server's own reverseGeocode form lists `location, featureTypes, langCode,
    locationType, outFields, outSR, preferredLabelValues, returnInputLocation`, with no
    `distance` and no unit parameter. Rules:
    - With no `featureTypes`, the default hierarchy applies, each type with its own tolerance:
      StreetInt 10 m (returned only if requested), near StreetAddress/StreetName 3 m, POI/Parcel
      centroid 25 m, Subaddress 10 m, PointAddress 50 m, distant StreetAddress/StreetName 100 m,
      then area features "within boundary".
    - **A single `featureTypes` value searches only that type, out to 500 m.**
    - Multiple values use the per-type defaults again.
    - Measured: the default and multi-value runs hit at 86–87 m and missed beyond. Single
      `PointAddress`, `StreetAddress` or `StreetName` hit up to 482 m and missed past ~500 m.
      `distance=500`, alone or with `distanceUnit=meters` or `units=esriSRUnit_Meter`, changed
      nothing.
  - **Classic locators honor `distance`, in meters, defaulting to ~100 m, and ignore `featureTypes` entirely, both as a radius and as a filter.** On `AddrParcels`, `parcel2` and `transp`, a single `featureTypes` value returned the same result as the default, including the same `Addr_type`. Hits flip exactly where
    the radius crosses the true distance (68 m: miss at 25, hit at 100; 411 m: miss at 250, hit
    at 1000; 3 m: miss at 0.01, hit at 5). World's reference calls `distance`
    "deprecated and no longer recognized".
  - **Family detection:** modern locators carry `locatorProperties.LocatorVersion` (`"11.0"`
    on City, County, BRETSA). The four classic locators lack it and instead carry
    `SpellingSensitivity`/`MatchIfScoresTie` with string-typed scalars. Exposed as
    `GeocodeService.is_classic_locator()` (D15).
- `outFields` (address object only) and `returnInputLocation` (bool; when true, the location
  object holds the input x/y) exist on modern-locator reverseGeocode. `returnIntersection` is undocumented
  in the Enterprise reference; `featureTypes=StreetInt` is the documented route. Both returned
  the same intersection on the modern City locator.
- `featureTypes=StreetInt` and `returnIntersection=true` both return an intersection
  (`Addr_type` StreetInt).

**suggest:**
- Returns `{suggestions:[{text, magicKey, isCollection}]}`, and gibberish returns `[]`.
- `maxSuggestions=1000` is accepted silently (2 results).
- The `magicKey` round-trip through findAddressCandidates was verified.

**All four endpoints, and the service resource itself, accept POST** on both locators.

**Validation of tuning values on the server is inconsistent.** An invalid `locationType` returns
400 "The locationType value entered is not supported." An invalid `preferredLabelValues` returns
400 `Invalid values for "preferredValueNames"`. An invalid `featureTypes` is **silently ignored**.
Client-side `Literal` validation is therefore the only guard for some options.

## Query geometry (2.0 captures, 2026-11-30)
Captured with `capture_query.py` (§ Tooling) against City Enterprise 11.5 FeatureServer and MapServer
point/line/polygon layers plus a table, and a hosted AGOL (v12) polygon layer. The raw output is in
`discovery\geocode\query\` (`summary.txt`, `summary_followups.txt`,
`<server>/matrix.json`).

**spatialRel**
- Direction is **query geometry REL layer feature** on all three servers: a point query is
  `within` its polygon, and a polygon query `contains` its point.
- Inapplicable combinations **return empty, never an error**.
- Envelope queries behave exactly like polygon queries. Envelope and index intersects use the
  query's bounding box.
- `touches`, `overlaps` (line/line, polygon/polygon) and `crosses` (line/line, line/polygon both
  ways) match as documented.
- **Multipoint `crosses`** (multipoint/line, multipoint/polygon): empty on Enterprise even when the
  geometry crosses; AGOL matches multipoint/polygon.
- `esriSpatialRelDisjoint` is advertised on AGOL but honored **only with `returnCountOnly`**
  (feature queries 400; found by the Phase 2 smoke test), and not advertised and a 400 on
  Enterprise 11.5. Simple names (`spatialRel=intersects`) are rejected everywhere.
- `supportedSpatialRelationships` is a **top-level** layer key, on every layer and absent on the
  table. Enterprise lists 9 rels (no Disjoint); AGOL lists 10.

**relationParam** (`esriSpatialRelRelation`; `T********` vs `FF*FF****` give different counts on
every server, so the param is really applied):

| Server | Valid param | Missing / bogus param |
|---|---|---|
| City FS | honored in every mode | silently treated as intersects |
| City MS | honored in every mode | DBMS error with `returnCountOnly`; `returnIdsOnly` returns as if intersects |
| AGOL hosted | honored **only with `returnCountOnly`**; `returnIdsOnly` and feature queries 400 | 400 |

`Layer.count()` (1.4.0) returns the count.

**distance / units** (address-point anchor; counts at 30 / 300, in meters and feet):
- `advancedQueryCapabilities.supportsQueryWithDistance` is true on every layer and the table.
- **Omitted units:** Enterprise (FS and MS) **silently ignores the distance**, contrary to the
  documented Foot default. AGOL defaults to meters, as documented.
- Units don't depend on `inSR`. Kilometer and StatuteMile work. `units` without `distance` is
  ignored.
- `distance < 0` errors everywhere. `distance=0` with units is a DBMS error on City MS. Bogus units
  error.

**SR encoding**
- `inSR` as `"2876"`, `{"wkid"}` or `{"wkt"}` works everywhere. A **bare WKT string** is silently
  wrong on City FS (0 hits), a 400 on AGOL, and works on City MS: always wrap it.
- An embedded geometry `spatialReference` works alone, and **wins over a conflicting `inSR`** on all
  three. With no SR at all, the layer SR is assumed.
- `outSR={"wkt"}` works with `f=json` (City MS echoes it as `wkt2`). With `f=geojson` it is a 400
  on Enterprise, and on AGOL it returns correct coordinates mislabeled `EPSG:4152`. With `outSR`
  omitted, `f=geojson` returns WGS84 lon/lat.

**Tables:** a geometry filter on a table is **silently ignored** (City FS returns every row).

## Tooling

The `discovery\geocode\capture_geocode.py` script is read-only and gitignored (not
committed).
- It POSTs to every endpoint with a bare `httpx.AsyncClient` plus archibald's auth, so error
  envelopes are saved verbatim. A GET is sent only when a POST fails.
- It writes one JSON file per call and prints a summary.
- Re-run it against any new locator before relying on this file for it:
  `uv run python discovery/geocode/capture_geocode.py --base-url <.../rest/services>
  --service-path <.../GeocodeServer> --out-dir <dir> [--username/--password/--portal-url]
  [--address ...] [--point x,y --point-wkid N] [--oversize]`.
- The shipped `scripts/smoke_test_geocode.py` (7.5) is separate. It exercises archibald itself.

`discovery\geocode\capture_query.py` (Phase 2.0) is also read-only and gitignored.
Its layers are hard-coded (City FS/MS and the AGOL parcels layer).
- It runs the spatialRel matrix plus the distance, SR, table and `relationParam` captures, then the
  targeted follow-ups.
- Run it with `uv run python discovery/geocode/capture_query.py [--out-dir DIR]
  [--followups-only]`.
