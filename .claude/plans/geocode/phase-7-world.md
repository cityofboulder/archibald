# Geocode Phase 7 (World geocoder): detailed plan

> **For future chats:** this is the detail for Phase 7 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`. The release is Phase 8.

## Context

Branch `feat/1.7-world`, off `feat/1.7`. Esri's World geocoder already works through `GeocodeService`. This phase adds the one
thing it needs that the class can't do, asking to store results, and warns the caller that World can cost credits.

Each bullet goes code → review → tests → review → commit when told.

```python
auth = PortalTokenAuth(username, password, portal_url="https://boulder.maps.arcgis.com")
async with Client(auth) as client:
    world = GeocodeService.from_url(client, "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer")
    await world.geocode(addresses)                                   # costs credits
    await world.reverse_geocode(points, in_sr=4326)                  # free; may be shown, not stored
    await world.reverse_geocode(points, in_sr=4326, for_storage=True)  # costs credits; may be stored
```

## Findings (2026-12-29)

From `discovery/geocode/world_signed_in.py` with a City account on ArcGIS Online, and `for_storage_local.py`. World's answers
aren't saved, because of the storage rule below. "Docs" is Esri's REST reference.

**Signing in**

| Case | Result |
|---|---|
| `PortalTokenAuth` on the organization's URL | Works for every method |
| A token World rejects | The client signs in again and the request succeeds |
| No token: `geocode()`, or any request with `forStorage=true` | 499 "Token required". `geocode()` reports it as `failed` rows, without raising. |
| No token: suggest, find, reverse | Work |
| An account without the geocoding privilege | Not tested. Docs: 403, the token "does not have permission to access the service". |

The account's privileges are in `portals/self`, under `user.privileges`: `premium:user:geocode` and
`premium:user:geocode:stored`.

**Cost and storage (docs)**

| Request | Cost | May the result be stored? |
|---|---|---|
| Find and reverse | Included in the subscription | No: "contractually prohibited". It may be "temporarily displayed on a map". |
| Find and reverse with `forStorage=true` | 40 credits per 1,000 | Yes |
| Batch, which has no `forStorage` | 40 credits per 1,000, priced only as "Stored" | Not stated outright |

"Billing occurs for the number of geocoding results returned from a request." What we were
charged couldn't be measured (O2).

**Behavior**
- `forStorage=true` changes nothing on City, County and BRETSA: same answer, no error.
- `locatorProperties.isAGOWorldLocator` is true on World and false on those three.
- "1777 Broadway" without a city matched Broadway, Virginia. `search_extent` fixed it.
- A correct intersection and a correct place name came back `tied`.
- Without `feature_types`, reverse prefers places: city hall gives "City of Boulder", not 1777 Broadway.
- `category`, `country_code`, `location_type`, `search_extent`, `out_sr`, `field_map` and `out_fields` all had an effect.
  `preferred_label_values`, `match_out_of_range` and `lang_code` were accepted, with no visible effect on these addresses.

## Decisions

Accepted by the user 2026-12-29, who changed G4.

| ID | Decision | Alternative |
|---|---|---|
| **G1** | World is supported in 1.7.0: `for_storage`, a credits warning, and a guide section in Phase 8. Settles D11 as option C, kept small. | Document it only (option B). `find_candidates()` and `reverse_geocode()` results could then never be stored. |
| **G2** | `for_storage: bool = False` on `find_candidates()` and `reverse_geocode()`. It is sent only when True. Not on `geocode()`, which has no such option. | On by default, which would spend credits without asking |
| **G3** | No check of the caller's privileges. The server's 499 or 403 says it. See below. | A check before sending |
| **G4** | A `UserWarning` before every `geocode()`, `find_candidates()` and `reverse_geocode()` request to World, with or without `for_storage` (user). See below. | Docstrings only, or a warning only for what Esri charges for today |
| G5 | None of World's other options (`searchWithin`, `matchID`, `returnMatchNarrative`, `comprehensiveZoneMatch`, `interpolatePointAddress`, `excludeIntersectionType`, `partialHouseNumber`). Add one when someone needs it. | |
| G6 | No shortcut such as `GeocodeService.world(client)`. `portal.geocoders()` lists it, and the guide gives the URL. | |

### G3: privileges aren't capabilities

| | A capability check | A privilege check |
|---|---|---|
| Asks | What can this locator do? | What may this caller do? |
| Read from | The locator's own metadata, already cached | `portals/self` on the caller's portal: another request, to another host |
| Same for everyone | Yes | No |
| Applies to | Every locator | Only World and services like it. City and County don't look at these privileges. |

Capability checks exist because a locator that lacks an operation can answer with something misleading, such as a 400 "Invalid
URL.". World's 499 already says what is wrong, costs nothing, and is always current. A check of our own would have to know
which locators need which privilege, and could refuse a request that the server would have accepted.

Two things to know about relying on the server:
- 499 means there was no token. 403 means a token without the privilege. The 403 is from Esri's docs, not tested, and that is
  enough (user).
- `geocode()` and `reverse_geocode()` don't raise. Without a token, every row is `failed` and `has_failures` is True. The
  guide shows how to check.

### G4: the warning

```
UserWarning: This may use ArcGIS Online credits: sending 18 addresses to Esri's World geocoder.
```

- **When:** after screening and dedupe, so the count is what is really sent, and before the first request. Nothing to send, no
  warning.
- **Which locators:** those with `isAGOWorldLocator` true, from metadata that is already cached. City, County and BRETSA have
  it false.
- **Why every lookup, and "may":** Esri decides what it charges for, and can change it (user).
- **Not `suggest()`**, which only completes typed text.
- **No price in the text**, since Esri can change it.
- **How often:** Python shows the same text once for each line of the caller's code. A loop of single lookups warns once.
- **To silence it:** `warnings.filterwarnings("ignore", message="This may use ArcGIS Online credits")`.
- **To refuse to spend:** the same with `"error"`. The warning is then raised before anything is sent, which also stops
  lookups that Esri includes in the subscription.

## Test results and open questions

| ID | Question | Answer |
|---|---|---|
| O1 | Is `forStorage=true` accepted with a token? | Yes, on find and reverse (2026-12-29) |
| O5 | Does `forStorage` change the answer? | No: identical on both, for one address and one point |
| O2 | When does a charge show, and is a miss free? | **Can't be told from the balance**, which covers the whole organization. After 18 batch addresses (0.72 at the listed price) it held for about 20 minutes, then fell by 1.05 in 20 minutes. The docs give Esri's prices and say they are Esri's. |
| O3 | Are find and reverse free with a token? | The same. Esri's docs say so. |
| O4 | Is a missing privilege a 403? | Not tested; left to Esri's docs (user) |
| **O6** | May batch results be stored? | Open. Ask Esri. Until then the guide says that Esri prices batch only as "Stored", and doesn't state it outright. |
| O7 | Do ArcGIS Location Platform API keys work? | Out of scope |

Nothing here holds up 7.1. The organization's Status page in ArcGIS Online may show the real charge for 2026-12-29: 20 billable
lookups, 0.80 at the listed price. A miss that turns out to be free would make the warning's count an upper limit.

## 7.1 `for_storage`

**Code**
- `operations/geocode/_params.py`: `for_storage: bool = False` on `CandidatesParams` and `ReverseGeocodeParams`. Anything but a
  bool raises `InvalidParameterError`, since a truthy `"false"` would spend credits.
- `operations/geocode/candidates.py` and `reverse.py`: send `forStorage=true` when it is set.
- `services/geocode_service.py`: the argument on both methods. The docstring says when it is needed, that it costs credits and
  needs a token, that `reverse_geocode()` pays for each distinct point, and that locators other than World ignore it.

**Tests**: `test_params.py` for a value that isn't a bool; `test_candidates.py` and `test_reverse.py` for sent when True and absent
when False; `test_geocode_service.py` gets it in the existing argument tests.

## 7.2 The credits warning

**Code**
- `services/geocode_service.py`: `is_world_locator()`, an async method under Properties like `max_batch_size()` (user).
- `operations/geocode/base.py`: a private method that takes the number of lookups and warns if the locator is World.
- `operations/geocode/geocode.py` calls it with the number of records; `candidates.py` and `reverse.py` with the number of
  lookups.

**Tests**: `test_base.py` for World, a locator with the flag false, one without the flag, and nothing to send; `test_geocode.py` for
the count after screening and dedupe, and for no request when the warning is turned into an error; `test_candidates.py` and
`test_reverse.py` for a warning with and without `for_storage`; `test_geocode_service.py` for `is_world_locator()`, and that the
warning names the caller's file.

## Finishing

**Done when** `world_signed_in.py storage --spend` passes using the new argument instead of a raw request, and warns, and
`find_candidates()` and `reverse_geocode()` with `for_storage=True` still work on City and County.

Both passed 2026-12-29. `for_storage=True` gave the same answers as without it on all three. World warned on every lookup;
City and County never did.

## For the Phase 8 guide

A World section: the URL, signing in, that it can cost credits (a link, no prices), the storage rule, `for_storage`, including a city or `search_extent`,
the credits warning and how to silence it or make it an error,
checking `tied` rows instead of dropping them, and checking `has_failures`. `geocode()` is charged for each address sent and
needs a token. Reverse prefers places unless `feature_types` is given. What a 499 and a 403 mean.
These notes were to be docstrings (7.3); the user moved them here.

## Out of scope

- API keys (O7), World's other options (G5), and estimating or limiting credits.
- Automated tests against World: they would need an account and cost credits.
