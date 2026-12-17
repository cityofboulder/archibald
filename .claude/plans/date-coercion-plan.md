# Plan (draft): rebuild the temporal `to_esri` coercers

> **Status: draft, 2026-12-16.** Decisions 1–9 accepted 2026-12-16, with decision 1's new default in 2.0
> (§ Versioning); decisions 10–11 accepted 2026-12-16. Written while coding upsert Phase 1 bullet 1.2, after that work kept turning up Date
> coercion bugs. The upsert plan (`upsert-sync-perf-plan.md`) is paused at 1.2.
>
> **Branch:** `feat/date-coercion`, cut from trunk `feat/upsert-sync-perf`, then rebased onto `18621db` (the typed
> truncation helper and the upsert phase docs from `feat/upsert-key-lookup`), stopping short of the 1.1 `warn`
> commits: decision 5 replaces that flag, so they would only be undone. The working-tree 1.2 coercers were
> stashed and reshaped in Phase 2 (2.1); the stash and the old `feat/upsert-key-lookup` were deleted 2026-12-16.

## Context

`_coerce_datetime` (`serializers/_coercions.py`) turns a column bound for an `esriFieldTypeDate` field into epoch
ms for `applyEdits`. Upsert Phase 1 gives it a second job: canonical keys, where a key from the caller's frame and
one from the layer must be equal whenever they name the same instant. Bullet 1.2 adds coercers for `DateOnly`,
`TimeOnly` and `TimestampOffset` (in the working tree, uncommitted), built on a shared vectorized core
(`_split_wall_offset`: wall-clock time + UTC offset) that `_coerce_datetime` doesn't use.

### Facts

- **Wire (discovery F5 and the round trip, `discovery/upsert-sync-perf/README.md`):** `Date` accepts epoch ms and
  ISO `…Z`, returns UTC epoch ms. The three new types accept and return the ISO strings the new coercers send;
  all 15 round-trip cases through `Layer.append` were stored exactly as sent (2026-12-16).
- **Reads:** `to_frame()` gives Date as epoch ms (int, or float with nulls; a single raw row also came back
  float); `to_frame(parse_dtypes=True)` gives `datetime64[ms, UTC]`.
- **Literals** on Date are read in the layer's declared zone (F1, F7); upsert 1.4 renders them in
  `Layer.time_zone()`.
- **Speed** (200k rows): the current `_coerce_datetime` takes 0.02 s on a tz-aware column. The new coercers take
  0.3–0.6 s on tz-aware columns and 1.2–2.5 s on strings or Python objects, where pandas runs regex string
  methods per element. pyarrow makes those 1.3–1.6× faster and is used automatically when installed.

### How `_coerce_datetime` works today

1. **Classify:** an all-number column is epoch ms; in any other column, numbers are unparseable.
2. **Parse** with one `pd.to_datetime(errors="coerce")` call; pandas infers one format from the first value.
3. **Zone:** aware → UTC; naive → assumed UTC, with a warning.
4. **Truncate** to ms. 5. **Encode** as int in an object Series, `None` for nulls.
6. **Warn**, gated by `warn` (upsert 1.1), at a hard-coded `stacklevel=5`.

### Defects (reproduced 2026-12-16)

| # | Input | Result | Kind |
|---|---|---|---|
| A | ISO strings with different offsets (any DST zone across the year) | `ValueError: Mixed timezones detected` | crash |
| B | aware objects in different zones | later zones → null, "could not be parsed" | valid data lost |
| C | naive and aware objects mixed | the aware one → null | valid data lost |
| D | `["2024-03-05", "03/06/2024"]`, and reversed | the second one → null | depends on row order |
| E | `"05/03/2024"` | May 3 (month first), no warning about it | silent guess |
| F | `1709671530` (epoch **seconds**) | 1970-01-20, no warning | silent wrong value |
| G | `"1709671530000"` (epoch ms as text) | null + warning | |
| H | `date(2024, 3, 5)` | midnight UTC = Mar 4 17:00 in Denver | naive policy |
| I | naive datetimes generally | assumed UTC, whatever the layer declares | naive policy |

