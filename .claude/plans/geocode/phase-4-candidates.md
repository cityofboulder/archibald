# Geocode Phase 4 (find candidates): detailed plan

> **For future chats:** this is the detail for Phase 4 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-candidates`, off `feat/1.7`. This phase adds `GeocodeService.find_candidates()`: one address in, every
possible match out. It also adds the address normalizing and screening that Phase 5 (batch) reuses.

Each bullet goes code → review → tests → review → commit when told.

```python
result = await locator.find_candidates("1777 Broadway, Boulder, CO", min_score=90)
best = result.candidates[0]
await layer.query(geometry=best.to_shapely(), in_sr=best.crs)

await locator.find_candidates({"Address": "1777 Broadway", "Postal": 80302})
await locator.find_candidates(suggestion.text, magic_key=suggestion.magic_key)
```

## Findings (2026-12-24)

From `discovery/geocode/capture_find_options.py` (City, County, BRETSA, World) and `capture_find_followups.py` (City,
County). Captures are in `discovery/geocode/find_options/`. "Docs" is Esri's REST reference.

**Input**

| Input | What the server does |
|---|---|
| Nothing, or blank | Empty list, no error |
| Text over the field's `length` (200 or 300) | 400 that names the field and the limit |
| Extra spaces, a newline, lower case | Same match |
| Address fields in another case | Work |
| An unknown address field | Ignored, no error |
| One line and fields together | The one line wins |
| ZIP sent as `80302.0` | Score drops to 99.44, and a second candidate appears |
| Magic key alone | Works on all four. Docs: it "will not function correctly if passed alone"; send the text too. |
| Magic key with different text | The key wins; the text is ignored |
| Bad key, or one from another locator | 400 with a clear message |
| Magic key with a far `searchExtent` | Empty list |

**Options**

| Option | What the server does |
|---|---|
| `maxLocations` | 0 or -1: empty list. Left out: every match, up to the locator's limit (World: 50). |
| `outFields` left out | `attributes` is empty. The address, score and location always come back. |
| `outFields` unknown | Ignored, no error. In another case, it works, and the response uses the spelling sent. |
| `outSR` | WKID and WKT both work. An unknown WKID is ignored: coordinates come back in the locator's own system, and the response says so. |
| `outSR` and attributes | `X`, `Y`, `DisplayX`, `Xmin` and the rest **stay in the locator's system**. Only `location` and `extent` change. |
| `location` | Reorders, so the best score may not be first. It also changed the number of candidates (5 → 8 on City) and moved street matches to the nearest point on the street. |
| `searchExtent` | Filters |
| Unknown `category` | Empty list plus `responseInfo.message`, as in suggest |
| `sourceCountry` | Honored by World, ignored by the local locators. Docs: several codes allowed. |
| `countryCode` | Not the same thing here: it is an address field, and `FRA` dropped a City match from 100 to 90 |
| `preferredLabelValues` | One city value plus one street value. Two from the same group: 400. No visible effect locally. |
| `locationType` | `street` moved nothing on City or County. Docs: only matters when the data has street entrances. |
| `matchOutOfRange` | No difference in five addresses tried. Docs: default true, and reaches at most 100 numbers past the range. |
| `langCode` unknown | Ignored |

**Stray characters** (`capture_dirty_text.py`, `capture_dirty_suggest.py`; City and County)

| Text contains | find | suggest |
|---|---|---|
| Non-breaking space, tab, byte order mark, doubled commas, `#` | No change | Not all tried; no change |
| Zero-width space after the number | 99.61 and a second candidate | Loses the address |
| Zero-width space or soft hyphen inside a word | 97.76 and a second candidate | No change |
| Control character between number and street | A wrong place, 72 | Nothing |
| NUL inside a word | Nothing | No change |
| Curly quotes; `�` | 93.52, street only; 97.76 | Not tried |

After `clean_text()`, every invisible case scores 100.

**Results**
- Scores arrive as ints and floats. Nothing came back below 73; City, County and BRETSA have a `MinimumCandidateScore` of 70.
- "Broadway, Boulder, CO" returns several candidates scoring 100, all streets. Only `Addr_type` tells them from an address.
- "PO Box 791, Boulder, CO 80306" returned Colorado Ave on City (82) and Boulder St on County (82). That is what the
  `po_box` rule prevents.
- `&`, `|`, `and` and `at` all work as intersection connectors on all four, including those that list none.

## Decisions

Accepted by the user 2026-12-24, who added F14.

