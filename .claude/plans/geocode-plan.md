# Plan: geocoding for archibald 1.7.0 (`GeocodeService`)

> **For future chats:** the source of truth for geocoding. Read § Workflow and § Decisions, then resume at the
> first unchecked bullet in § Phases. Each phase's detail is in `.claude/plans/geocode/phase-N-<slug>.md`, written
> and reviewed before that phase's code. How the locators behave is in `geocode/phase-0-discovery.md`.
>
> **Rewritten 2026-12-23** after 1.4.0–1.6.0. The earlier text is in git (`git show v1.6.0:.claude/plans/geocode-plan.md`).

## Where things stand

- **Phases 0–2 are done and shipped in 1.4.0.** That covers discovery, the exceptions, the shared helpers, and
  `query(geometry=...)`. `GeocodeService` exists with capability checks only.
- **`GeocodeService` and four exceptions aren't exported yet:** `CapabilityError`, `ServiceCapabilityError`,
  `RejectedAddressError` (to become `ScreenedAddressError`, D31) and `AddressNotFoundError`. Phase 8 exported the first.
- **`suggest()`, `find_candidates()`, `geocode()` and `reverse_geocode()` are written (Phases 3 to 6),
  and `Portal.geocoders()` finds locators (Phase 6b).** World is supported
  (Phase 7). Phase 8 released it all as 1.7.0 on 2026-12-29. The plan is done.
- **Still open:** whether Esri lets batch results from World be stored (O6 in `geocode/phase-7-world.md`).

## Goal

| Method | Endpoint | Shape | Result |
|---|---|---|---|
| `suggest(text, *, ...)` | `suggest` | 1 text → N suggestions | `SuggestResult` |
| `find_candidates(address, *, ...)` | `findAddressCandidates` | 1 address → N candidates | `CandidatesResult` |
| `geocode(addresses, *, ...)` | `geocodeAddresses` | N addresses → N best matches, batched | `GeocodeResult` |
| `reverse_geocode(points, *, ...)` | `reverseGeocode` | N points → N addresses, one request each | `ReverseGeocodeResult` |

A located result item feeds straight into a query, which works today:
`layer.query(geometry=item.to_shapely(), in_sr=item.crs)`.

## Workflow

- **Branches:** the trunk is `feat/1.7`, cut from `next-minor` on 2026-12-23. Each phase gets `feat/1.7-<slug>` off
  the trunk and merges back with `--no-ff`. The trunk merges into `next-minor` when the feature is done. The only
  PR is `next-minor` → `main`.
- **Old trunk:** `feat/1.7` replaces `feat/geocode`, which held no geocoding code of its own: only plan edits
  (folded in here) and a revert that restored the exports (redone in 8.1). Don't merge it; it conflicts.
- **Each phase:** write the phase file → user review → bullets.
- **Each bullet:** code → user review → tests → user review → commit when told. `feat`, `test` and `docs(changelog)`
  commits stay separate.
- **Checks:** `uv run pyright` on changed source files; `uv run pytest` on the mirrored test files during review;
  the full suite with `--trio` before committing.

## What changed since the plan was written

| Since | Change | Effect here |
|---|---|---|
| 1.4.0 | Each endpoint is an operation class plus a frozen dataclass that validates its inputs | The four operations follow it (D27) |
| 1.4.0 | `QueryCapabilities` and friends replaced the layer's `supports_*` methods | `GeocodeService` should match (D28) |
| 1.4.0 | `errors.fetch_all_or_raise` fans out reads, but the first failure cancels the rest | Not usable for `geocode` or `reverse_geocode`, which report failures per item |
| 1.5.0 | `Client` takes full URLs; `ArchieClient` is deprecated | Examples and scripts use `GeocodeService.from_url(client, url)` |
| 1.5.0 | `from_url()` and `from_item()` are on `BaseService` | `GeocodeService` has them already |
| 1.5.0 | `Service` and `Layer` replaced the four typed classes; `Layer` methods take no `**kwargs` | The geocoding methods take none either (D27) |
| 1.5.0 | The token goes only to trusted hosts | A client signed in to ArcGIS Online reaches the City locator anonymously, but sends its token to World |
| 1.5.0 | `Portal` and `Server` exist | Phase 6b is no longer blocked |
| Servers | The four classic locators were taken down | Classic behavior can't be tested live (D29) |