Structural:
- **Parsing and policy are fused.** The write wants lenient + warn; upsert 1.3 wants strict + raise. Today that's
  a `warn` flag, and 1.3 has to re-derive afterwards which `None`s were failures and which conversions were lossy.
- **`stacklevel` depends on call depth**, which differs between `serialize_features` and `_resolve_keys`.
- **Date doesn't share the temporal core** the three new types use.
- D and E are the column-wide form of the guessing rejected for `format="mixed"`; I contradicts 1.4's literals,
  which treat the declared zone as the meaning of a wall-clock time.

### Unknowns (discovery, not opinion)

Phase 0 results are in `discovery/date-coercion/README.md` (F8–F11), from `probe_declared_zone.py` on the City's
Enterprise 11.5 dev layer `IT/GoGovRequestsDev/FeatureServer/0`, republished as `America/Denver` (2026-12-16).

- **U1. Resolved (F8): epoch ms are read as UTC** on a layer declared `America/Denver`, in both DST seasons, by raw
  `applyEdits` and by `Layer.append`. Today's writes of aware values are right; the declared zone only affects
  literals (F1 confirmed there for written rows).
- **U2. Resolved (F9): Enterprise 11.5 rejects every ISO string for Date** (`…Z`, offset and naive alike: "Setting
  of value for CLOSEDT failed."); AGOL accepts `…Z`. Epoch ms is the only portable wire form, so Date strings must
  keep being converted, never passed through.
- **U3. Open, low priority.** What Esri's own clients do with naive datetimes. Decision 1 no longer waits on it.

### Found in Phase 0 (outside the coercer, but they change what it must guarantee)

| # | Finding | Effect |
|---|---|---|
| J | **F10:** the Enterprise layer stored whole seconds (`.250` → `.000`); AGOL keeps ms. Field JSON is the same either way (`length: 8`, no precision property). | Writes lose ms silently on such layers (server side, nothing to fix). **Upsert keys with ms never match** after their first write: the incoming `…250` vs stored `…000` → an add on every run. Decision 10. |
| K | **F11:** `editFieldsInfo.dateFieldsTimeReference` is `UTC` while the layer declares `America/Denver`. | Editor-tracking fields (`created_date`, `last_edited_date`) take UTC literals; other Date fields take Denver ones. Upsert 1.4 assumes one zone per layer: wrong for a tracking-field key (allowed by D8) and for `Layer.time_zone()`'s docstring. Decision 11. |

## Decisions (accepted 2026-12-16)

1. **Naive Date values.**
   - Options: (a) UTC, today; (b) the layer's declared zone (`Layer.time_zone()`), UTC when it's `None`;
     (c) reject.
   - **Recommend (b), only if U1 shows epoch ms are read as UTC.** Naive values in City data (CSV, SQL Server
     `datetime` via pyodbc) almost always mean local wall-clock time. It agrees with 1.4's literals and with how
     Esri clients show the field. It changes nothing on null/UTC layers (220 of 229 scanned). Keep a warning
     that names the zone used. Costs: a behaviour change on non-UTC layers (CHANGELOG `### Changed`), and the
     zone has to reach the coercer (`serialize_features` and `enforce_types` take it; `apply_edits` reads it
     from the cached layer metadata). Reject (c) breaks every naive caller.
2. **Date strings.**
   - Options: (a) column-inferred format, today (D, E); (b) ISO only, like the new types; (c) ISO plus a
     caller-supplied format.
   - **Recommend ISO first, with today's inference as a deprecated fallback in 1.x** (`DeprecationWarning` naming
     the values) **and ISO only in 2.0.** That fixes D now (ISO values never depend on a non-ISO neighbour), keeps
     E only on the deprecated path, and doesn't null values that parse today. (c) adds API for what
     `pd.to_datetime(format=...)` already does: callers standardize.
   - Strings are always converted to epoch ms, never sent as text: Enterprise rejects ISO Date strings (F9).