| ID | Decision | Alternative |
|---|---|---|
| F1 | `address` is the one positional argument and is required: a str, or a mapping of the locator's address fields. `magic_key` is an optional keyword sent along with a str address, as Esri documents; with a mapping it raises. Changes the overview's "one at a time". | Accept a `Suggestion` as `address`. Shorter to call, but awkward when the key comes back from a web page or an MCP client as plain text. |
| F2 | `out_fields=None` returns every field, as `query()` does. Otherwise a score of 100 can't be told apart: a street or a rooftop. | Match Esri's default and return none |
| F3 | The country option is `country_code`, the same name `suggest()` uses, sent as `sourceCountry`. One code. Changes the overview's option table, which had `source_country`. | Keep Esri's two names |
| F4 | Signature: `find_candidates(address, *, magic_key=None, max_locations=None, min_score=None, out_fields=None, out_sr=None, location=None, search_extent=None, in_sr=None, category=None, country_code=None, location_type=None, preferred_label_values=None, match_out_of_range=None, lang_code=None, screen=("empty",))` | Leave out `location_type`, `match_out_of_range` and `lang_code`, which did nothing locally |
| F5 | Mapping keys must be the locator's `address_fields()`, ignoring case. An unknown one raises, since the server would silently ignore it. | |
| F6 | Normalizing: remove invisible characters (extended 2026-12-24, user), collapse whitespace and strip; drop None, NaN and blank fields; a whole-number float becomes an int (`80302.0` → `"80302"`). Nothing else: lost leading zeros and visible characters, such as curly quotes or `�`, are the caller's to fix. `suggest()` cleans its text the same way. | Leave invisible characters to the caller, who can't see them |
| F7 | No formatting of a mapping as one line, which 4.1 listed. Mappings are sent as fields, and nothing needs the one-line form. | |
| F8 | `min_score` is applied after the response, so with `max_locations` fewer can come back than exist. The docstring says so, and that locators already drop low scores themselves. | |
| F9 | `out_fields` must match `candidate_fields()` exactly, as in `query()`. | Ignore case |
| F10 | An address over the length limit goes to the server, whose 400 is clear. | Check it here |
| F11 | A magic key skips screening, since the server ignores the text. | |
| F12 | An unknown `out_sr` isn't caught. `crs` comes from the response, so it is always true to the coordinates. The docstring says to check it. | |
| F13 | Share code now (S9): both params classes need the same location, extent and category checks, and both operations the category lookup. | |
| F14 | `CandidatesResult.filter(*, address_type=None, **attributes)` (user): one keyword per attribute, whatever the locator returned. Names ignore case and underscores, so `city`, `st_name` and `postal_ext` find `City`, `StName` and `PostalExt`, and the locator's own spelling works too. `address_type` is spelled out because `Addr_type` is the odd one, and it matches the `AddressCandidate` property. Each takes a value or a list. For an attribute, None finds missing values, null or blank; `address_type=None` keeps all (user, 2026-12-28). A candidate must match every keyword. Values compare exactly. A name that no candidate has raises, listing the ones available, since it was misspelled or left out of `out_fields`; with no candidates there is nothing to check, so the result stays empty. `**attributes` doesn't go against D27, which is about options sent to the server. | Name every attribute in the signature: editors could complete them, but they vary by locator (26 to 69), so some would be missing or never match |

## 4.1 Normalizing

**Code** (`serializers/_addresses.py`): `clean_text(text) -> str`, also used by `SuggestParams`, and
`normalize_address(address) -> str | dict[str, str]`, per F6. Raises
`InvalidParameterError` for anything but a str or a mapping, and for a field value that isn't a str, number, None or NaN.

**Tests** (`tests/serializers/test_addresses.py`): whitespace; blank, None and NaN fields; int and float ZIPs; wrong types.

## 4.2 Screening

**Code**
- `exceptions.py`: `RejectedAddressError` → `ScreenedAddressError` (D31), message "Address screened out by the
  'po_box' rule: ...". Never exported, so no deprecation. Its own `refactor` commit, first.
- `models/_literals.py`: `ScreenRule`. No `SCREEN_RULES` constant (dropped 2026-12-24, user): callers name the rules they want.
- `serializers/_addresses.py`: `screen_address(address, rules, *, street_field, connectors) -> tuple[ScreenRule, str] | None`:
  the first rule that applies and why, or None. `address` is already normalized. `find_candidates()` raises from it;
  Phase 5 turns it into an item.
- Rules, exemptions and the default connectors are in the overview, § Screening.

**Tests**: each rule's hits and near misses ("1777 Boxelder St", "123 Rural Rd"); ZIP and intersection exemptions; "at" only as
a whole word; one-line against fields; no rules.

