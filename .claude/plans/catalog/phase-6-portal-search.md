# Catalog Phase 6 (portal search: `Portal.search()`, `item_groups()`): detailed plan

> **For future chats:** this is the detailed plan for Phase 6 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

Phase 5 is merged into `feat/catalog` (`554f63a`). Phase 6 goes on `feat/catalog-portal`, branched
off it. It supplies the first step of the MCP MVP (C13):

```python
portal = Portal(client)
found = await portal.search(
    "trails", tags="osmp", types=("Feature Service", "Map Service"), limit=10
)
service = await Service.from_item(client, found.items[0])        # no second item lookup (I13)
layers = await service.layers()
layer = await Layer.from_item(client, found.items[0], layer_name="Trails on OSMP")
```

Lifecycle per bullet: code → review → tests → review → commit when told. Docs and CHANGELOG land
in Phase 9.

### What exists

| Piece | Today |
|---|---|
| `Portal(client, *, portal_url=None)` | one method, `item(item_id)`; requests go through `client.get(url=...)` |
| `ItemInfo._from_esri` | parses `content/items/{id}`; written to be reused by search (phase-4 4.2) |
| Dependency direction | `services` → `portal` → `operations` → `client`; `portal` never imports `services` (I12), and operations import `Portal` and `Layer` only for type hints |
| `TruncatedResponseError` | raised when the server cuts a response short and the rest can't be fetched |
| Async iterators | none in the public API; `query()` and `layers()` return complete results |

## 6.0 Discovery findings (2026-12-12)

Run anonymously with `discovery/catalog/discover_search*.py` (gitignored; the first two save JSON
under `discovery/catalog/raw/<portal-host>/search/`, the others print totals), on `www.arcgis.com`,
`boulder.maps.arcgis.com` and `gis.bouldercolorado.gov/portal`. **Only finding 4 was
checked signed in.**

1. **The response is `{query, total, start, num, nextStart, results}`**, the same on all three.
   `start` is 1-based, `num` defaults to 10 and is silently cut to 100, `nextStart` is `-1` on the
   last page.
2. **Only the first 10,000 hits can be read.** `start + num - 1` over 10,000 is an error (code 500,
   "Result window is too large"). On ArcGIS Online `total` also stops at 10,000, so 10,000 means
   "at least". Enterprise reported 10,000 once too.
3. **An org's own portal URL doesn't limit the search to the org.** `trails` on
   `boulder.maps.arcgis.com` reports 10,000 hits from all of ArcGIS Online; with
   `orgid:ePKBjXrBZ2vEEgWd` it's 106. `orgid:` works on Enterprise too.
4. **The org id is `portals/self` → `id`.** Both city portals return it anonymously;
   `www.arcgis.com` has none when anonymous. `UserTokenAuth`'s default portal is
   `www.arcgis.com`, which returns the signed-in user's org
   (2026-12-13, smoke script run by the user).