3. **`date` objects in a Date field:** follow decision 1 (midnight in the same zone as naive values).
4. **Numbers in a Date field:** epoch ms only, as today. No seconds heuristic: a warning keyed on magnitude
   guesses, and pre-1973 dates are legitimate. Document it. Numeric strings stay unparseable.
5. **Shape: parse returns values plus per-row issues; callers decide.**
   - Each `to_esri` coercer returns the converted Series and issue masks (unparseable, lossy, assumed zone).
     `enforce_types` (the write) turns them into warnings in one place, at one fixed `stacklevel`;
     `_resolve_keys` (upsert 1.3) raises on them.
   - **Recommend yes, for all `to_esri` coercers.** It's the "resolve, don't split" rule: 1.3's null,
     unconvertible, fractional-integer (D9) and over-length (D10) checks become reads of what the coercer
     already knows. It supersedes the 1.1 `warn` flag (committed on `feat/upsert-key-lookup`, unreleased).
6. **Shared temporal core.** Date joins `_split_wall_offset`: instant = wall − offset, plus the naive rule
   (decision 1), the epoch-ms number path and the deprecated fallback (decision 2). Fixes A, B, C by construction.
   Keep a fast path for datetime64 columns so the common case stays near today's 0.02 s.
7. **Naive TimestampOffset values:** null + warning, as coded. The server would store them as `+00:00`, recording
   an offset the caller never gave. Not decision 1's rule: the docs say the declared zone doesn't apply to this
   type.
8. **Sub-millisecond digits:** truncated, as today and as numpy casts. Document it.
9. **pyarrow:** not a dependency. It doesn't shorten the code (Arrow's ISO cast fails a whole array on one bad
   value, rejects `"… 13:45:30 -07:00"`, which the server accepts, and drops the offset TimestampOffset needs),
   and it switches pandas' default string storage for every frame in the caller's program.

### Added after Phase 0 (accepted 2026-12-16)