## Decisions

### Open

None. What is left to find out is in `geocode/phase-7-world.md`, § Test results and open questions.

### Settled, for the phases ahead

IDs are unchanged from the earlier plan, since other plans cite them.

| ID | Decision |
|---|---|
| D3 | `geocode()` calls `geocodeAddresses` (best match per address). `find_candidates()` calls `findAddressCandidates` (one address, or a suggestion's `magic_key`). |
| D4 | Screening stops bad addresses before sending them. Only `empty` is on by default; see § Screening. |
| D5 | A screened-out address raises `ScreenedAddressError` (with `.rule` and `.reason`) in `find_candidates()`, and becomes a `screened` item in `geocode()`. |
| D6 | A locator without batch support makes `geocode()` raise `ServiceCapabilityError`. No fallback to single requests. |
| D7 | `dedupe=True` by default: repeated addresses are sent once and the result is copied to each row. Addresses are compared after normalizing and ignoring case. |
| D8 | A reverse geocode miss arrives as a 400 with "Unable to find address" in its details. `errors.parse_esri_error` turns it into `AddressNotFoundError`, a `ServiceError` subclass. Other 400s stay `ServiceError`. The pattern lives inside the function that uses it. |
| D9 | `min_score` (0–100): `geocode()` marks lower matches `low_score` and keeps their data; `find_candidates()` drops them. |
| D10 | Reuse the shared helpers from Phase 1: `errors.failure_error`, `serializers/_frames.py`, `models/_literals.py`. |
| D11 | **2026-12-29 (user).** Support Esri's World geocoder: a `for_storage` option, a warning that a lookup may cost credits, and docs. No other World options, no API keys and no check of the caller's privileges. Phase 7. |
| D12 | The client's `max_concurrent_requests` is the only limit on parallel requests. |
| D14 | No async batch geocoding. `geocodeAddresses` has no such mode. |
| D15 | Dropped 2026-12-29 with `distance` (D29): `reverse_geocode` was to warn about options the locator ignores. |
| D20 | `geometry_from_esri` reads every ESRI shape (amended 2026-12-23, for ESRI JSON input; it read only points before). Result models trust that a location is a point (2026-12-24, user): every captured one is. |
| D26 | **2026-12-29 (user).** `Portal.geocoders()` returns a `LocatorsResult`: a `LocatorInfo` (name, URL, item id) for each locator the portal lists, and `to_frame()`. `GeocodeService.from_url()` opens one. No `Portal.geocoder()`, `Server.geocoder()` or `BaseService.name`. Replaces the direction set 2026-12-23, a pair like `service.layers()` and `service.layer(0)`. |
| D27 | **2026-12-23, from the conventions set in 1.4–1.6.** The main argument is positional and the rest keyword-only. No `**kwargs`: every option has a name, and an unlisted ESRI option can't be sent. Each operation takes a frozen dataclass that normalizes and validates in `__post_init__`; checks that need locator metadata stay in the operation. Replaces "anything else goes through `**kwargs`". |
| D28 | **2026-12-23 (user).** A `GeocodeCapabilities` dataclass replaces `GeocodeService`'s four `supports_*` methods: fields `geocode`, `batch_geocode`, `reverse_geocode`, `suggest`, read with `geocode_capabilities()`, matching `Layer`. The methods were never exported, so no deprecation. `max_batch_size()` stays. |
| D29 | **2026-12-23 (user).** For classic locators, keep what costs nothing: field names read from metadata, `"NaN"` locations, a missing `Addr_type`. Enterprise 11 no longer allows publishing them, so `distance`, `is_classic_locator()` and the D15 warnings, which were only for them, are dropped (2026-12-29). |
| D30 | **2026-12-23.** Every result model converts to JSON and gives an output schema through pydantic, so an MCP tool can return it as is. Output only: nothing reads a result back from JSON (user, 2026-12-28). Models stay dataclasses. Input rows are typed with `InstanceOf` and left out with `Field(exclude=True)`; coordinates are plain numbers, with `to_shapely()` building the `Point`; `status` is a real field, since properties are left out. |
| D31 | **2026-12-23 (user).** The status for an address archibald held back is `screened`, not `rejected`, and `RejectedAddressError` becomes `ScreenedAddressError`. Issue #4 uses `rejected` for "the server refused it". |
| D32 | **2026-12-24 (user).** No magic keys in batch geocoding: no `use_magic_keys` option and no `batch_suggest`. `geocodeAddresses` ignores keys, and taking suggest's first suggestion gave more wrong matches than a direct lookup on complete addresses, all scoring 100 on City. Numbers in `geocode/phase-5-batch.md`. |

Decided and shipped in 1.4.0: D2 (exception classes), D25 (docs for the query geometry params), and D13, D16–D19 and
D21–D24 (query geometry and spatial references; detail in `geocode/phase-2-query-geometry.md`). D1 is replaced by
§ Workflow.

### Screening (D4)

- `screen: Iterable[ScreenRule] | None = ("empty",)`. `None` or `()` turns screening off.
- A rule is on by default only if it can never change a result. Only `empty` passes that test.

| Rule | Screens out | Exempts |
|---|---|---|
| `empty` | All fields blank, None or NaN after normalizing | |
| `po_box` | PO Box, POB, "Box N", PMB, General Delivery, RR/HC boxes, even with a street | |
| `numeric_only` | Only digits | 5- and 9-digit ZIPs |
| `alpha_only` | No digits, including "Broadway, Boulder, CO", which modern locators do match | Intersections: text with one of the locator's `IntersectionConnectors` |

- When the locator lists no connectors, use `& @ | and at`. Symbols match anywhere; words match only as whole words.
- One-line input is screened as a whole. Multi-field input screens the street field (the locator's first
  `addressFields` entry); `empty` looks at every mapped field.

## Design

```
src/archibald/
  errors.py                        + AddressNotFoundError in parse_esri_error (D8)
  services/geocode_service.py      the four methods, capabilities, locator properties
  operations/geocode/              one operation and params class per endpoint; a shared base if Phase 4 needs it
  serializers/_addresses.py        normalizing and screening one address
  models/capabilities.py           + GeocodeCapabilities (D28)
  models/_literals.py              + the geocode Literals
  models/                          one class per file: each result, and its item (suggestion.py, suggest_result.py, ...)
```

- **Requests** are `client.post(endpoint=f"{service._service_path}/<endpoint>", data=...)`. POST avoids URL length limits.
- **Capability guards** run in the service method before any request, named `_check_<thing>_capabilities`, and raise
  `ServiceCapabilityError`. A locator can advertise Suggest and still fail it; that 400 surfaces as `ServiceError`.
- **Per-item failures are returned, not raised.** `geocode` and `reverse_geocode` follow `ApplyEditsOperation`: each
  request turns its own exception into `failed` items, so one failure never cancels the others.
- **Statuses:**
  - `GeocodeStatus`: `matched`, `tied`, `low_score`, `unmatched`, `screened`, `failed`
  - `ReverseGeocodeStatus`: `matched`, `unmatched`, `screened` (a missing point), `failed`
- **Located items** carry `crs` (a WKID, or WKT when that's all the response has) and `to_shapely()`, which raises
  `MissingGeometryError` when there's no location.
- **`GeocodeResult`** works like `ApplyEditsResult`: `has_failures`, `filter()`, and
  `to_frame(include_input=, include_metadata=, metadata_prefix="_geocode_")`, plus `to_geodataframe()`.

### Options

Bad values for some options are silently ignored by the server, so archibald validates them itself. Locators can also
ignore valid ones; docstrings say so.

| Option → ESRI | Type | Methods |
|---|---|---|
| `location_type` → `locationType` | `"rooftop"`, `"street"` | find, geocode, reverse |
| `preferred_label_values` → `preferredLabelValues` | `"postal_city"`, `"local_city"`, `"matched_city"`, `"primary_street"`, `"matched_street"` | find, geocode, reverse. Suggest takes one value, as `preferred_label_value` |
| `feature_types` → `featureTypes` | `"street_intersection"` (`StreetInt`), `"subaddress"`, `"point_address"`, `"parcel"`, `"street_address"`, `"street_name"`, `"poi"` (`POI`), `"distance_marker"`, `"locality"`, `"postal"`; mapped to Esri's names in `serializers/_geocode.py`. One value searches out to 500 m; several use each type's own radius | reverse |
| `category` | str or list, any value | suggest, find, geocode |
| `country_code` → `sourceCountry` (`countryCode` in suggest) | ISO code | suggest, find, geocode |
| `lang_code` → `langCode` | str | find, geocode, reverse |
| `match_out_of_range` | bool | find, geocode |
| `location`, `search_extent`, with `in_sr` | a point; a bounding box. Shapely or ESRI JSON | suggest, find (`search_extent` also geocode) |
| `max_suggestions` / `max_locations` | int > 0 | suggest / find |
| `out_fields` | checked against the locator's `candidateFields`; reverse also takes its `addressFields`, `InputX` and `InputY` | find, geocode, reverse |
| `out_sr` | WKID or WKT | find, geocode, reverse |

`for_storage` left this table: it only means something on World. So did `distance` (D29) and `return_input_location`, which
replaces the address's location with the point the caller sent.

### Spatial references

- Never assumed. A `GeoSeries` or `GeoDataFrame` supplies its own (`crs.to_epsg()`, else `to_wkt("WKT1_ESRI")`; no
  helper exists for this yet). A bare shapely geometry needs `in_sr`, as does ESRI JSON
  without a `spatialReference`. A missing one, or an `in_sr` that nothing
  needs, raises `InvalidParameterError`.
- Points are sent as `geometry_to_esri(geom, sr)`, with the spatial reference embedded. Without one, the locator
  reads coordinates in its own system.
- `inSR`/`outSR` values go through `sr_param()`.
- A result's `crs` comes from the response, through `convert_sr(..., direction="from_esri")`, never from `service.crs()`.

## Phases

- [x] **Phase 0: discovery.** `geocode/phase-0-discovery.md`
- [x] **Phase 1: foundations.** Exceptions, `failure_error`, `_literals.py`, `_frames.py`, `GeocodeService`
- [x] **Phase 2: query geometry.** `geocode/phase-2-query-geometry.md`

### Phase 3: suggest (`feat/1.7-suggest`)
Detail: `geocode/phase-3-suggest.md`.
- [x] 3.0 Phase file.
- [x] 3.1 `GeocodeCapabilities` and `geocode_capabilities()` replace the `supports_*` methods (D28).
- [x] 3.2 `Suggestion` and `SuggestResult`, with `to_frame()`.
- [x] 3.3 Geometry serializers: `geometry_from_esri` reads every shape; `envelope_to_esri`; `parse_geometry`.
- [x] 3.4 `SuggestParams` and `SuggestOperation`.
- [x] 3.5 `GeocodeService.suggest()`.

### Phase 4: find candidates (`feat/1.7-candidates`)
Detail: `geocode/phase-4-candidates.md`.
- [x] 4.0 Phase file.
- [x] 4.1 `serializers/_addresses.py`: normalize an address.
- [x] 4.2 Rename `RejectedAddressError` to `ScreenedAddressError` (D31). Screening rules and `ScreenRule` (D4).
- [x] 4.3 Locator properties from metadata: single-line field name, address fields, candidate fields, intersection
      connectors. Numbers can arrive as strings.
- [x] 4.4 `AddressCandidate` and `CandidatesResult`. Attributes vary by locator (26 to 69 fields), so keep the raw
      dict and flatten it in frames. `CandidatesResult.filter()` works on those attributes.
- [x] 4.5 The operation: one-line or multi-field input, `magic_key` sent with a one-line address, `out_fields`, `min_score`.
- [x] 4.6 `GeocodeService.find_candidates()`.

### Phase 5: batch geocode (`feat/1.7-batch`)
Detail: `geocode/phase-5-batch.md`.
- [x] 5.0 Phase file.
- [x] 5.1 Input: strings, dicts, a Series or a DataFrame, with `address_column` and `field_map`. Keep
      the input rows and index for `to_frame()`.
- [x] 5.2 Records: moved into 5.5, their only caller.
- [x] 5.3 `suggested_batch_size()`.
- [x] 5.4 `LocatedItem`, a base shared with `AddressCandidate`. `GeocodeResultItem`, `GeocodeResult`, `GeocodeStatus`.
- [x] 5.5 The operation. `OBJECTID` is the row position; set screened rows aside; dedupe (D7); check `batch_size`
      against `max_batch_size()`. Responses come back shuffled, so match on `ResultID`. Take the location from `Status`, never
      from `attributes.X`/`Y`, which are 0 for a miss. A failed batch becomes `failed` items.
- [x] 5.6 `GeocodeService.geocode()`, guarded by D6.

### Phase 6: reverse geocode (`feat/1.7-reverse`)
Detail: `geocode/phase-6-reverse.md`.
- [x] 6.0 Phase file. Check Esri's docs for classic locator support, and apply D29.
- [x] 6.1 `AddressNotFoundError` in `errors.parse_esri_error` (D8).
- [x] 6.2 `ReverseGeocodeParams`: the options, and the input: one point, or a list, Series, GeoSeries or GeoDataFrame of
      them, with the spatial reference rule. A point is shapely, ESRI JSON or `"x,y"`. `GeocodeParams` reads its input the
      same way.
- [x] 6.3 Move the frame code `GeocodeResult` can share into `serializers/_frames.py`. `ReverseGeocodeItem`, on `LocatedItem` (5.4), and
      `ReverseGeocodeResult`. Keep the raw `address` dict; `address_type` is optional.
- [x] 6.4 The operation: one request per point. A miss becomes `unmatched`, any other error `failed`, and a missing
      point `screened`. Dedupe identical points.
- [x] 6.5 `GeocodeService.reverse_geocode()`.

### Phase 6b: finding locators (`feat/1.7-portal`)
Detail: `geocode/phase-6b-portal.md`.
- [x] 6b.0 Settle the details of D26 and write the phase file.
- [x] 6b.1 `LocatorInfo` and `LocatorsResult`.
- [x] 6b.2 `Portal.geocoders()`: the portal's locators, from `helperServices.geocode` in the `portals/self` response that
      `Portal._get_self()` already caches.

### Phase 7: World geocoder (`feat/1.7-world`)
Detail: `geocode/phase-7-world.md`.
- [x] 7.0 Phase file, and the `storage` test.
- [x] 7.1 `for_storage` on `find_candidates()` and `reverse_geocode()`.
- [x] 7.2 `is_world_locator()`, and a warning that a lookup on World may cost credits.

### Phase 8: release 1.7.0 (`feat/1.7-docs`)
Detail: `geocode/phase-8-release.md`.
- [x] 8.0 Phase file.
- [x] 8.1 Exports from `archibald`, `services` and `models`.
- [x] 8.2 API pages: services, models and exceptions.
- [x] 8.3 Split the usage guide into pages.
- [x] 8.4 Usage guide: a Geocoding page, with World, and locators under Finding services.
- [x] 8.5 README and `docs/index.md`.
- [x] 8.6 CHANGELOG: one sentence per entry plus a guide link, all `Added`.
- [x] 8.7 `scripts/smoke_test_geocode.py` against the City locator, and `tests/integration/test_geocode_service.py`.
- [x] 8.8 Release pass: the full suite with `--trio`, the docs build, and every guide link.
- [x] 8.9 `chore(release)`: `[Unreleased]` → `[1.7.0]`.
- [x] 8.10 Merge `feat/1.7` into `next-minor`; PR `next-minor` → `main`.
- [x] 8.11 Tag `v1.7.0`, after explicit confirmation: pushing the tag publishes to PyPI.

## World geocoder

The plan is `geocode/phase-7-world.md`. This section is how it got there. Facts and sources are in `geocode/phase-0-discovery.md`, § World geocoder.

**What we'd get for free.** World is a modern locator with the same fields and response shapes as the City's, so
`GeocodeService` works on it with no World-specific code (W1).

**What makes it different.**
- **It can cost money.** Batch geocoding costs 40 ArcGIS Online credits per 1,000 addresses. The City locators are free.
- **Storing results is restricted** unless the request had `forStorage=true` and a token.
- **Batch needs a token.** Suggest, find and reverse work without one.
- It has about a dozen options of its own.

**To find out**, in `discovery/geocode/`, before deciding:
- [x] W1. Do the finished methods work on World as they are? Suggest and find do (2026-12-24, no token
      sent), and so does reverse (2026-12-29, no token). `geocode()` does too, signed in (2026-12-29).
- [x] W2. Couldn't be measured from the balance (O2 and O3 in the phase file), so the docs give Esri's prices. The
      question was: what gets billed? Esri's credits page says single-address searches are free. Confirm that holds for find and
      reverse when a token is sent, since a client signed in to ArcGIS Online always sends its token to World. Needs a
      signed-in test by the user.
- [x] W3. `PortalTokenAuth` works (2026-12-29). API keys are out of scope for 1.7.0. The question was: would users sign in with `PortalTokenAuth`, or does ArcGIS Location Platform need API-key auth, which
      archibald lacks?

**Then choose:**

| Option | Work | Trade-off |
|---|---|---|
| A. Say nothing | None | Works by accident; a user can spend credits without warning |
| B. Document it | A guide note on cost, storage and tokens | Small, but we'd be vouching for it |
| C. Support it | B, plus `for_storage`, World's useful options, tests, maybe API-key auth | Real scope; could be a later minor |

Decided 2026-12-29: C, with `for_storage` as the only new option, and a credits warning (D11).

**Keep the door open, at no extra cost:** read field names, batch sizes and connectors from metadata; accept numbers as
strings; never assume the locator's spatial reference; keep dedupe on, since every repeat sent to World costs credits.

## Testing

- Mirror the source: `tests/operations/geocode/`, `tests/serializers/test_addresses.py`, and so on. Each file tests only
  its own layer. Parametrized cases sit at the test, with `ids=`.
- **Metadata variants:** modern (City); classic, from the captures (`Single Line Input`, string numbers, connectors
  present); no Suggest; no batch support (hand-built); WKT-only spatial reference; `wkid` ≠ `latestWkid`.
- **Response shapes:** a miss with no `location`, and with `"NaN"` strings; a reverse address without `Addr_type`; float
  scores; an advertised Suggest that answers 400.
- **Batch geocode:** shuffled `ResultID`s; one failed batch among several; every row screened out (no request); empty input;
  duplicates, with `dedupe` on and off; `low_score`; `batch_size` over the limit.
- **Inputs:** missing or conflicting spatial reference; invalid option values; every screening rule and exemption.
- **JSON:** each result model converts, and `GeocodeResult` leaves its input rows out (D30).
- **Errors:** the reverse miss becomes `AddressNotFoundError`; other 400s don't.

## Out of scope

- Async batch geocoding (D14).
- API-key auth, unless W3 changes that.
- Parsing or standardizing addresses beyond normalizing.
- Falling back from batch to single requests (D6).
- Magic keys or suggestions in batch geocoding (D32).

## Progress log

Newest last. One line per landed bullet; detail goes in the phase file.

- 2026-11-24 Phase 0 done: City, County and five Boulder County locators captured.
- 2026-11-25 Phase 1 done.
- 2026-12-01 Phase 2 done.
- 2026-12-04 Geocode names left out of the exports so the query release could ship without them.
- 2026-12-07 1.4.0 released, with Phases 1–2 in it.
- 2026-12-13 Phase 6b moved here from the catalog plan.
- 2026-12-23 Plan rewritten for 1.7.0: trunk `feat/1.7` replaces `feat/geocode`; D27–D29 added; D11 reopened for World
  (user); API notes moved to `phase-0-discovery.md`; locators re-checked. D28 and D29 accepted, D26's direction set
  (user). Next: 3.0, on `feat/1.7-suggest`.
- 2026-12-23 3.0 done: Phase 3 planned and accepted (S1–S12). D20 amended: `geometry_from_esri` will read every shape.
  Next: 3.1.
- 2026-12-23 3.1 done (`4c45b02`, `3717079`). Next: 3.2.
- 2026-12-23 3.2 done (`6b85220`, `8d7f246`). D30 (models convert to JSON) and D31 (`screened`, not `rejected`) added. Next: 3.3.
- 2026-12-23 3.3 done (`48cfcd9`, `a1a021a`, `474c23f`, `02f50ee`). Rings use `make_valid`, not `build_area`. `convert_geometry(direction=)` considered again and dropped again. Next: 3.4.
- 2026-12-24 3.4 done (`a2391e5`, `377b345`). Labels take plain names. S6 changed: an unknown category raises, checked against `categories()`, instead of warning. Next: 3.5.
- 2026-12-24 3.5 done (`cd9f363`, `4327ee8`). Live check passed on City, County and BRETSA. Phase 3 done and merged into `feat/1.7`. Next: Phase 4, starting with its phase file.
- 2026-12-24 4.0 done: Phase 4 planned and accepted (F1–F14). `source_country` became `country_code`; `filter()` on
  `CandidatesResult` added (user). Next: 4.1.
- 2026-12-24 4.1 done (`e418cb1`, `cafa4a2`, `b07dfaa`). Invisible characters are removed from addresses and from `suggest()`
  text (user). Next: 4.2.
- 2026-12-24 4.2 done (`b3c2544`, `237823c`, `8b13db7`). `SCREEN_RULES` dropped (user). Next: 4.3.
- 2026-12-24 4.3 done (`2991ee5`, `ca757be`). Next: 4.4.
- 2026-12-24 4.4 done (`409a856`, `3ad63d8`). `AddressCandidate` does not check that its location is a point (user; D20). Next: 4.5.
- 2026-12-24 4.5 done (`50634b4`, `57fbf4f`, `60a0b1c`, `d489378`, `acaf3a4`, `ce8c48d`). Field names are checked in one place, `FieldsResult._resolve_names`, which queries and layers use too (user). Next: 4.6.
- 2026-12-24 4.6 done (`8e98d83`, `2cc4c95`). Live check passed on City, County and BRETSA, including a candidate used in
  `layer.query()`. W1, first half: suggest and find work on World. Phase 4 done. Next: merge into `feat/1.7`, then Phase 5,
  starting with its phase file.
- 2026-12-24 5.0 done: Phase 5 planned and accepted (B1–B14). D32 added (user). `field_map` goes column → locator field, and
  `GeocodeResultItem` shares a `LocatedItem` base with `AddressCandidate` (user). `street_field` dropped. Next: 5.1.
- 2026-12-28 5.1 done (`c964afe`, `746bb34`, `05484ef`). A list that mixes one-line addresses and mappings raises (user). Next: 5.2.
- 2026-12-28 5.2 folded into 5.5, since only the operation builds records (user). Next: 5.3.
- 2026-12-28 5.3 done (`bf53c7d`, `b32f125`, `a04347a`). `_locator_properties()` is the one place `locatorProperties` is read on the service. Next: 5.4.
- 2026-12-28 5.4 done (`fa044a9`, `c4f9ef3`, `ac09cfc`, `bfe90ac`, `ff1aa57`, `a240a68`, `716e315`, `fe5523f`). From the user: `filter()` also takes scores, screening rules
  and attributes, and None finds missing attribute values in both results (F14); JSON is output only (D30). Next: 5.5.
- 2026-12-29 5.5 done (`260201f`, `6653a47`, `9e74081`, `c57dc83`, `7e47943`, `2f1ebb7`, `8252af9`, `0f4c124`). Each params class lists its own options (user).
  `low_score` stays its own status (user). A response without `Status` fails its batch, since a tie would look like a
  match; the older County locators weren't available to check that they return it with `outFields`. Next: 5.6.
- 2026-12-29 5.6 done (`acce9bb`, `73bf4f0`). Live check passed on City, County and BRETSA. Phase 5 done. Next: merge into
  `feat/1.7`, then Phase 6, starting with its phase file.
- 2026-12-29 6.0 done: Phase 6 planned and accepted (R1–R13). D29 applied: no `distance`, no classic check, no D15 warnings.
  Points can also be ESRI JSON or `"x,y"` (user). `return_input_location` dropped; `dedupe` compares exact points only
  (user). Next: 6.1.
- 2026-12-29 6.1 done (`5f3c899`, `7ccda6a`). The error code map moved into `parse_esri_error` (user). Next: 6.2.
- 2026-12-29 6.2 done (`2f8bcf7`, `705572b`, `1d27d04`, `7732d35`). Each params class reads its own input in private methods,
  `GeocodeParams` included, and its tests are grouped by method (user). Next: 6.3.
- 2026-12-29 6.3 done (`00b2332`, `c77ccc2`, `9390769`, `bca6104`). The result classes share functions in `_frames.py`, not a base
  class (user). Next: 6.4.
- 2026-12-29 6.4 done (`d4a8d14`, `5c6f7c2`). The result's `crs` comes from the first match in input order. Next: 6.5.
- 2026-12-29 6.5 done (`b0bfd42`, `6882440`). Live check passed on City, County and BRETSA
  (`discovery/geocode/live_reverse.py`). W1 done: reverse works on World, where a point far out at sea matches
  "Pacific Ocean" rather than missing. Phase 6 done and merged into `feat/1.7`. Next: Phase 6b, starting with its phase file.
- 2026-12-29 6b.0 done: Phase 6b planned and accepted (P1–P7). D26 settled: `Portal.geocoders()` returns a `LocatorsResult`,
  with no lookup by name (user). `BaseService.name` and `Server.geocoder()` dropped. Next: 6b.1.
- 2026-12-29 6b.1 done (`a5377e3`, `bf854ca`). No `Server.geocoders()` (user). Next: 6b.2.
- 2026-12-29 6b.2 done (`c576576`, `21993eb`). Live check passed on both city portals and `www.arcgis.com`
  (`discovery/geocode/live_portal_geocoders.py`). Phase 6b done and merged into `feat/1.7`. Next: Phase 7, starting with its
  phase file.
- 2026-12-29 Phase 7 is now World, and the release is Phase 8 (user). D11 settled: `for_storage`, a credits warning and docs.
  `geocode()` works on World, signed in with `PortalTokenAuth` (`discovery/geocode/world_signed_in.py`). Next: the `storage`
  test, once the charge for the 18 batch addresses shows; then 7.1.
- 2026-12-29 7.0 done: `forStorage=true` works with a token on find and reverse, with identical answers. The credit balance
  can't show what we were charged, so the docs will give Esri's prices. Next: 7.1.
- 2026-12-29 7.1 done (`e4dc1c1`, `fcb857d`). Next: 7.2.
- 2026-12-29 7.2 done (`abd3417`, `135450f`). G4 changed: every lookup on World warns, with or without `for_storage` (user).
  7.3 moved into the Phase 8 guide (user). Live check passed on World, City and County
  (`discovery/geocode/world_signed_in.py`, `live_for_storage.py`). Phase 7 done and merged into `feat/1.7`. Next: Phase 8, starting with its
  phase file.
- 2026-12-29 8.0 done: Phase 8 planned and accepted (S1–S8). The usage guide is split into pages before Geocoding is written
  (user). Next: 8.1.
- 2026-12-29 8.1 done (`e191191`). Next: 8.2.
- 2026-12-29 8.2 done (`8c4034d`, `1e096c0`). `EditFieldsInfo`, missing since 1.6.0, got its API entry too. Next: 8.3.
- 2026-12-29 8.3 done (`8288dee`). All 16 published guide links open the right heading in a browser. Next: 8.4.
- 2026-12-29 8.4 done (`1e083d5`, `a9810d4`). Added a section on option values (user). Next: 8.5.
- 2026-12-29 8.5 done (`7a9ff50`). Next: 8.6.
- 2026-12-29 8.6 done (`f867c34`), with the release summary sentence. Next: 8.7.
- 2026-12-29 8.7 done (`32e990f`, `8c943ad`). Next: 8.8.
- 2026-12-29 8.8 done: every check passed. Exports trimmed first (`15a2442`, `f38fe54`; user): export what a user passes in, gets back or catches, and nothing else. Next: 8.9.
- 2026-12-29 8.9 done (`87f017c`). Next: 8.10, the merges and the PR.
- 2026-12-29 8.10 and 8.11 done: PR #16 merged, `v1.7.0` tagged on `324ace2`, PyPI and the GitHub release checked. 1.7.0 released.
