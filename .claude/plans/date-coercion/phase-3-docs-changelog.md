# Date coercion Phase 3 (docs and CHANGELOG): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 3 only. The overview, the decision log
> (decisions 1–11) and the progress log are in `.claude/plans/date-coercion-plan.md`. Resume at the
> first bullet below that isn't checked in the overview's § Phases.

## Context

Phases 1 and 2 changed what the write path does with temporal values; nothing user-facing describes
it yet. Phase 3 writes the user guide section and the CHANGELOG entries for 1.6.0.

Who reads it:
- callers writing frames with Date, DateOnly, TimeOnly or TimestampOffset columns (`append`,
  `apply_edits`, `upsert`, `sync`), mostly City scripts reading CSVs and SQL Server;
- callers who will see the new `FutureWarning` and need to know what to change.

- **Branch:** `feat/date-coercion`, as Phases 1–2.
- **Files:** `docs/usage.md` and `CHANGELOG.md` only. No code, no tests.
- **CHANGELOG rule** (memory: changelog density): entries say what changed and who it affects, with a
  docs link; the detail goes in `docs/usage.md`, written first.

Lifecycle per bullet: write → review → commit when told (`docs(usage): ...`, then
`docs(changelog): ...`).

## Decisions (for review)

- **P1: a new `#### Date and time fields` subsection under `### What happens automatically`.**
  - Today the section's step 2 has one temporal bullet: "`datetime64` (tz-aware or naive) →
    integer milliseconds since UTC epoch". It's wrong by omission now (four types, objects, strings,
    numbers) and the full rules don't fit in a list item.
  - Options: (a) a subsection after the numbered list, with step 2's bullet replaced by a link to
    it; (b) expand the bullets in place; (c) a new `###` section under `## Editing`.
  - **Recommend (a).** It gives the CHANGELOG one anchor (`#date-and-time-fields`), keeps step 2 a
    scannable list, and matches the guide's `####` subsections under Querying (`#### Converting
    results`, `#### Coded-value domain translation`). (c) would separate the rules from the
    pipeline they belong to.
- **P2: document today's naive rule only; the 2.0 default isn't announced in Phase 3.**
  - Decision 1 settled: 1.x reads naive Date values as UTC, and 2.0 will use the layer's zone.
  - Options: (a) document UTC only; (b) add "2.0 will read them in the layer's time zone".
  - **Recommend (a).** The announcement belongs with the zone-naming warning and
    `Layer.time_zone(field)` (upsert 1.4, T4), which give callers the zone the sentence talks about.
    The guide's advice ("localize them first") is right under either default. The 2.0 migration
    guide lists the change (P5).
- **P3: mention whole-second storage on some Enterprise layers (F10), in one sentence.**
  - The changelog rule allows server quirks that change results. This one does: milliseconds sent
    are silently dropped. It isn't the coercer's doing, but a caller checking round trips will find
    it.
  - Options: (a) one sentence under Precision; (b) leave it out.
  - **Recommend (a).** Upsert's whole-second key matching (decision 10) is documented by upsert,
    not here.
- **P4: the `FutureWarning` and the deprecation policy.**
  - `docs/deprecation-policy` (unmerged) says a deprecated feature "raises a `DeprecationWarning`".
    T3 chose `FutureWarning` for this one, because a `DeprecationWarning` from inside archibald is
    hidden by default.
  - Options: (a) amend the policy branch separately: deprecations of how values are handled warn
    with `FutureWarning`, shown by default; (b) say so in this phase's usage text only; (c) leave
    the mismatch.
  - **Recommend (a), outside this phase.** The policy text isn't on this branch; editing it here
    would conflict when both land. The CHANGELOG entry names `FutureWarning` explicitly, so
    nothing here is wrong in the meantime. Added to § Follow-ups.
- **P5: the 2.0 checklist draft gets two items, written by the user.**
  - The draft (memory: 2.0 plan) has neither. Proposed lines:
    - `[ ] Date strings that aren't ISO 8601: stop converting them (remove the fallback in
      serializers/_temporal.py's _guess_utc and the non_iso kind). Only if 2.0 ships 6+ months
      after 1.6.0; otherwise the next major.`
    - `[ ] Naive Date values: read them in the field's declared time zone instead of UTC
      (date-coercion decision 1). Migration guide: a new default, no warning can cover it.`
  - **Recommend** the user adds them; I don't edit the draft.
- **P6: CHANGELOG sections are `### Added` (DateOnly, TimeOnly, TimestampOffset writes), `### Deprecated`
  (non-ISO Date strings) and `### Fixed` (Date A–D).** No `### Changed` (the naive rule changes in 2.0).
  Phase 1's shape change has no entry (1.3). Rev 2 (user, 2026-12-17): the three field types are
  new support, not a fix; rev 1 had them under Fixed.

## Current state (`feat/date-coercion` @ `ef022de`)

- `CHANGELOG.md`: `## [Unreleased]` is empty here, on the trunk `feat/upsert-sync-perf` and on
  `next-minor` (checked 2026-12-16). The upsert entries come later, on the trunk.