10. **Date keys compare at whole seconds (J).**
    - Options: (a) whole seconds on both sides, always; (b) per-layer precision, which the metadata doesn't expose
      (F10), so it would need a probe write: no; (c) tolerance matching (±1 s), which pandas can't do as an equality
      join and which can pair a row with the wrong feature.
    - **Recommend (a).** Truncate canonical Date keys to seconds in `_canonical_keys` (upsert 1.3, beside D2/D3),
      and render every Date key's literal as `BETWEEN '…:30' AND '…:31'`: a layer that keeps ms (AGOL) may hold
      `:30.250` for canonical `:30`, and the invariant needs that row returned (the extra `:31.000` rows are
      harmless). This replaces the fractional-only ±1 s rule (upsert D5). Two
      incoming keys that differ only in ms then collide and raise as duplicates (1.3's existing rule): loud, and
      rare for real keys. Writes still send ms; AGOL keeps them.
11. **Time reference per field, not per layer (K).**
    - Editor-tracking Date fields use `editFieldsInfo.dateFieldsTimeReference` when present, else the layer's.
    - **Recommend** the zone resolution take a field name: `Layer.time_zone(field: str | None = None)`, where `None`
      gives the layer's declared zone and a tracking field gives `editFieldsInfo`'s. Upsert 1.4 renders each
      key field's literals in its own zone. This is upsert-plan scope (1.4), recorded here because Phase 0 found it.

## Phases (sketch)

Bullets get the usual code → review → tests → commit cycle once the decisions are settled.

- [x] **Phase 0: discovery.** U1 and U2 resolved (F8, F9); J and K found (F10, F11). U3 left open.
- **Phase 1: coercion shape (decision 5).** Details: `date-coercion/phase-1-shape.md` (decisions C1–C7). No
  behaviour change in what's sent; the `warn` flag is never merged.
  - [x] 1.1 `CoercionIssue` (field, kind, mask) in `_coercions.py`; coercers return `(values, issues)`; `enforce_types` formats and warns
  - [x] 1.2 Docstring pass: `serialize_features`, `Layer.apply_edits` `Warns:`
  - [x] 1.3 CHANGELOG: no entry (confirmed 2026-12-16: private shape, unchanged values, wording-only warning change)
- **Phase 2: temporal core.** Details: `date-coercion/phase-2-temporal-core.md` (decisions T1–T7, accepted 2026-12-16).
  Naive rule unchanged in 1.x; the zone-naming naive warning moves to upsert 1.4 (T4).
  - [x] 2.1 Temporal core from the stash; DateOnly, TimeOnly, TimestampOffset coercers on the issue shape
  - [x] 2.2 Date on the core: ISO first, A–D fixed, `datetime64` and number paths unchanged
  - [x] 2.3 Non-ISO fallback: `non_iso` kind, warned as `FutureWarning` (T3)
  - [x] 2.4 Docstring pass: `serialize_features` conversions, write-path `Warns:`
- **Phase 3: docs and CHANGELOG.** Details: `date-coercion/phase-3-docs-changelog.md` (decisions P1–P6, for review).
  - [x] 3.1 User guide: `#### Date and time fields`
  - [x] 3.2 CHANGELOG: `### Added`, `### Deprecated`, `### Fixed`
  Scope: `docs/usage.md` § What happens automatically: accepted forms per type, naive
  rule, epoch-ms numbers, truncation. CHANGELOG `### Added` (DateOnly, TimeOnly,
  TimestampOffset writes), `### Fixed` (A–D), `### Deprecated` (non-ISO Date strings). No `### Changed`: the naive rule changes in 2.0.
- Then upsert Phase 1 resumes at 1.3, with `_resolve_keys` reading issues instead of re-deriving them.

## Versioning

Measured against the versioning policy (`docs/deprecation-policy` branch: "code that works on one 1.x release keeps
working on later ones, apart from bug fixes") and `docs/usage.md` § What happens automatically, which documents
"`datetime64` (tz-aware or naive) → integer milliseconds since UTC epoch".

| Change | Kind | Release |
|---|---|---|
| A crash, B and C lost values, D row-order nulls | fixes: wrong results for valid input | 1.6.0 `### Fixed` |
| Decision 2 ISO first | fix (D) | 1.6.0 `### Fixed` |
| Decision 2 non-ISO fallback warns | deprecation; string parsing isn't documented, but it works today | 1.6.0 `### Deprecated`, removed in 2.0 |
| Decision 1 naive → declared zone | **changes a documented default**; same input, different instant, no error | 2.0 (settled 2026-12-16) |
| Decision 5 shape, 6 core | internal | 1.6.0, no entry |

Decision 1 is not a fix under the policy: naive → UTC is documented and announced by a warning on every write, and
a caller whose naive values really are UTC (`tz_localize(None)`, `datetime.utcnow()`) would be shifted 6–7 h
silently. Proposal: in 1.x keep UTC, and make the warning name the layer's zone when it isn't UTC ("this layer
stores dates in America/Denver; naive values are sent as UTC"); switch the default in 2.0, listed in the
migration guide as a new default. Settled 2026-12-16: 1.x keeps UTC with the zone-naming warning, 2.0 switches.

Timing: the policy removes nothing until it has warned for at least 6 months, so 2.0 drops the non-ISO fallback
only if it ships 6+ months after 1.6.0; otherwise the removal waits for the next major. Both 2.0 items (fallback
removal, naive default) go on the 2.0 checklist issue draft, which the user edits and posts.

The exception considered here (epoch ms read in the declared zone, making
today's aware writes wrong) is ruled out by F8.

## Open questions

- **Caller-attributed warnings (deferred from Phase 1, C6).** Every write warning points at
  `serializers/_features.py:141`, and the other package `UserWarning`s use fixed `stacklevel`s that
  miss the caller at some depths. Fix all of them in one change with `skip_file_prefixes`, after
  deciding how `_coercions` reaches the helper (the `models` ↔ `_coercions` import cycle blocks
  `_deprecations`). Not scheduled.

- **Merging back.** When this lands on the trunk, upsert Phase 1 recuts `feat/upsert-key-lookup` from it. The old
  branch was deleted 2026-12-16: its only unmerged commits were the superseded 1.1 flag (`389f61d`, `dd6f48e`,
  `26f0aec`); `18621db` and `71d9815` are already on this branch.

## Progress log

- 2026-12-16: draft written. Defects A–I reproduced; round-trip probe confirms the new types' wire formats through
  `Layer.append`; pyarrow measured and set aside.
- 2026-12-16: recommendations accepted; branch cut from the trunk; versioning analysis added (decision 1 proposed for 2.0).
- 2026-12-16: Phase 0 on `IT/GoGovRequestsDev` (America/Denver): epoch ms read as UTC (U1), ISO Date strings rejected by Enterprise (U2); found whole-second storage (J, decision 10) and UTC editor-tracking fields (K, decision 11). Rows deleted.
- 2026-12-16: decisions 1 (2.0) and 2 (ISO first in 1.6.0, fallback removed in 2.0) settled.
- 2026-12-16: decisions 10 (Date keys at whole seconds, BETWEEN literals) and 11 (per-field time zone) accepted; both land in upsert 1.3/1.4.
- 2026-12-16: branch rebased onto `18621db`. Phase 1 planned in `date-coercion/phase-1-shape.md`, rev 2 in the
  query/geocode format: issue type kept in `_coercions` (the `models` ↔ `_coercions` import cycle rules out
  `models/`), caller-attributed warnings deferred to a package-wide change.
- 2026-12-16: Phase 1 bullet 1.1 committed: coercers return `(values, issues)`; `enforce_types` warns via `_issue_message`.
- 2026-12-16: 1.2 committed: write-path `Warns:` sections name the value warnings.
- 2026-12-16: Phase 1 done (1.1–1.3). No CHANGELOG entry. Next: Phase 2 (temporal core).
- 2026-12-16: Phase 2 planned in `date-coercion/phase-2-temporal-core.md` (rev 1, T1–T7 for review). A–H
  re-reproduced after Phase 1.
- 2026-12-16: Phase 2 decisions T1–T7 accepted (T3: `FutureWarning`); ISO patterns local to `_split_wall_offset`;
  Phase 3's `### Changed` entry dropped.
- 2026-12-16: T5 amended before 2.1's code: parse/render helpers in a new `serializers/_temporal.py`, coercers stay
  in `_coercions.py` (a class was considered and set aside); 2.2 splits `_coerce_datetime` into per-path helpers.
- 2026-12-16: 2.1 committed: DateOnly, TimeOnly and TimestampOffset coercers on the issue shape, routed by
  `PANDAS_TO_ESRI`; parametrize cases inline at the tests.
- 2026-12-16: 2.2 committed: Date's object and string columns on `_split_wall_offset` (A–D fixed); per-path
  helpers in `_temporal.py`; `np.datetime64` in object columns accepted by all four temporal types. Routing Date
  through `_coerce_temporal` considered and set aside (masks keyed by issue kind would break T5). Next: 2.3.
- 2026-12-16: 2.3 committed (`a8e8e02`, `c347c53`): non-ISO strings parsed by the fallback in `utc_from_objects`
  (`_guess_utc`), reported as `non_iso` and warned as `FutureWarning`; pandas' "Could not infer format" warning
  hidden (review, 2026-12-16). Next: 2.4.
- 2026-12-16: 2.4 committed: `serialize_features` lists the conversions per temporal field type; the three
  write-path `Warns:` sections name the `FutureWarning`. Phase 2 done. Next: Phase 3 (docs and CHANGELOG).
- 2026-12-17: 3.1 committed (`a34b4c5`): `#### Date and time fields` in docs/usage.md; step 2 links to it;
  `mkdocs build --strict` passes. Next: 3.2 (CHANGELOG).
- 2026-12-17: 3.2 committed (`1f9b4b8`): DateOnly, TimeOnly and TimestampOffset writes moved from Fixed to
  `### Added` (P6 rev 2, user). Phase 3 done. Next: upsert Phase 1 resumes at 1.3 on the trunk.
