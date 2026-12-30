# Geocode Phase 8 (release 1.7.0): detailed plan

> **For future chats:** this is the detail for Phase 8 only. Decisions with D-numbers, the bullet checkboxes and the
> progress log are in `.claude/plans/geocode-plan.md`.

## Context

Branch `feat/1.7-docs`, off `feat/1.7`. The geocoding code is finished. This phase makes it public, documents it, tests it end
to end and releases it.

Each bullet goes write → review → commit when told. Only 8.7 has tests.

## Findings (2026-12-29)

- Nothing from geocoding is exported from `archibald`, `archibald.models` or `archibald.services` yet.
- Nothing changed for `Layer` users since 1.6.0. The shared code that moved behaves the same; one `time_zone()` error message is
  worded slightly differently. So the changelog has only `Added`.
- `server.service()` refuses a GeocodeServer. A locator found with `server.walk()` opens with
  `GeocodeService.from_url(client, info.url)`.
- The README's Roadmap has one entry, geocoding.
- The guide is one page of about 1,170 lines. Querying is 321, Editing 229 and Attachments 228. Two headings appear twice, so one
  link has to be `#checking-for-failures_1`.
- Published text links to 16 headings in the guide: the changelog, the README on PyPI and the GitHub release notes. The last two
  can't be changed.
- The `mkdocs-redirects` plugin sends an old page to one new page. It can't send each heading to a different page.
- `mkdocs build --strict` passes today. It doesn't fail on a link to a missing heading unless `validation.links.anchors` is
  `warn`, and it never sees the changelog's links.
- The version comes from the git tag, so there is no number to change in `pyproject.toml`.
- The Publish workflow stops if the tag isn't on `main`, or if the changelog has no section for it.
- The docs site updates when `main` is pushed, which is before the package is on PyPI.

## Decisions

Accepted by the user 2026-12-29, who changed S3 and S5 and asked for S8.

| ID | Decision | Alternative |
|---|---|---|
| **S1** | Export everything a public method takes or returns, from `archibald` and from `models` or `services`. The list is under 8.1. | Export only `GeocodeService` and the results |
| S2 | `LocatedItem` stays private. No method returns one; it is only the base of the three item classes, whose API entries show its members. | Export it |
| **S3** | A Geocoding page between Editing and Attachments (user). | After Attachments |
| **S4** | The README loses its Roadmap section and gains a short geocoding example. | Keep the section with new entries |
| **S5** | No prices in the guide. It says that World can cost credits and links to Esri's page on them (user). | Esri's prices, which would go out of date |
| S6 | On storing batch results from World, the guide quotes Esri's batch page (addresses "that can be saved for future use"), says that the terms aren't spelled out, and tells the reader to check with Esri. | Wait for Esri's answer (O6) |
| S7 | The smoke test turns the credits warning into an error, so it can't spend credits whatever URL it is given. | Refuse World's URL |
| **S8** | Split the usage guide into one page per section, before the Geocoding page is written. See 8.3. | Leave it as one page, and split it in a later release |

## 8.1 Exports

| From | Names |
|---|---|
| `archibald.services` | `GeocodeService` |
| `archibald.exceptions` | `AddressNotFoundError`, `CapabilityError`, `ScreenedAddressError`, `ServiceCapabilityError` |
| `archibald.models`: results | `CandidatesResult`, `GeocodeResult`, `LocatorsResult`, `ReverseGeocodeResult`, `SuggestResult` |
| `archibald.models`: items | `AddressCandidate`, `GeocodeResultItem`, `LocatorInfo`, `ReverseGeocodeItem`, `Suggestion` |
| `archibald.models`: other | `GeocodeCapabilities`, `GeocodeStatus`, `LocationType`, `LocatorFeatureType`, `PreferredLabel`, `ReverseGeocodeStatus`, `ScreenRule` |

All of them are also exported from `archibald`.

## 8.2 API pages

- `services.md`: `GeocodeService` under its own heading after Layers, with inherited members, as `Service` has.
- `models.md`: the new models, after the query and edit ones.
- `exceptions.md`: the four exceptions, in the tree and the reference. `LayerCapabilityError` and `ServiceCapabilityError` go under
  `CapabilityError`, `ScreenedAddressError` under `InvalidParameterError`, and `AddressNotFoundError` under `ServiceError`.

## 8.3 Split the usage guide

Text is moved, not rewritten, so the review is of the layout.

