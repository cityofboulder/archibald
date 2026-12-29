# Geocode Phase 6 (reverse geocode): detailed plan

> **For future chats:** this is the detail for Phase 6 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-reverse`, off `feat/1.7`. This phase adds `GeocodeService.reverse_geocode()`: points in, the address at
or near each one out, one item per input row.

Each bullet goes code → review → tests → review → commit when told.

```python
result = await locator.reverse_geocode(Point(-105.2797, 40.015), in_sr=4326)
result.items[0].address                                               # "900-1198 BOULDER CREEK PATH, BOULDER, CO, 80302"

result = await locator.reverse_geocode(gdf, feature_types="point_address")
result.to_frame()                                                     # the input rows plus the addresses
```

## Findings (2026-12-29)

From `discovery/geocode/capture_reverse_options.py` and `capture_reverse_followups.py`, on City, County and BRETSA.
Captures are in `discovery/geocode/reverse_options/`. "Docs" is Esri's Enterprise REST reference.

**Input**

| Sent | What the server does |
|---|---|
| Several points, or a polygon | 400. One point per request. |
| A point with z | Works; z is ignored |
| Nothing near the point | 400, "Unable to find address for the specified location." |
| `"NaN"` coordinates | A different 400, "attempted on an empty geometry" |
| Latitude and longitude swapped | That same 400 on City and BRETSA; an ordinary miss on County |
| An unknown WKID | A miss on City and BRETSA. **County ignores it** and reads the point in its own system. |

**Options**

| Option | What the server does |
|---|---|
| `featureTypes`, one | Searches only that type, out to 500 m (docs) |
| `featureTypes`, several | Each type's own, shorter distance: 50 m for `PointAddress`, 10 m for `StreetInt` (docs). **So asking for more can find less:** on City and County, each of those two found an address alone, and both together found nothing. |
| `featureTypes` left out | Every type but `StreetInt`, at those shorter distances (docs) |
| `featureTypes` unknown | Ignored, no error |
| `outFields` left out or `*` | 22 to 26 attributes, not every field. `Distance`, `Score` and `StName` come back only when named. |
| `outFields` without `Match_addr` or `Addr_type` | Each is missing from the response |
| `outFields` unknown | Ignored, no error |
| `outFields` valid but not in `candidateFields` | `Address`, `Neighborhood` and `CountryCode`, which are in `addressFields`; `InputX` and `InputY`, in no list and absent on BRETSA |
| `outSR` | Works. An unknown WKID is ignored, and the response says so. The `X` and `Y` attributes stay in the locator's system. |
| `returnInputLocation` | `location` becomes the input point. Docs: needs a locator made in Pro 3.3 or later. |
| `distance` | Ignored. Not in the docs. |
| Bad `locationType` or `preferredLabelValues` | 400 |
| Good `locationType` or `preferredLabelValues`; unknown `langCode` | No visible effect here |

**Speed:** 100 points take about 2 s with the client's default of 20 requests at once, so 10,000 take 3 to 4 minutes.

**Nearby points** (`capture_reverse_radius.py`; 150 random points in Boulder per locator, each compared with another point
this far away in a random direction). How often the answer differs:

| Locator | 0.5 m | 1 m | 2 m | 5 m | 10 m | 25 m |
|---|---|---|---|---|---|---|
| City | 2% | 3% | 7% | 16% | 32% | 68% |
| County | 1% | 5% | 10% | 17% | 32% | 67% |

**Classic locators (D29):** Enterprise 10.9.1 was the last release that could publish them, and 11 doesn't allow it.
Ones already published to a release that supports them keep working. This comes from search excerpts of Esri's support
articles ([000026893](https://support.esri.com/en-us/knowledge-base/create-address-locator-tool-in-enterprise-deprecation-000026893),
[000027452](https://support.esri.com/en-us/knowledge-base/geocoding-deprecation-000027452)); the pages themselves
refused to load. It fits what we saw: Boulder County's classic locators vanished when its server moved to 11.5.

## Decisions

Accepted by the user 2026-12-29, who changed R4. **Bold** IDs changed something in the overview.

| ID | Decision | Alternative |
|---|---|---|
| **R1** | Apply D29: drop `distance`, `is_classic_locator()` and the D15 warnings. None of them is written yet. A classic locator still works, searching its default 100 m. | Keep `distance` for servers on 10.9.1 or older. We have nothing live to test it on. |
| **R2** | Drop `return_input_location`. With it on, `x` and `y` are the point the caller sent instead of the location of the address found. The caller already has the point they sent, and `to_frame()` shows it in the same row. | Keep it, and document that `x` and `y` then mean something else |
| R3 | Signature: `reverse_geocode(points, *, in_sr=None, dedupe=True, feature_types=None, out_fields=None, out_sr=None, location_type=None, preferred_label_values=None, lang_code=None)` | |
| **R4** | `points` is one point, or a list, Series, GeoSeries or GeoDataFrame of them (its active geometry). A point is shapely, ESRI JSON as a dict or str, or `"x,y"` (user), as `location` takes, and one list can mix them. One point gives a result with one item. A plain DataFrame raises: pass one of its columns, or make a GeoDataFrame. | Shapely only |
| **R5** | `in_sr` is for points without a spatial reference of their own. A GeoSeries or GeoDataFrame with a CRS has one, and so does ESRI JSON with a `spatialReference`; shapely points and `"x,y"` never do. It raises when any point needs it and it is missing, or when none does and it is given, as in the other methods. The overview let an `in_sr` through when it agreed with the frame. | Compare the two, and raise only when they differ |
| **R6** | A missing point (None, NaN, a blank str, empty, or NaN coordinates) isn't sent and becomes `screened`, a fourth `ReverseGeocodeStatus`. `geocode().to_geodataframe()` has such rows for every miss, so raising would be a nuisance. | Call it `unmatched`, which would claim the locator had looked |
| R7 | Any other geometry raises before anything is sent, naming the row's position. The caller picks the point, such as `gdf.representative_point()`. | Use the centroid |
| **R8** | `dedupe=True`, as in `geocode()`: identical points are sent once and the result is copied to each row. Units in one building often share a point, and each repeat costs a whole request. Only points with the same coordinates and spatial reference count as identical. | A radius in meters. Even 1 m gives a different address for 3 to 5% of points, and 5 m for 16% (§ Findings), with nothing in the result to show it. |
| R9 | `feature_types` uses the overview's simple names, and an Esri name raises with a pointer to the simple one, as labels do. The docstring says that several types search less far than one. | |
| R10 | `out_fields` is checked against `candidate_fields()`, `address_fields()`, `InputX` and `InputY`. The docstring says that None isn't every field here, and names `Distance` as one to ask for. | Check `candidate_fields()` only, which rejects five fields that City returns by default |
| R11 | `Match_addr` is always requested, since `address` comes from it, and is dropped from the attributes when the caller's `out_fields` left it out. As `Status` is in `geocode()` (B9). | |
| R12 | A miss is `unmatched`; any other error is `failed`. If every request fails, nothing raises (B13). Swapped coordinates are therefore `failed` on some locators and `unmatched` on others. | |
| R13 | `GeocodeResult` and `ReverseGeocodeResult` share functions in `serializers/_frames.py`, as result models already do, and no base class (user, 2026-12-29). Each keeps its own fields and methods, so each `to_frame()` can document its own columns. Both use the `_geocode_` prefix. | An unexported base class, `LocatedResult` |

## 6.1 `AddressNotFoundError`

**Code** (`errors.py`): `parse_esri_error` returns `AddressNotFoundError` for a 400 whose details contain "Unable to find
address", ignoring case (D8). The pattern stays inside the function.

`reverse_geocode()` catches this error, so callers meet it only if they call `client.post()` themselves. Decide in 7.1
whether it still needs exporting.

**Tests** (`tests/test_errors.py`): the captured miss; a 400 with other details, or none; the same words under another code.

## 6.2 Params

Reading the input belongs to the params classes, as private methods, since nothing else uses it (user, 2026-12-29). That
goes for `geocode()` too, which had the same code in `serializers/_addresses.py`.

**Code**
- Two `refactor` commits, first:
  - `_read_geometry` moves from `operations/geocode/_params.py` to `serializers/_geometry.py` as `read_geometry()`. It
    returns None for an empty geometry, and its callers raise.
  - `normalize_addresses()` and `addresses_to_frame()` become private methods of `GeocodeParams`, with their tests. The input
    rows are its `frame`, which the operation passes to the result.
- `serializers/_geometry.py`: `crs_to_sr(crs) -> int | str`: `crs.to_epsg()`, or else `crs.to_wkt("WKT1_ESRI")`.
- `models/_literals.py`: `LocatorFeatureType`. `serializers/_geocode.py`: `ESRI_FEATURE_TYPES`, simple name to Esri's.
- `operations/geocode/_params.py`: `ReverseGeocodeParams`, frozen: `points` and the options in R3. `_validate_labels` becomes
  `_validate_simple_names`, since it checks feature types too. Construction also sets:
  - `frame`: the input rows, unchanged, for `to_frame()`. One point or a list becomes a `point` column holding the values as
    given, since they can differ in form and spatial reference. A Series or GeoSeries keeps its index and name.
  - `normalized`: one ESRI JSON point per row with its spatial reference, or None for a missing one.

| Raises `InvalidParameterError` when | |
|---|---|
| `points` | is anything not in R4, holds a value that can't be read as a point, or is a GeoDataFrame with no active geometry |
| `in_sr` | is missing when needed, given when not (R5), or isn't a WKID or WKT. It is allowed when every point is missing. |
| `feature_types`, `location_type`, `preferred_label_values` | has an unknown value or an Esri name; two labels from one group |
| `out_sr` | isn't a WKID or WKT |

**Tests**: `test_params.py` for each input type, each form of point and a mixed list, index kept, each kind of missing point,
z, empty input, the options and the table; `test_geometry.py` for `read_geometry()`, and for `crs_to_sr()` with an EPSG code,
an Esri-only code and a custom CRS.

## 6.3 Models

**Code**
- Its own `refactor` commit, first (R13): `serializers/_frames.py` gains the code that `GeocodeResult` holds now. What
  `GeocodeResult` and `CandidatesResult` return doesn't change.
  - `item_frame(items, dtypes)`: the metadata: the item fields a class names, its attributes, then the error columns.
  - `join_input(input_rows, metadata, ...)`: puts the metadata beside the input rows, by `position`.
  - `add_points(frame, items, name=, crs=)`: adds the locations as the geometry. `CandidatesResult` uses it too.
- `models/_literals.py`: `ReverseGeocodeStatus`.
- `models/reverse_geocode_item.py`: frozen `ReverseGeocodeItem(LocatedItem)`: `position`, `status`, `address`
  (`Match_addr`), `attributes` (the response's `address` dict, as it came) and `error`; `address_type`, None when
  `Addr_type` is missing or blank. `x` and `y` are the address's location, not the input point.
- `models/reverse_geocode_result.py`: frozen `ReverseGeocodeResult`: `items`, `crs` and `_input`, with
  `has_failures`, `to_frame()`, `to_geodataframe()` and `filter(*, statuses, address_type, **attributes)`, which work as in
  `GeocodeResult`.

To send failed rows again, take `rows = result.filter(statuses="failed").to_frame(include_metadata=False)`. From a list, pass
`rows["point"]`; from a GeoDataFrame, `gpd.GeoDataFrame(rows, geometry="geometry")`, which keeps its CRS.

**Tests**, one file per module: `test_frames.py` for the new functions; each status; an address without
`Addr_type`; a WKT-only `crs`; `filter()`; frames from each input type, and empty; rebuilding failed rows; JSON and schema.

## 6.4 The operation

**Code**
- `operations/geocode/reverse.py`: `ReverseGeocodeOperation.execute(params) -> ReverseGeocodeResult`:
  1. Check `out_fields` against the metadata (R10).
  2. Set missing points aside and group identical ones. With nothing to send, return without a request.
  3. Post one request per point in a task group. Each turns its own exception into an item: `AddressNotFoundError` into
     `unmatched`, any other into `failed` through `errors.failure_error`. The client limits how many run at once (D12).
  4. Copy each item to its repeats, in input order. The result's `crs` is the first one that a response gave.

**Tests**: `test_reverse.py` for the form data with every option, a miss, one failure
among several, every request failing, missing points, nothing to send, repeats with `dedupe` on and off, and `Match_addr`
requested but not returned.

## 6.5 `GeocodeService.reverse_geocode()`

**Code**: build the params, check that the locator advertises ReverseGeocode with `_check_reverse_geocode_capabilities()`, run
the operation.

**Tests**: arguments reach the operation; a locator without ReverseGeocode raises and posts nothing; bad input sends no
request.

**Done when** a read-only live check passes on City, County and BRETSA: one Point, a list, a GeoSeries, a GeoDataFrame in
another CRS, a miss, a missing point, repeats, one feature type and several, `out_sr`, and `geocode()` results sent back
through. Then W1, second half: reverse on World, which finishes W1.

## Risks

- **An unknown `in_sr` can give wrong addresses without an error**, as on County. The docstring says so.
- **The miss is recognized by its English text.** A server that answers in another language would give `failed` instead.
- **Large inputs are slow**, since each point is a request. The docstring gives the rough speed.

## Out of scope

- `distance` and `return_input_location` (R1, R2).
- Treating nearby points as duplicates (R8). It can be added later.
- World's own options, including `forStorage`.
- Retrying failed rows.
- Public exports, docs and the CHANGELOG: Phase 7.