5. **Broken query text is never reported.** `trails AND`, `trails "osmp`, `trails: osmp` and
   `trails?` return 0 hits and no error. Only an empty `q` is an error (400, "Unable to perform
   search"). Backslash-escaping or quoting works (`trails\?` → 106).
6. **Broken text in `q` with the limits in the separate `filter` parameter can return everything.**
   On ArcGIS Online `q=trails AND`, `filter=orgid:...` returns all 1,861 org items: the bad `q` is
   dropped and the filter is kept. With both in `q`, the same text returns 0.
7. **`AND` and `OR` need parentheses.** `bike OR lanes AND (types)` finds 1 item;
   `(bike OR lanes) AND (types)` finds 56.
8. **Plain words are ANDed** (`bike lanes` = `bike AND lanes` = 3; `OR` = 84), so a whole sentence
   finds few items.
9. **`type:"Feature Service"` matches exactly that type**, case-insensitively: all 711 hits across
   every page had it, and the same held for Map Service and Web Map on both portals. A partial
   type (`type:"Feature"`) matches other types as well.
10. **Search entries parse as `ItemInfo` unchanged.** 1,133 of 1,133 parsed, all with a URL. Against
    `content/items/{id}` for 24 of them, the only difference was `categories` on one.
11. **Paging is stable:** 768 of 768 (ArcGIS Online) and 365 of 365 (Enterprise), no duplicates.
12. **A quarter of the city's ArcGIS Online service items name a layer, not a service:** 190 of 768
    have a `/N` URL (180 are "Feature Service" → `MapServer/N`). Enterprise: 2 of 365.
    `Service.from_item` raises on these (I8), so the MVP flow has to expect it.
13. **An unknown `sortField` is silently ignored.**
14. **Descriptions are long:** up to 18,000 characters, 225,000 across the 768 items.
15. **`portals/self` has no `urls` key anonymously**, so the hosted server root still needs a
    signed-in check (8.2).
16. **`helperServices.geocode` entries** always have `name` and `url`; the other keys vary.
    Boulder's ArcGIS Online org lists the city locator and Esri's World locator; Enterprise lists
    the city and county locators. The city locator is on `gis.bouldercolorado.gov`, which an
    ArcGIS Online client doesn't trust, so it gets no token (C4 unchanged).
17. **Group entries** have `id`, `title`, `owner`, `access`, `snippet`, `tags` and about 25 more
    keys. Two public groups seen, both under `other`.
18. **Quoting each word makes any text safe** (27 strings, both city portals). `"trails?"`,
    `"trails" "AND"`, `"osmp:trails"` and an unclosed quote (escaped as `\"`) all search as plain
    words, with the same totals as backslash-escaping every special character. Only `"` and `\`
    need escaping inside the quotes. Quoting doesn't change plain words (`trails`: 106 both ways).
19. **Words made only of punctuation misbehave:** `trails "&&" osmp` finds 0 where `trails osmp`
    finds 82, and a lone `"?"` matches every item in the org.
20. **Field clauses**, on both portals: `title:("osmp" "trails")` matches titles with both words in
    any order. `tags:"open space"` finds 65 items and `tags:"space"`
    72, so a value matches words inside a tag rather than the whole tag. `owner:"name"` is exact and
    case-insensitive. `field:("a" OR "b")` gives the same totals as the spelled-out form for
    `type`, `owner` and `tags`, alone and combined. An unknown field finds 0 with no error.
21. **`title:` only narrows.** Plain text already searches titles: every `title:"word"` hit was also
    a plain-text hit (4 words, both portals; `trails` 106 vs 52). The first 10 plain-text hits for
    `trails` on ArcGIS Online all had "trail" in the title, so ranking already favors it.
22. **Broken syntax can be told from no hits with one more request:** `(raw) OR type:("Web Map")`.
    If `raw` is broken the whole search finds 0; if it's valid, the second half finds plenty.
    Right on all three portals for dangling or doubled operators, unclosed quotes, a bare `/` and
    ISO dates; with `OR orgid:` in place of the type clause, also for an unclosed parenthesis or
    bracket, `()`, `^`, `!`, `{}` and `a:b:c`. Not used (S12). Not caught, because Esri accepts them: an unknown
    field (`bogus:trails`, and `trails: osmp`, which reads as field `trails`) and the wildcard
    `trails?`. `trails ~` is accepted too, and matches every item in the org.
23. **What raw syntax adds works on both portals:** `trail*`, `title:trail*`, `NOT tags:osmp`,
    `bike OR trail`, `title:bike OR tags:bike`, `modified:[<epoch ms> TO <epoch ms>]`. Dates must
    be epoch milliseconds; ISO dates count as broken syntax.
24. **Locators are items too** (`type:"Geocoding Service"`): 5 on ArcGIS Online, 10 on Enterprise.
    `GeocodeService.from_item` already opens them. `helperServices.geocode` is the org's chosen
    list: all 4 entries worked with `from_url`, while the 2 ArcGIS Online locator items tried
    point at a service that no longer exists. Only Enterprise entries carry an `itemId`.
25. **Exclusions add up.** Of 106 `trails` items, 65 have `tags:("osmp")` and 41 match
    `AND NOT tags:("osmp")`. `NOT (("a") OR ("b" "c"))` works too, and a search may start with, or
    hold only, a `NOT` clause.
26. **`*` as the end of a date range fails silently, differently on each portal:**
    `modified:[X TO *]` returns every item on ArcGIS Online and none on Enterprise. Numbers work for
    open-ended ranges on both: `0` for the start, `253402300799000` (year 9999) for the end. Every
    item of 10 numeric ranges (5 per portal) was read, and all dates were in range.
    Both ends are included (2026-12-13: an item modified at `m` matches `[m TO m]` but not
    `[m+1 TO m+2]` or `[m-2 TO m-1]`, on both portals).
27. **A query with text alternatives, types, both date fields and both exclusions together works**
    on both portals, and every item returned had the right dates and type.
28. **Grouped `title:` clauses work** (2026-12-13, both city portals):
    `title:(("osmp" "trails") OR ("bike"))` gives the same totals as the spelled-out form, as do
    special characters and `"osmp"` in plain text with `title:(("trails"))`. `trails` finds 106 items
    in plain text and 52 by title on ArcGIS Online, 50 and 12 on Enterprise.
29. **Plain text searches `title`, `snippet`, `description`, `tags`, `type` and `typekeywords`**
    (2026-12-13; Esri's docs say "default fields" without listing them). For 8 words on both city
    portals, no item matched one of those fields without matching plain text. `accessinformation` and
    `categories` aren't searched; `owner` had no hits to judge by. So words like "map" and "service"
    match hundreds of items by type alone.
30. **Page starts can be computed, so pages can be fetched at the same time** (2026-12-13,
    `discover_search_paging.py`). Over 5 searches of 193 to 768 hits on three portals, `nextStart`
    was always `start + 100`, `total` never changed and no page before the last was short. All 25
    concurrent runs returned the same items in the same order as sequential paging.

## Decisions

All DECIDED 2026-12-12; amended 2026-12-13: S2, S5 and S6 add `title`; S2
and S14 add date strings; S2's argument order; S7 fetches pages concurrently; S1 adds
`to_frame()`; S11 adds `is_layer`; S15 added;
S9 and S13 moved to the geocode plan. S16 and S17 decided 2026-12-14.

| ID | Question | Decision |
|----|----------|----------|
| S1 | What does `search()` return? Revises the overview's "async iterator". | **`await search(...) -> SearchResult`**, a frozen dataclass with `items: tuple[ItemInfo, ...]` and `total: int`. An MCP tool answers once and wants "10 of 69"; an iterator has nowhere to put `total`, and `limit` covers stopping early. It also matches `query()` and `layers()`. **`to_frame()`** (user, 2026-12-13) gives one row per item and one column per `ItemInfo` field. |
| S2 | Signature? | **`search(text=None, *, title=None, tags=None, owner=None, types=None, exclude=None, exclude_tags=None, created_after=None, created_before=None, modified_after=None, modified_before=None, outside_org=False, limit=100)`.** `text`, `title`, `exclude`, `tags`, `exclude_tags`, `owner` and `types` are a `str` or a sequence of `str`; the four dates are a `'YYYY-MM-DD'` string, `date` or `datetime` (S14). **`title`** (user, 2026-12-13; reverses the original "no `title`") requires words in the title, with or without `text`. A keyword rather than a `titles_only` flag: it combines with `text`, narrows like the other keywords, and needs no rules about `exclude` or a missing `text`. Repeating the same words in `text` and `title` is the same as `title` alone (finding 21). No `exclude_title`. No raw `query` (S4). No sort, bbox or `start`. Any of these can be added as a keyword later. |
| S3 | Whose items by default? | **The portal's own org** (finding 3); `outside_org=True` searches everything the portal can see. Esri's Python API uses the same name and default. The default also leaves out items that other orgs shared with the caller; the docstring says so. If the portal reports no org id, raise `ConfigurationError` suggesting an org's portal URL or `outside_org=True`, rather than silently searching all of ArcGIS Online. |
| S4 | Raw Esri syntax, validated syntax, or keywords? | **Keywords only; callers never write Esri syntax** (user). `text` is plain words, each one quoted, so no input can break the search or add clauses to it (finding 18). The other keywords give people autocomplete and an MCP tool a schema, and a misspelled one is a `TypeError`. Exclusions, date ranges and `OR` between words have keywords of their own (user, 2026-12-12). Cost: no wildcards, which quoted words can't express, and no `OR` across fields. Considered and dropped: S12. |
| S5 | How are the clauses combined? | **All in `q`, joined by `AND`, each in parentheses** (findings 6, 7), never in `filter`. Different keywords narrow the search; several values in one keyword mean any of them. **`text`, `title` and `exclude` read a value the same way:** all its words, in any order, so `text=("bike lanes", "trails")` finds items with both "bike" and "lanes", or with "trails". An item matching any `exclude` or `exclude_tags` value is left out. |
| S6 | Which values are checked? | **None means unset; anything else must contain a letter or digit.** A blank or punctuation-only value, or an empty sequence, raises `InvalidParameterError` naming the argument, rather than silently searching more than the caller asked for. Punctuation-only words inside `text`, `title` and `exclude` are dropped (finding 19). No `Literal` for `types`: Esri has over 100 and adds more, so a misspelled type finds nothing. `outside_org=True` with nothing else to search for also raises. |
| S7 | Paging and `limit`? | **The first page's `total` says which pages are left; those are fetched concurrently** (user, 2026-12-13; was sequential) and kept in page order (finding 30). The client's `max_concurrent_requests` bounds them. Failures work as in `query()` (query-plan 8.1b): the first page to fail cancels the rest, and its own error is raised with its type and cause kept and a note naming the hits. No partial results. `limit` must be 1–10,000, else `InvalidParameterError`. `limit=None` reads every hit; if the first page's `total` is 10,000 or more, raise `TruncatedResponseError` right away, since the rest can't be read (finding 2). `SearchResult.total` documents the 10,000 ceiling. |
| S8 | What is public from `portals/self`? Revises "`self()`". | **`await portal.org_id() -> str \| None`**, over a cached private `_get_self()`, the way services read their metadata. No `self()` method and no model: only the org id and the geocoder list have a use. The hosted server root moves to 8.2, its only user, which needs a signed-in check anyway (finding 15). |
| S9 | What does `geocoders()` return? | **Moved to the geocode plan 2026-12-13** (user), as the proposal in its D26, along with 6.7. |
| S10 | What does `item_groups()` take? | **An item id, like `item()`.** An `ItemInfo` caller passes `info.id`. Same id check, through `BaseItemOperation` (S16). **`GroupInfo.caller_role`** (user, 2026-12-14): `"admin"`, `"member"` or `"other"`, the response list the group came in. |
| S11 | Search hits with a `/N` URL (finding 12)? | **No change to I8.** The caller uses `Layer.from_item(client, item)`, and `layer.service.layers()` lists the rest. **`ItemInfo.is_layer`** (user, 2026-12-13) tells the two apart without a request: True when `url` ends in `FeatureServer/N` or `MapServer/N`. A bool rather than a `layer_id`, since the caller never needs the number and layer 0 is falsy. False doesn't mean "service": web maps and files are False too. Live: 190 of 1,861 ArcGIS Online items and 2 of 771 on Enterprise. The smoke script covers this path. |
| S12 | A raw `query=` keyword for what S4 gives up? | **No** (user: the check feels like a workaround). Portals don't report syntax errors (finding 5), so checking it would take a local scan for unbalanced quotes and parentheses plus a second request, `(query) OR type:("Web Map")`, whenever a search found nothing (finding 22), and misspelled fields would still pass. The findings stay here in case someone needs raw syntax later; adding the keyword wouldn't break anything. |
| S13 | How does a caller tell two locators apart (S9)? | **Moved to the geocode plan 2026-12-13** (user), as the proposal in its D26, along with 6.7. |
| S14 | How do the date keywords work? | **`*_after` includes the date given; `*_before` doesn't**, so `modified_after=date(2025, 1, 1), modified_before=date(2026, 1, 1)` is the year 2025. Sent as epoch milliseconds with a number at both ends, never `*` (finding 26); "before" becomes the value minus 1 ms, since Esri's ranges include both ends (finding 26). A `date` or a `'YYYY-MM-DD'` string is midnight UTC, matching `ItemInfo`'s UTC dates. Strings (user, 2026-12-13) are there mainly for MCP tools, since JSON has no date type; the format check is the one `where=` uses for `DATE '...'` literals (`matches_literal_format`). Any other string raises `InvalidParameterError`, including one with a time: without a time zone it would work where the same `datetime` raises. A time with an offset could be accepted later. A `datetime` without a time zone raises `InvalidParameterError` rather than guessing, and so does an "after" that isn't earlier than its "before". |
| S15 | Where does the search code go? | **`operations/search/search.py`: `SearchOperation`** (user, 2026-12-13), one class per endpoint like the layer operations, built once in `Portal.__init__`. `Portal.search()` holds the typed signature and docstring, and passes a frozen `SearchQueryFilter` to `execute()`, as the `/query` operations take a `QueryFilter`; no `**kwargs` pass-through (user). `outside_org` is a filter field, so the filter also rejects an empty search outside the org. `_resolve_search_query()` gets the string from `SearchQueryFilter.build()` and adds the org limit: the org id needs a request, so it and its `ConfigurationError` stay in the operation (as `/query` does with layer metadata). `SearchQueryFilter` normalizes and checks its values in `__post_init__`, like `QueryFilter` (user), so `build()` only formats; it does no I/O and holds the clause builders as private methods, in `operations/search/_filter.py`. The operation sets an absolute `_endpoint`, which the client passes through (C2). `item()` and `org_id()` stay on `Portal`. |
| S16 | Where does the item code go? Amends S15, which kept `item()` on `Portal`. | **`operations/items.py`** (user, 2026-12-14): `ItemOperation` and `ItemGroupsOperation` over `BaseItemOperation`, which holds `_endpoint` and the id check. Two classes because every operation has one `execute()`. No filter class: the id is the only input to check. `ItemGroupsOperation.execute()` takes several ids and returns their groups in the same order, so the concurrent fetching is written once for `item_groups()`, `item()` and `search()`. The "first failure cancels the rest" part is `fetch_all_or_raise()` in `errors.py` (user), shared with `query()` chunks and search pages; reads only, since cancelling an edit can leave its outcome unknown. `org_id()` stays on `Portal`. |
| S17 | Groups together with items? | **Opt-in `fetch_groups=False` on `item()` and `search()`** (user, 2026-12-14), filling `ItemInfo.groups: tuple[GroupInfo, ...] \| None`: None means not fetched, `()` means none the caller can see. Not the default: Esri has no bulk endpoint, so it costs one request per item (100 items, anonymous: 0.34 s became 1.2 s on ArcGIS Online). `groups` counts in equality and is a `to_frame()` column. A failed lookup fails the whole call, as a failed page does. Named `fetch_groups`, not `include_groups` (user): next to the `exclude` filters, "include" reads as a filter. |
| S18 | Search by group? | **`search(group_ids=...)`** (user, 2026-12-14): a `str` or a sequence, any of them, as `group:("a" OR "b")`. A `SearchQueryFilter` field, so no extra requests. Ids, not titles, and named so it can't be mistaken for `ItemInfo.groups`. The org default (S3) still applies, so items other orgs put in the group need `outside_org=True` (80 of 96 in one city group); the docstring says so. Ids must be 32 lowercase hex characters, since Esri finds nothing, with no error, for an unknown, uppercase or shortened id. No `exclude_group_ids`. |

## 6.1 `Portal.org_id()` (S8)

- `_get_self()` GETs `{portal_url}/sharing/rest/portals/self` once and caches the JSON on the
  `Portal`; `org_id()` returns its `id`, or None when missing or empty.
- Tests: id present; id missing; a second call sends no request.

## 6.2 Search query builder (S4–S6, S14)

- `operations/search/_filter.py` (moved from `portal/` in 6.3, S15): `SearchQueryFilter(...).build() -> str` (was `build_search_query()`), taking `search()`'s arguments except
  `limit`. No I/O; returns `""` when every argument is None.
  `SearchOperation` adds the `orgid` clause, so bad arguments raise before `portals/self` is requested.

  | Argument | Clause |
  |---|---|
  | `text="OSMP trails?"` | `(("OSMP" "trails?"))` |
  | `text=("bike lanes", "trails")` | `(("bike" "lanes") OR ("trails"))` |
  | `title=("osmp trails", "bike")` | `title:(("osmp" "trails") OR ("bike"))` |
  | `exclude="draft"` | `NOT (("draft"))` |
  | `tags=("open space", "bike")` | `tags:("open space" OR "bike")` |
  | `exclude_tags="archive"` | `NOT tags:("archive")` |
  | `owner="jdoe"` | `owner:("jdoe")` |
  | `types="Map Service"` | `type:("Map Service")` |
  | `modified_after=date(2024, 1, 1)` | `modified:[1704067200000 TO 253402300799000]` |
  | `created_before=date(2026, 1, 1)` | `created:[0 TO 1767225599999]` |

- Private helpers: quote a value (escaping `\` and `"`); turn a text value into its quoted words,
  dropping the punctuation-only ones (shared by `text`, `title` and `exclude`); build a date clause from an
  after/before pair (shared by `created` and `modified`).
- Tests, text: one row per clause above; a `str` and a sequence; all arguments together; `text`,
  `title` and `exclude` with `"`, `\`, `AND`, `:`, `?` and `x") OR ("y`; a dropped `&&`; each argument blank,
  punctuation-only and an empty sequence, matching the argument's name in the message; all None →
  `""`.
- Tests, dates: after only, before only, both; a `'YYYY-MM-DD'` string (same clause as the `date`)
  and malformed strings (unpadded, not a real date, with a time); a `date`, a UTC `datetime` and one in another time
  zone; a `datetime` without a time zone, and after equal to or later than before, raise naming the
  argument.

## 6.3 `SearchResult` and `Portal.search()` (S1–S3, S7)

- `models/search_result.py`: frozen `SearchResult(items, total)`, exported from `models`. Entries go
  through `ItemInfo._from_esri` unchanged (finding 10).
- `operations/search/search.py`: `SearchOperation.execute()` checks `limit`, then
  `_resolve_search_query()` builds the query and adds `orgid` unless `outside_org`, then
  `_fetch_search_hits()` pages (S7, S15). `Portal.search()` forwards to it.
- The docstring defines `text` and `title` by where they look (finding 29):

  ```
  text: Words to find anywhere in an item: its title, summary, description, tags or type. Start
      here: title matches already rank near the top. Leave it out to search by the other
      arguments alone.
  title: Words that must be in the item's title. Use it instead of `text` to search only titles,
      or with `text` to require different words in each. Repeating the same words in both is the
      same as using `title` alone.
  ```

  and shows `search("trails")`, `search(title="trails")` and `search("osmp", title="trails")`.
- The docstring also says that all words in a `text` or `title` value must match, so a few keywords beat a sentence
  (finding 8); that `tags` matches words inside a tag (finding 20); and shows
  `types=("Feature Service", "Map Service")` for services.
- Tests, query: the `orgid` clause by default; `outside_org=True` sends no `portals/self` request;
  no org id raises; `outside_org=True` with nothing to search for raises; `limit` of 0 and 10,001
  raise with no request.
- Tests, paging: one page; several pages, kept in order when they arrive out of order; a failing
  page raises its own error, not an `ExceptionGroup`, with a note naming the hits; `limit` ending mid-page (`num` on the last request); no
  hits; `limit=None` with `total` 10,000.
- `scoped_client` answers every request with one body. `response_body` may now also be an async
  function of the request (`make_search_portal()` in `tests/helpers.py`): a list of bodies would
  depend on the order concurrent pages arrive in.

## 6.4 Fix: the `/N` error names `Layer.from_item()` (S11)

- `Service.from_item` on a layer item says "use FeatureLayer.from_item() or MapLayer.from_item()"
  (`services/base.py:102`), names that 9.2 deprecates. Say `Layer.from_item()` instead. Own
  `fix(services)` commit; update any test that matches the old text.

## 6.5 Smoke script

- `scripts/smoke_test_portal_search.py`: search → `Service.from_item` → `service.layers()` →
  `Layer.from_item(layer_name=)`, plus a `/N` hit opened with `Layer.from_item`. Anonymous against
  both city portals.
- The user runs it signed in with the default `www.arcgis.com` portal, to settle finding 4.
- **MVP ends here** (C13).

## 6.6 `operations/items.py` (S16), `GroupInfo` and `Portal.item_groups()` (S10), after the MVP

- First, as its own `refactor(portal)`: `item()` moves into `ItemOperation`, with no behavior change.
  Its URL, id and parsing tests move to `tests/operations/test_items.py`; `test_portal.py` keeps a
  forwarding test. Then `item_groups()` through `ItemGroupsOperation`:
- `item_groups(item_id) -> tuple[GroupInfo, ...]` from `content/items/{id}/groups`: `admin`,
  `member` and `other` merged in that order, since the split depends on the caller.
- `GroupInfo` (frozen): `id`, `title`, `owner`, `access`, `snippet` (None when unset), `tags`,
  `caller_role`.
- The docstring says a private item returns no groups rather than an error (phase-4 finding 12).
  An id that doesn't exist is a 400 `ServiceError`, as in `item()` (2026-12-14, anonymous, both
  city portals).
- `admin`, `member` and `other` entries all have the six keys (2026-12-14, signed-in runs by the
  user with `discover_groups.py`: every role on ArcGIS Online; `member` and `other` on Enterprise).
- Tests: the merge order; null `snippet` and `tags`; three empty lists → `()`; a bad id sends no
  request.

## 6.8 `fetch_groups=` on `item()` and `search()` (S17)

(6.7 moved to the geocode plan.)

- `ItemInfo.groups`, default None; `_from_esri` is unchanged and groups are attached with
  `dataclasses.replace`.
- `Portal.item()` and `Portal.search()` combine the two operations themselves (user, 2026-12-14);
  `ItemOperation` and `SearchOperation` know nothing about groups, and operations don't call each
  other.
- The docstrings give the cost: one request per item.

## 6.9 `search(group_ids=)` (S18)

- `SearchQueryFilter.group_ids`, with its own clause. The 32-character id check is
  `Portal._validate_id()` (user), which `BaseItemOperation` and `SearchOperation.execute()` reach
  through their portal; the filter has no portal, so it doesn't check the format.
- Checked 2026-12-14, anonymous, ArcGIS Online: 174 and 96 items in two groups, 252 in either, 18
  in both.

## Not in this phase

- `Portal.geocoders()` and `BaseService.name` (was 6.7): geocode plan, Phase 6b and D26.
- Raw Esri search syntax (S12), wildcards (S4), `exclude_title` (S2), sorting, bbox, `start`, facet counts, group and user search.
- Trimming descriptions (finding 14): MCP formatting belongs in the tool (phase-5 D8).
- Top-level export of `Portal` (today only `archibald.portal`): 9.1.