| Page | From |
|---|---|
| `usage/index.md` | Introduction, and a list of the pages. Its address stays `/usage/`. |
| `usage/client.md` | Authentication, Client |
| `usage/finding-services.md` | Finding services |
| `usage/services-and-layers.md` | Services and layers |
| `usage/querying.md` | Querying |
| `usage/editing.md` | Editing |
| `usage/attachments.md` | Attachments |
| `usage/errors.md` | Error handling |

- **Old links keep working:** a short script on `usage/index.md` sends each of the 16 published headings to its new page.
  Without JavaScript, the reader lands on the list of pages.
- Links in the docs, README and changelog are changed to the new addresses.
- `mkdocs.yml`: the pages in the nav, and `validation.links.anchors: warn`, so the strict build fails on a missing heading.

**Done when** the strict build passes, no line of the guide is lost, and all 16 old links land on the right heading in a browser.

## 8.4 Geocoding in the guide

"Finding services" gains `portal.geocoders()`, and how to open a locator from it, from a URL, from an item or from `walk()`.

The Geocoding page, in order:

1. **Opening a locator**, and what it offers: `geocode_capabilities()`, `address_fields()`, `candidate_fields()`, `categories()`.
2. **Suggestions**: `suggest()`, then `find_candidates()` with the `magic_key`.
3. **One address**: `find_candidates()`, `min_score`, `filter()` and the frames.
4. **Many addresses**: `geocode()` from a list, a Series and a DataFrame; `field_map`; `dedupe`; batches; and a table of what each
   status means.
5. **Screening**: the four rules, what each one lets through, and why only `empty` is on.
6. **Reverse geocoding**: input and `in_sr`, `feature_types`, and that each point is a request.
7. **When geocoding fails**: `geocode()` and `reverse_geocode()` don't raise, so check `has_failures`.
8. **Querying around a result**: `layer.query(geometry=item.to_shapely(), in_sr=item.crs)`.
9. **Option values**: what each fixed name means (user).
10. **Esri's World geocoder**, naming World in every rule (user): everything listed at the end of `phase-7-world.md`, with a link for the prices (S5).

"Client errors" gains `ScreenedAddressError`. Every example is run against the City locator before review, except World's.

## 8.5 README and `docs/index.md`

The README gets a geocoding example under Services, and no Roadmap (S4). `AddressNotFoundError` isn't in its
exceptions table: `reverse_geocode()` turns it into `unmatched`, so callers never see it. The index
gets a link to the new page.

## 8.6 Changelog

Under `Added`, one sentence each with a link to the guide:
- `GeocodeService`, with `suggest()`, `find_candidates()`, `geocode()` and `reverse_geocode()`.
- `Portal.geocoders()`.
- World: `for_storage`, and the warning that a lookup may cost credits.

## 8.7 Smoke and integration tests

- `scripts/smoke_test_geocode.py`: read-only, on the City locator unless given `--url`. Suggest → candidates by `magic_key`; a batch
  with a repeat, a blank and a nonsense address; a reverse lookup of a match, and one in open water.
- `tests/integration/test_geocode_service.py`: a real `Client` with mocked HTTP. Only what the unit tests can't show, because they
  mock the client:
  - a reverse miss arrives as a 400 and comes back `unmatched`;
  - a server that wants a token (499) gives `failed` rows, not an exception;
  - a matched item's location is sent correctly by `layer.query()`.

## 8.8 Release pass

- The full suite with `--trio`, `mkdocs build --strict`, and `ruff`.
- A check that every guide link in the changelog, README and docs points at a heading that exists.
- The smoke test on City. A read-through of the new changelog entries.

## 8.9 `chore(release)`

`CHANGELOG.md` only: `[1.7.0]` with the date, keeping the summary sentence written in 8.6, an empty `[Unreleased]`, and the two compare links.

## 8.10 Merge and 8.11 tag

Each step waits for a yes that names it:
1. Merge `feat/1.7-docs` into `feat/1.7`, and that into `next-minor`, both `--no-ff`.
2. Push `next-minor`, and open the PR to `main`.
3. The user merges the PR. The docs site updates then, so tag soon after.
4. Tag `v1.7.0` on the merge commit and push the tag, which publishes to PyPI.
5. Check the Publish workflow, the PyPI page and the GitHub release. Mark the plan done.

## Out of scope

- Anything new in the geocoding code. A bug found while writing the guide gets its own fix, with a test.
- The rest of World's options, and API keys (Phase 7).
