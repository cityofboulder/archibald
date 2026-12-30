# Geocode Phase 3 (suggest): detailed plan

> **For future chats:** this is the detail for Phase 3 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-suggest`, off `feat/1.7`. This phase adds `GeocodeService.suggest()`, the first of the four geocoding
methods, and replaces the service's `supports_*` methods with `GeocodeCapabilities` (D28). It also creates
`operations/geocode/`, which Phases 4–6 add to.

Each bullet goes code → review → tests → review → commit when told.

```python
result = await locator.suggest("1777 Broad", location=point, in_sr=4326)
result.suggestions[0].text       # "1777 BROADWAY, BOULDER, CO, 80302"
result.suggestions[0].magic_key  # goes to find_candidates() in Phase 4
result.to_frame()
```

## Findings (2026-12-23)

From `discovery/geocode/capture_suggest_options.py`, run on City, County, BRETSA and World with the text "Broadway",
plus a few follow-ups on City. Captures are in `discovery/geocode/suggest_options/`.

| Input | What the server does |
|---|---|
| Blank `text` | 400 "Invalid or missing input parameters." |
| `maxSuggestions` left out, or 0 | Returns up to 5 |
| `maxSuggestions` 100 | Local locators returned every match (9 to 12); World stops at 15 |
| `maxSuggestions` -1 | Accepted; returned 9 on City |
| `location` | Reorders, nearest first. Doesn't filter. |
| `searchExtent` | Filters. An extent far away, or with no area, gives an empty list. |
| Either one without a spatial reference | Read in the locator's own system: the City silently returned nothing for a lon/lat extent |
| Either one with a WKT spatial reference | Works on all four |
| Unknown `category` | No error: an empty list, or that category ignored, plus `responseInfo.message` "Invalid category value 'POI' in request" |
| `category` in another case | Same results as the listed spelling, on all four (`capture_category_case.py`, 2026-12-24). Valid names are in the metadata's `categories`: all 8 locators list them, and every unlisted name tried was refused (`capture_category_unlisted.py`). |
| `category="POI"` | Valid on World, unknown on the local locators |
| `countryCode` | Honored by World. Local locators ignore it, even `ZZZ`. `sourceCountry` behaves the same. |
| `preferredLabelValues` | One value only; two give a 400. Made no visible difference here. Esri documents `postalCity` and `localCity` for suggest. |

**When suggest is and isn't available** (Phase 0 captures, 7 locators, plus World):

| Locator advertises Suggest | `/suggest` | Seen on |
|---|---|---|
| Yes | Works | City, County, BRETSA, World, one classic |
| Yes | 400 "Invalid URL." | One classic (`AddrParcels`) |
| No | 400 "Invalid URL." | Two classics |

No locator worked without advertising it, so checking first never blocks one that works.

## Decisions

S1–S9 accepted by the user 2026-12-23, S3 with ESRI JSON added; S10–S12 settled the same day.

| ID | Decision | Alternative |
|---|---|---|
| S1 | Signature: `suggest(text, *, max_suggestions=None, location=None, search_extent=None, in_sr=None, category=None, country_code=None, preferred_label_value=None)`. | |
| S2 | One `in_sr` covers both geometries, and applies to those that don't carry a spatial reference (shapely never does; ESRI JSON may). Every geometry must end up with one. An `in_sr` that no geometry needs is an error. | Separate ones; rarely useful |
| S3 | Both take shapely, or ESRI JSON as a dict or str, including the simple syntax `query()` accepts (`x,y` and `xmin,ymin,xmax,ymax`). `location` must be a point. `search_extent` can be any shape whose bounding box has an area; the box is sent. | |
| S4 | `max_suggestions` must be 1 or more. No upper check, since the server's cap varies. `None` leaves it out. | |
| S5 | `preferred_label_value` is singular and takes `"postal_city"` or `"local_city"`, mapped to Esri's names by `ESRI_PREFERRED_LABELS` in `serializers/_geocode.py`. An Esri name raises and suggests the simple one, as `spatial_rel` does. An inline `Literal`, not shared: the other endpoints take more values. | Plural, matching Esri's name and the other methods |
| S6 | A category the locator's metadata doesn't list raises `InvalidParameterError` before the suggest request, ignoring case. `GeocodeService.categories()` returns the names. A locator that lists none accepts none. `responseInfo.message` isn't read: an unknown category is its only known cause. Changed 2026-12-24. | Warn with the server's message after the request |
| S7 | `country_code` stays, though local locators ignore it. The docstring says so. | Leave it until World is decided |
| S8 | A blank `text` raises `InvalidParameterError`, not a screening error: suggest has no screening. | |
| S9 | No shared operation base class yet. With one operation there's nothing to share; Phase 4 extracts it if the second one repeats code. | Write the base now, as the overview first said |
| S10 | Trust what the locator advertises. If it advertises Suggest and the server still fails, the `ServiceError` passes through unchanged. | Add a note explaining the error |
| S11 | `envelope_to_esri` is a function in `serializers/_geometry.py`, beside `geometry_to_esri`, not a method on `ExtentResult`. The input is any shapely geometry; an `ExtentResult` would need a made-up `count`, and serializers would depend on a model. | A method, usable only on results of `layer.extent()` |
| S12 | `geometry_from_esri` reads every ESRI shape, not just points (amends D20). Params turn ESRI JSON into shapely first, so there's one path after that. Rings are combined with `shapely.make_valid`, which doesn't depend on ring direction; `geometry_to_esri` doesn't guarantee one. | Sort rings by direction, as Esri specifies; breaks on our own output |

**Check behind S12** (`discovery/geocode/compare_ring_methods.py`, 3,247 City polygons, 247 with several rings, against
area by ring direction): `make_valid` got every one right. `shapely.build_area`, the first choice, got 14 wrong. It drops
a ring that touches itself, which ESRI allows; for City Limits that was the whole outer boundary.

## Current state (`feat/1.7-suggest` @ `2f6847c`)

- `services/geocode_service.py`: `max_batch_size()`, four `supports_*` methods, `_capabilities()`. No operations.
- `models/capabilities.py`: `_capability_set(metadata)` already splits `capabilities` on commas. It makes
  `_capabilities()` redundant.
- `serializers/_geometry.py`: `geometry_to_esri(geom, sr)` writes every shapely type, but
  `geometry_from_esri` reads only points. Nothing in `src` calls it yet. Nothing builds an envelope.
- `operations/query/_filter.py`: `QueryFilter._parse_geometry` reads ESRI JSON and simple-syntax strings.
- Nothing outside `geocode_service.py` and its test file calls the `supports_*` methods.
- Tests: `geocode_service` and `mock_client` fixtures; `make_geocode_metadata(capabilities=, locator_properties=)` and
  `make_response` in `tests/helpers.py`.

## 3.1 `GeocodeCapabilities`

**Code**
- `models/capabilities.py`: frozen `GeocodeCapabilities` with `batch_geocode`, `geocode`, `reverse_geocode`, `suggest`,
  and `from_metadata()`. `batch_geocode` is true when Geocode is advertised and `MaxBatchSize` is above 0. The
  docstring says these are what the locator *advertises*.
- `services/geocode_service.py`: add `geocode_capabilities()`; remove the four `supports_*` methods and `_capabilities()`.
- Module docstring of `capabilities.py`: "layer metadata" becomes "layer and service metadata".

**Tests**
- Move the two `supports_*` case tables to `tests/models/test_capabilities.py` as `from_metadata` tests. Add empty metadata.
- `test_geocode_service.py` keeps one test: `geocode_capabilities()` reads the service's metadata.

**Done when** no `supports_*` is left on `GeocodeService`.

## 3.2 `Suggestion` and `SuggestResult`

**Code**
- `models/suggestion.py`: frozen `Suggestion`: `text: str`, `magic_key: str`, `is_collection: bool`, with `_from_esri(entry)`. A collection is
  a group such as "Coffee shops", which can match many places.
- `models/suggest_result.py`: frozen `SuggestResult`: `suggestions: tuple[Suggestion, ...]`, in the server's order, and `to_frame()` with one column
  per attribute, even when empty. Same shape as `SearchResult`.

**Tests**, one file per module: parsing one entry; `to_frame()` with rows, and empty with its columns.

**Done when** both work from a captured response. Exports wait for 8.1.

## 3.3 Geometry serializers

**Code** (`serializers/_geometry.py`)
- `parse_geometry(geometry)`: moved from `QueryFilter._parse_geometry` unchanged, since both now need it. Its own
  `refactor` commit, first.
- `geometry_from_esri(geom) -> BaseGeometry | None` (S12):
  - points as today; multipoints and paths to their shapely types; rings through `make_valid`; an envelope to a box;
  - None for a missing or empty geometry and for `"NaN"` coordinates; Z kept;
  - `ServiceError` (code -1) for a shape it can't read, as today. Curves are among those.
- `envelope_to_esri(geom, sr) -> dict`: the bounding box with its `spatialReference`.

**Tests** (`tests/serializers/test_geometry.py`)
- The two `_parse_geometry` tests move here from `test_filter.py`.
- `geometry_from_esri`: every type back from `geometry_to_esri`, with and without Z; a hole, an island in a hole,
  reversed rings, and a ring that touches itself; an envelope; empty and unreadable input. The point tests stay, except the two
  cases that expect a polyline and a multipoint to raise: those now read.
- `envelope_to_esri` with a WKID and with a WKT.

**Done when** every shape `geometry_to_esri` writes reads back equal.

## 3.4 The operation

**Code**
- `operations/geocode/_params.py`: frozen `SuggestParams` with the S1 fields. `__post_init__` strips `text`, turns
  `category` into a tuple, turns each geometry into shapely plus its spatial reference, and runs every check below.
  None of them needs metadata; the operation checks `category` against the locator's (S6). Unreadable JSON raises `InvalidParameterError`, not the serializer's `ServiceError`.
- `operations/geocode/suggest.py`: `SuggestOperation(service)`, with `_endpoint` and `execute(params) -> SuggestResult`.
  It checks the categories per S6, builds the form data, posts it, and parses the response.
- `services/geocode_service.py`: `categories()`, the metadata's category names as a flat tuple.
- Export both from `operations/geocode/__init__.py`, and the operation from `operations/__init__.py`.

| Raises `InvalidParameterError` when | |
|---|---|
| `text` | isn't a string, or is blank |
| `max_suggestions` | isn't an int (a bool doesn't count), or is below 1 |
| `location` | isn't a point (shapely or ESRI JSON), or is empty |
| `search_extent` | isn't shapely or ESRI JSON, or its box is empty or has no area |
| `in_sr` | is missing when a geometry has no spatial reference, given when none needs it, or isn't a WKID or WKT |
| `category` | is an empty sequence, or has a blank value |
| `preferred_label_value` | isn't one of the two simple names |

**Tests**
- `tests/operations/geocode/test_params.py`: each row above, parametrized; shapely, dict and str inputs give the same
  JSON; one geometry with its own spatial reference and one using `in_sr`; `text` stripped; one category or several.
- `tests/operations/geocode/test_suggest.py`: the form data for no options and for every option; results parsed in
  order; no matches; an unlisted category raises without a post; a listed one in another case is sent.
- `tests/services/test_geocode_service.py`: `categories()` with nested names, and with none.
- New `suggest_operation` fixture in `tests/conftest.py`.

**Done when** the operation returns a `SuggestResult` from a mocked response.

## 3.5 `GeocodeService.suggest()`

**Code**
- Build `SuggestParams` first, so bad input fails without a request. Then `_check_suggest_capabilities()`, which raises
  `ServiceCapabilityError`. Then run the operation, created in `__init__` as `Layer` does.
- The docstring covers: `location` reorders but `search_extent` filters; options a locator may ignore; and that some
  locators advertise Suggest and still answer 400 (`ServiceError`).

**Tests** (`tests/services/test_geocode_service.py`): arguments reach the operation; a locator without Suggest raises
and posts nothing; bad input sends no request at all.

**Done when** a read-only live check passes on City, County and BRETSA: plain text, `location`, `search_extent`, and an
unknown category that raises. This is a throwaway script; the shipped smoke test is 8.5.

## Files touched

```
src/archibald/
  models/capabilities.py               + GeocodeCapabilities
  models/{suggestion,suggest_result}.py   new
  operations/__init__.py               + SuggestOperation
  operations/geocode/{__init__,_params,suggest}.py   new
  operations/query/_filter.py          uses parse_geometry
  serializers/_geocode.py              new: ESRI_PREFERRED_LABELS
  serializers/_geometry.py             every shape in geometry_from_esri; + envelope_to_esri, parse_geometry
  services/geocode_service.py          capabilities, categories(), suggest()
tests/
  conftest.py                          + suggest_operation
  models/{test_capabilities,test_suggestion,test_suggest_result}.py
  operations/geocode/{__init__,test_params,test_suggest}.py   new
  operations/query/test_filter.py      two tests move out
  serializers/test_geometry.py
  services/test_geocode_service.py
```

## Risks

- **Classic locators.** Nothing here is specific to them, and none is left to test on (D29).
- **Return type.** `geometry_from_esri` no longer promises a `Point`, so the Phase 4–6 result models must check for one.

## Out of scope

- `find_candidates(magic_key=...)`: Phase 4. Esri says a `country_code` given to suggest must be given again there.
- World's extra suggest options, such as `returnCollections` and `partialHouseNumber`.
- Public exports, docs and the CHANGELOG: Phase 8.