- `docs/usage.md` line 655: the one temporal bullet in § What happens automatically. Line 516
  (`parse_dtypes`, "unix ms timestamps") is about reads and stays.
- `uv run mkdocs build --strict` passes (checked 2026-12-16, into the scratchpad).

## 3.1 User guide: Date and time fields

**`docs/usage.md`**
- Step 2's `datetime64` bullet becomes: "Date and time fields → see [Date and time
  fields](#date-and-time-fields)".
- New subsection after the numbered list, before `### Append`. Draft:

```markdown
#### Date and time fields

Each value in a date or time column is converted on its own, so one column can mix datetimes,
dates and strings, and values with different UTC offsets.

| Field type | Accepts | Sends |
|---|---|---|
| Date | datetimes (`datetime64` columns, `datetime`, `Timestamp`), `date`, ISO 8601 strings, epoch milliseconds | integer milliseconds since the UTC epoch |
| DateOnly | `date`, datetimes (their own local date), ISO date or datetime strings | `"2024-03-05"` |
| TimeOnly | `time`, datetimes (converted to UTC if they have an offset), `"HH:MM[:SS[.fff]]"`, ISO datetime strings | `"10:30:00"`, plus `.fff` when there are milliseconds |
| TimestampOffset | tz-aware datetimes, ISO strings with an offset or `Z` | `"2024-03-05T10:00:30-07:00"`, with the value's own offset |

- **Values without a time zone** in a Date field are read as UTC, with a warning. If they're local
  times, localize them first: `df["closed"] = df["closed"].dt.tz_localize("America/Denver")`. A
  `date` is midnight UTC. In a TimestampOffset field, a value without an offset is sent as null
  with a warning: the server would otherwise record an offset you never gave.
- **Numbers** in a Date field are read as epoch milliseconds, the form `to_frame()` returns without
  `parse_dtypes=True`. Epoch seconds aren't detected; multiply them by 1000 first. Numbers in a
  column that also holds strings or datetimes, and numeric strings such as `"1709671530000"`, are
  sent as null with a warning.
- **Strings that aren't ISO 8601**, such as `"03/05/2024"`, are still converted in a Date field by
  guessing their format, with a `FutureWarning`; 2.0 won't convert them. The guess can be wrong:
  `"05/03/2024"` is read as May 3. Convert them first with the format you mean:
  `df["closed"] = pd.to_datetime(df["closed"], format="%d/%m/%Y")`.
- **Precision:** values are sent to the millisecond; finer digits are dropped. Some ArcGIS
  Enterprise layers store whole seconds and drop the milliseconds as well.
- Other values that can't be converted are sent as null, with a warning that shows examples.
```

Claims checked 2026-12-16 on `ef022de`: `"05/03/2024"` → May 3; `"1709671530000"` alone and beside
strings → unparseable; a TimeOnly offset value → UTC; DateOnly keeps the local date (2.1 table).

**Done when:** `uv run mkdocs build --strict` passes and the step 2 link resolves.

## 3.2 CHANGELOG

**`CHANGELOG.md`, `## [Unreleased]`.** Draft:

```markdown
### Added

- Writes to DateOnly, TimeOnly and TimestampOffset fields convert values to the formats these fields take, from `date`, `time`, datetimes and ISO strings. Before, values were sent as they were, so a `date` couldn't be serialized. See [Date and time fields](https://cityofboulder.github.io/archibald/usage/#date-and-time-fields).

### Deprecated

- Date strings that aren't ISO 8601, such as `"03/05/2024"`, are converted by guessing their format and now raise a `FutureWarning` (shown by default); 2.0 won't convert them. Convert them first with `pd.to_datetime(..., format=...)`. See [Date and time fields](https://cityofboulder.github.io/archibald/usage/#date-and-time-fields).

### Fixed

- Writes to a Date field from a column of strings or datetime objects raised `ValueError` when ISO strings had different UTC offsets, as across a daylight-saving change, and sent some values as null when the column mixed time zones, naive and tz-aware values, or ISO and other formats. Each value is now converted on its own.
```

Section order follows Keep a Changelog, as 1.5.0 does (Added, Changed, Deprecated, Fixed).

**Done when:** the entries read against the 3.1 section; links use the hosted guide's anchor.

## Files touched

```
docs/usage.md     (3.1)
CHANGELOG.md      (3.2)
```

## Follow-ups (not this phase)

- `docs/deprecation-policy`: allow `FutureWarning` for deprecations of value handling (P4).
- 2.0 checklist draft: the two items in P5 (the user edits it).
- After Phase 3: upsert Phase 1 resumes at 1.3 on the trunk (overview § Phases).

## Out of scope

- Announcing the 2.0 naive default (P2; upsert 1.4).
- Upsert's whole-second key matching (decision 10; upsert docs).
- Reading DateOnly, TimeOnly and TimestampOffset with `parse_dtypes=True`.
