# Geocode Phase 6b (finding locators): detailed plan

> **For future chats:** this is the detail for Phase 6b only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-portal`, off `feat/1.7`. This phase adds `Portal.geocoders()`: the locators a portal lists, with the URLs
to open them by.

Each bullet goes code → review → tests → review → commit when told.

```python
result = await portal.geocoders()
result.to_frame()                 # name, url and item_id, one row per locator

locator = GeocodeService.from_url(client, result.items[0].url)
await locator.geocode(addresses)
```

## Findings (2026-12-29)

From `discovery/geocode/capture_portal_geocoders.py`, anonymous. Captures are in `discovery/geocode/portal_geocoders/`.

| Portal | Locators listed, in order (`ordinal`) |
|---|---|
| Boulder, ArcGIS Online | City of Boulder Address Locator (0), ArcGIS World Geocoding Service (6) |
| Boulder, Enterprise | City Of Boulder Address Locator (0), Boulder County Address Locator (3) |
| `www.arcgis.com` | ArcGIS World Geocoding Service (no `ordinal`) |

- Every entry has `name` and `url`. Only the Enterprise ones have an `itemId`.
- The same locator can have a different name on each portal: "City of" and "City Of". Its URL is the same.
- All the URLs answered without a token.
- Esri's docs call the list "Array of ArcGIS geocoding services to use for geocoding". They don't say that the first is the
  default, that names are unique, or that the list can't be empty. Two admin guide pages wouldn't load.
- The list is the portal's choice, not every locator: the city server also has `locators/BoulderCounty_Locator_testingQin`,
  which neither portal lists. `server.walk()` finds it.

## Decisions

Settled with the user 2026-12-29.

| ID | Decision | Instead of |
|---|---|---|
| **P1** | `await portal.geocoders()` returns a `LocatorsResult`: `items`, a tuple of `LocatorInfo` in the portal's order, and `to_frame()`. Empty when the portal lists none. | A tuple of `GeocodeService`, which can't be shown as a table or turned into JSON |
| **P2** | No `portal.geocoder()` (user). `GeocodeService.from_url(client, info.url)` opens one. | A lookup by name |
| P3 | `from_item()` doesn't take a `LocatorInfo`. The entries often aren't items, and `from_url()` already works. | |
| P4 | `LocatorInfo` has `name` (as the portal shows it), `url` and `item_id`. The entries' `suggest` and `batch` flags are left out: they are the portal's settings, and `geocode_capabilities()` says what the locator itself supports. | |
| **P5** | No `BaseService.name` and no `server.geocoder()`. Nothing needs the first now, and `from_url()` opens a `ServiceInfo` from `server.walk()`. | |
| P6 | The docstring says the portal's order is kept, and doesn't call the first one the default. | |
| P7 | World is returned like any other. The docstring says that batch geocoding on it costs ArcGIS Online credits. | Leaving it out |

## 6b.1 Models

**Code**, both frozen, one per file, shaped like `ItemInfo` and `SearchResult`:
- `models/locator_info.py`: `LocatorInfo`: `name`, `url`, and `item_id`, None when the entry has none.
- `models/locators_result.py`: `LocatorsResult`: `items` and `to_frame()`, which has one column per `LocatorInfo` attribute, even
  with no rows.

**Tests**, one file per module: an entry with an item id and one without; the frame, and an empty one; JSON and schema.

## 6b.2 `Portal.geocoders()`

**Code** (`portal/portal.py`): reads `helperServices.geocode` from `_get_self()`, which is requested once and kept. It is one fixed
read with nothing to validate, so it stays on `Portal` and gets no operation class.

**Tests** (`tests/portal/test_portal.py`): the order; no second request when `portals/self` is already loaded; no
`helperServices`, and an empty list.

**Done when** a read-only live check passes: both city portals and `www.arcgis.com` list the locators above, and each one opens
with `from_url()` and reports its capabilities.

## Out of scope

- Locators the portal doesn't list. `portal.search(types="Geocoding Service")` and `server.walk()` find those.
- `server.geocoders()` (user). `walk()` already lists a server's locators, and names the folders it couldn't read, which a
  `LocatorsResult` would hide. The Phase 7 guide can show how. It can be added later.
- Public exports, docs and the CHANGELOG: Phase 7.