## 4.3 Locator properties

**Code** (`services/geocode_service.py`)
- Public: `address_fields()` and `candidate_fields()`, each a `FieldsResult`, like `Layer.fields()`.
- Private: `_single_line_field()`, the metadata's name or None; `_intersection_connectors()`, split on spaces, or the
  defaults when none are listed.

**Tests**: modern and classic metadata; no single-line field; connectors listed and not. `make_geocode_metadata()` gains
the fields.

## 4.4 Models

**Code**
- `models/address_candidate.py`: frozen `AddressCandidate`: `address: str`, `score: float`, `x`, `y` (float or None),
  `crs: int | str | None`, `attributes: dict`; `address_type`, a property reading `Addr_type`, None when it wasn't
  requested; `to_shapely()`, raising `MissingGeometryError` without a location.
- `models/candidates_result.py`: frozen `CandidatesResult`: `candidates: tuple[AddressCandidate, ...]`, in the server's
  order; `crs`, needed when there are no candidates.
  - `to_frame()`: `address`, `score`, `x`, `y`, then one column per attribute, named as the locator does.
  - `to_geodataframe()`: the same, plus point geometry in `crs`.
  - `filter(*, address_type=None, **attributes)`: a new `CandidatesResult` with the candidates that match (F14), in the
    same order and `crs`: `result.filter(address_type=["PointAddress", "Subaddress"], city="BOULDER")`.
- The docstrings warn that the `X` and `Y` attributes ignore `out_sr`.
- `extent` is left out: nothing in the plan uses it, and it can be added later.

**Tests**, one file per module: parsing; a `"NaN"` location; WKT-only `crs`; frames with rows and empty; `filter()` by one value,
several values and several names, by friendly and locator spelling, with no match, with an unknown name, and on an empty result; both models convert to JSON
and give a schema (D30).

## 4.5 The operation

**Code**
- Its own `refactor` commit, first (F13):
  - `operations/geocode/_params.py`: a `LocatorSearchParams` base with `location`, `search_extent`, `in_sr`, `category`,
    `country_code` and their checks, moved out of `SuggestParams`.
  - `operations/geocode/base.py`: `BaseGeocodeOperation` with the category lookup, moved out of `SuggestOperation`.
- `CandidatesParams`, frozen. Its checks need no metadata.
- `operations/geocode/candidates.py`: `CandidatesOperation.execute(params) -> CandidatesResult`. Checks categories, fields and
  screening against metadata, posts, parses, and applies `min_score`.
- `serializers/_geocode.py`: `ESRI_PREFERRED_LABELS` gains the other three names.

| Raises `InvalidParameterError` when | |
|---|---|
| `address` | isn't a str or mapping, names an unknown field, or is a str when the locator has no single-line field |
| `magic_key` | is blank, or given with a mapping |
| `max_locations` | isn't an int, or is below 1 |
| `min_score` | isn't a number from 0 to 100 |
| `out_fields` | names an unknown field |
| `out_sr` | isn't a WKID or WKT |
| `location_type`, `screen` | has an unknown value |
| `preferred_label_values` | has an unknown value, an Esri name, or two from one group |
| `location`, `search_extent`, `in_sr`, `category` | as in `suggest()` |

A screened-out address raises `ScreenedAddressError`, a subclass of `InvalidParameterError`.

**Tests**: `test_params.py` for the table; `test_candidates.py` for the form data (one line, fields, magic key, every
option), classic's `Single Line Input` name, `min_score`, screening raising without a post, and no matches. Shared checks are tested on the base classes (user), with one case each on the params that use them.

## 4.6 `GeocodeService.find_candidates()`

**Code**: build the params, check that the locator advertises Geocode, run the operation, as `suggest()` does.
`Suggestion.magic_key`'s docstring points here.

**Tests**: arguments reach the operation; a locator without Geocode raises and posts nothing; bad input sends no request.

**Done when** a read-only live check passes on City, County and BRETSA: one line, fields, suggest → magic key, `out_sr`,
`min_score`, a miss, and a candidate used in `layer.query()`. Then W1, first half: suggest and find on World.

## Risks

- **`alpha_only` and `po_box` are pattern matching** and will misjudge some addresses. Both are off by default (D4).
- **Classic locators** are tested only against captures (D29).

## Out of scope

- Several addresses at once: Phase 5.
- `street_field=`: Phase 5. Screening here uses the locator's first address field.
- World's own options, including `forStorage`.
- Public exports, docs and the CHANGELOG: Phase 7.
