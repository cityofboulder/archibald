# Geocode Phase 5 (batch geocode): detailed plan

> **For future chats:** this is the detail for Phase 5 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-batch`, off `feat/1.7`. This phase adds `GeocodeService.geocode()`: many addresses in, the best match
for each out, one item per input row.

Each bullet goes code → review → tests → review → commit when told.

```python
result = await locator.geocode(["1777 Broadway, Boulder, CO", "1739 Broadway, Boulder, CO"])
result = await locator.geocode(df, address_column="site_address", min_score=90)
result = await locator.geocode(df, field_map={"street": "Address", "zip": "Postal"})

result.to_geodataframe()                                              # the input rows plus the matches
retry = result.filter(statuses="failed").to_frame(include_metadata=False)
```

## Findings (2026-12-24)

From `discovery/geocode/capture_batch_options.py` (City, County) and `capture_batch_followups.py` (City). Captures are in
`discovery/geocode/batch_options/`. No token was needed; only World asks for one.

**Requests**

| Sent | What the server does |
|---|---|
| More than `MaxBatchSize` records | **Drops the extra ones, with no error.** City kept the first 500 of 510. |
| Blank record, or only an `OBJECTID` | `U`; the other records are fine |
| Text over the field's length limit | `U`, no error. `find_candidates()` gets a 400 for this. |
| One-line and field records together | Both work |
| Field names in another case, an unknown field, a null field | Work; the unknown one is ignored |
| `OBJECTID` missing or negative | `ResultID` is -1. 0 is fine. |
| `OBJECTID` repeated | Both come back with the same `ResultID` |
| No records | Empty list |

**Responses**

| Option | What the server does |
|---|---|
| `outFields` left out or `*` | All 58 attributes, unlike `findAddressCandidates`, which returns none when it is left out |
| `outFields` without `Status` | **`Status` is missing**, so a match can't be told from a tie. `ResultID` always comes back. |
| `outSR` | Works. An unknown WKID is ignored, and the response says so. |
| `searchExtent` | Filters |
| Unknown `category` | Every row is `U`, plus `responseInfo` |
| Bad `locationType` or `preferredLabelValues` | 400 for the whole batch |
| `location` | No effect in the one case tried |
| `magicKey`, as an option or in a record | Ignored |

- **`M`, `T`, `U`:** a tie (`T`) has a location. "PO Box 791, Boulder, CO 80306" ties with Colorado Ave at 82.
- **Batch matches the same way as `findAddressCandidates`.** 1,360 addresses, clean and damaged, gave the same point or
  the same miss both ways.
- **Speed:** 150 addresses take 0.2 s and 500 take 0.45 s.

**Do suggestions make better matches?** No (`compare_magic_key.py`; City 120 addresses, County 50, World 25, each damaged
seven ways as well as clean). Each was looked up directly, and through suggest's first suggestion and its key.

- When both were right, they gave the same point, or nearly so on World.
- With a typo in the street name but a full city, state and ZIP, direct found 120 of 120 on City and the key 101.
- Every wrong answer through a key scored 100 on City, so `min_score` can't catch it.
- Keys won only on incomplete text: no city, or a street name cut short.

## Decisions

Accepted by the user 2026-12-24, who changed B4 and B14.

| ID | Decision | Alternative |
|---|---|---|
| B1 | No `use_magic_keys` and no `batch_suggest`. Added to the overview as D32. The usage guide (7.3) says to include the city and state, and to use `suggest()` on unmatched rows only when a person picks the suggestion. | |
| B2 | Signature: `geocode(addresses, *, address_column=None, field_map=None, batch_size=None, dedupe=True, min_score=None, out_fields=None, out_sr=None, search_extent=None, in_sr=None, category=None, country_code=None, location_type=None, preferred_label_values=None, match_out_of_range=None, lang_code=None, screen=("empty",))` | |
| B3 | `addresses` is a list of strs or mappings, a Series of strs, or a DataFrame. A DataFrame needs exactly one of `address_column` and `field_map`; nothing else takes either. A list is all strs or all mappings: mixing them raises, since the frame would get both an `address` and an `Address` column and couldn't be sent again (user, 2026-12-28). A bare str or mapping raises and points to `find_candidates()`. | Accept one address and return one item |
| B4 | `field_map` is `{column: locator field}`, as in `DataFrame.rename` (user). Field names ignore case. Two columns for one field raise. | `{locator field: column}`, like an address mapping |
| B5 | A missing address (None or NaN) in a list or Series counts as blank, so `empty` screens it. Any other wrong type raises before anything is sent, naming the row's position. | |
| B6 | No `street_field`, which the overview listed. The street is the first address field on every locator seen. | Keep it |
| B7 | `batch_size` defaults to the locator's `SuggestedBatchSize`, or `MaxBatchSize` when it lists none. Above the maximum raises, since the server would drop rows silently. | |
| B8 | A row missing from the response becomes `failed`, never left out. | |
| B9 | `Status` is always requested. It is dropped from an item's attributes when the caller's `out_fields` didn't include it. `ResultID` is always dropped. | |
| B10 | `out_fields=None` returns every attribute, as in `find_candidates()`. The docstring suggests naming a few for large inputs: `to_frame()` gains a column for each, 58 here. | Default to `Addr_type` only |
| B11 | `low_score` wins over `tied`. | |
| B12 | `has_failures` means `failed` items only. `unmatched`, `tied`, `low_score` and `screened` are answers, not failures. | |
| B13 | If every request fails, every item is `failed` and nothing raises, as in `apply_edits()`. Bad input, a missing capability or unreadable metadata still raise. | |
| B14 | `AddressCandidate` and `GeocodeResultItem` are siblings on a small base, `LocatedItem`: `x`, `y`, `crs` and `to_shapely()` (user). The base isn't exported. A candidate always has an address and a score; a batch row may have neither, so those stay on each class. `attributes` and `address_type` do too, since reverse geocode items (Phase 6), which can use the base, read their type from the `address` dict. | One class for both: five fields always None on a candidate, and an optional score. Or `AddressCandidate` as the base: rows without a match aren't candidates, and a subclass can't make `score` optional. |

## 5.1 Input

**Code** (`serializers/_addresses.py`)
- `normalize_addresses(addresses, *, address_column, field_map)` returns the normalized addresses, in order. It validates
  the input, and uses `normalize_address()` on each address.
- `addresses_to_frame(addresses)` returns the input rows, unchanged, for `to_frame()`. It runs after `normalize_addresses()`,
  which rejects bad input. A list becomes a frame with an `address` column, or one column per field for mappings. A Series
  keeps its index and name.
- Its own `refactor` commit, first: `_field_text` becomes `_normalize_field`.

| Raises `InvalidParameterError` when | |
|---|---|
| `addresses` | is a bare str or mapping, holds something other than strs, mappings or missing values, or mixes strs and mappings |
| `address_column`, `field_map` | both or neither come with a DataFrame, either comes without one, or a column doesn't exist or is there twice |
| `field_map` | is empty, or sends two columns to one field, ignoring case |

**Tests** (`tests/serializers/test_addresses.py`): each input type; index kept; missing values; empty input; the table.

## 5.2 Records

Moved into 5.5: only the operation builds records.

## 5.3 Batch size

**Code** (`services/geocode_service.py`): `suggested_batch_size()`, like `max_batch_size()`. The operation picks the size
(B7).

**Tests**: int, string and missing values in the metadata.

## 5.4 Models

**Code**
- Its own `refactor` commit, first (B14): `models/located_item.py`: frozen `LocatedItem`, with `x`, `y`, `crs` and
  `to_shapely()` moved out of `AddressCandidate`, which inherits it. `to_shapely()`'s error no longer quotes the address,
  which the base doesn't have. A candidate's inherited fields now come first, in its repr and JSON
  too (user, 2026-12-28). Nothing else changes for candidates.
- `models/_literals.py`: `GeocodeStatus`.
- `models/geocode_result_item.py`: frozen `GeocodeResultItem(LocatedItem)`: `position`, `status`, `address` (the matched one)
  and `score`, both None without a match, `attributes`, `screen_rule`, `screen_reason`, `error`; `address_type`.
- `models/geocode_result.py`: frozen `GeocodeResult`: `items`, one per input row in input order; `crs`; the input frame,
  left out of JSON, equality and repr (D30).
  - `has_failures`.
  - `filter(*, statuses, min_score, max_score, screen_rules, address_type, **attributes)` (user, 2026-12-28). Attributes
    work as in `CandidatesResult.filter()`, through `serializers/_geocode.py`, its own `refactor` commit. Screened and failed
    rows have no attributes, so they never match one, and don't count when checking that a name exists.
  - `to_frame(include_input=True, include_metadata=True, metadata_prefix="_geocode_")`, on the shared frame helpers.
    Metadata: every item field but `position` when beside the input, one column per attribute, then the `error_` columns.
  - `to_geodataframe()`, same arguments but `include_metadata`: the points in `crs`, in a `geometry` column, prefixed
    like the metadata when beside the input (user, 2026-12-28). `to_frame()` never returns a GeoDataFrame.

**Tests**, one file per module: each status; `to_shapely()` with and without a location, moved to
`test_located_item.py`; `filter()`; frames with and without the input, from each input type, and empty;
a duplicate index; a clashing column; the JSON and output schema, with the input left out.

## 5.5 The operation

Two reviews after the refactor: preparing the records (steps 1 and 2), then sending them and reading the responses
(steps 3 and 4).

**Code**
- Its own `refactor` commit, first: what `find_candidates()` and `geocode()` share moves out of the candidates classes.
  - `operations/geocode/_params.py`: a `MatchParams(LocatorSearchParams)` base with `min_score`, `out_fields`, `out_sr`,
    `location_type`, `preferred_label_values`, `match_out_of_range`, `lang_code`, `screen` and their checks.
  - `operations/geocode/base.py`: building the option form data, resolving address fields, and screening.
- `GeocodeParams(MatchParams)`, frozen: `addresses`, `address_column`, `field_map`, `batch_size`, `dedupe`. It inherits
  `location`, which `geocode()` doesn't offer and leaves None.
- `operations/geocode/geocode.py`: `GeocodeOperation.execute(params) -> GeocodeResult`:
  1. Check fields, categories and batch size against the metadata.
  2. Screen, dedupe and split into batches. With nothing to send, return without a request.
     - `OBJECTID` is the position of the first row with that address.
     - Repeats are compared ignoring case, on the whole normalized address (D7).
  3. Post the batches in a task group. Each turns its own exception into `failed` items through `errors.failure_error`.
     The client limits how many run at once (D12).
  4. Match responses to rows by `ResultID`, and copy each to its repeats.
- Location comes from `location`, never from `attributes.X`/`Y`, which are 0 for a miss.

| Response | Item |
|---|---|
| `M` / `T`, scoring at least `min_score` | `matched` / `tied` |
| `M` or `T`, scoring less | `low_score`, data kept |
| `U` | `unmatched`; no address, score or location |
| No entry for the row, or the request failed | `failed`, with `error` |

**Tests**: `test_params.py` for the new checks; `test_geocode.py` for the records and options sent, shuffled `ResultID`s, one
failed batch of several, every batch failed, a row missing from the response, everything screened, empty input, repeats with
`dedupe` on and off, differing by case and spacing or in field order, `low_score`, `batch_size` over the limit, and `Status` requested but not returned.

## 5.6 `GeocodeService.geocode()`

**Code**: build the params, check that the locator supports batches with `_check_batch_geocode_capabilities()` (D6), run the
operation.

**Tests**: arguments reach the operation; a locator without batch support raises and posts nothing; bad input sends no
request.

**Done when** a read-only live check passes on City, County and BRETSA: a list, a Series, a DataFrame both ways, more rows
than one batch, repeats, a miss, a tie, a screened row, `out_sr`, and `to_geodataframe()`.

## Risks

- **Memory:** 100,000 rows with all 58 attributes is a lot of dicts. Naming `out_fields` avoids it (B10).
- **World costs credits per address.** `dedupe` helps. The guide covers the rest if World is documented (D11).

## Out of scope

- Magic keys and suggestions in batches (B1).
- Retrying failed rows. `filter(statuses="failed")` gives the caller the rows to send again.
- `location`: no effect seen in batch.
- Public exports, docs and the CHANGELOG: Phase 7.
