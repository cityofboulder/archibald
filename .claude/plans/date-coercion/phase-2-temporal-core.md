# Date coercion Phase 2 (temporal-core): detailed plan, rev 1

> **For future chats:** this is the detailed plan for Phase 2 only. The overview, the decision log
> (decisions 1–11) and the progress log are in `.claude/plans/date-coercion-plan.md`. Resume at the
> first bullet below that isn't checked in the overview's § Phases.

## Context

Phase 1 gave every `to_esri` coercer the `(values, issues)` shape. Phase 2 builds the shared temporal
core (decision 6) and puts all four temporal types on it:
- DateOnly, TimeOnly and TimestampOffset get coercers for the first time: the stashed upsert 1.2 code,
  reshaped to decision 5. Without these, a `date` or `Timestamp` in such a column can't be serialized,
  and upsert 1.3 can't canonicalize those keys.
- Date (`_coerce_datetime`) is rebuilt on the core: A, B, C and D are fixed; ISO strings are parsed
  first; today's format inference stays as a deprecated fallback (decision 2).
- The naive rule doesn't change: 1.x keeps UTC (decision 1, settled for 2.0), so H and I stay as
  they are, and so does today's `naive` warning text (T4).

Who consumes it:
- the write path (`serialize_features` → `enforce_types`), which warns per issue;
- upsert 1.3's `_resolve_keys`, which raises on `unparseable` and will read the new kind (T3);
- upsert 1.5's layer-side canonicalization, which re-renders server values and needs the same
  string for equal values (upsert D6: `"…30.25-07:00"` and `"…30.250-07:00"`).

- **Branch:** `feat/date-coercion` (local only). One branch for the phase, no phase branch, as in
  Phase 1.
- **Private throughout:** `serializers/_coercions.py` and `serializers/_temporal.py`, plus docstrings in `_features.py`. No public
  API, no `models/` change.
- **Docs and CHANGELOG** are Phase 3 (overview); no bullet here writes either.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(serializers): ...` or `fix(serializers): ...`, then `test(serializers): ...`).

## Decisions (accepted 2026-12-16)

- **T1: the stashed coercers are rewritten from the stash, not applied.**
  - `stash@{0}` ("upsert 1.2: vectorized ...", made on `feat/upsert-key-lookup`) targets the pre-D5
    signatures (`warn=`, `PANDAS_TO_ESRI` lambdas of three arguments, `stacklevel=6`). Applying it
    conflicts with Phase 1's `_coercions.py` throughout.
  - 2.1 takes its helpers (`_parse_offsets`, `_format_offsets`, `_split_wall_offset`, `_iso_text`,
    the three `_render_*` functions) from `git show stash@{0}`, nearly unchanged, and rewrites
    `_coerce_temporal` and the three `_coerce_*` wrappers for the issue shape.
  - **Recommend** dropping the stash once 2.1 is committed; nothing else in it is needed.
- **T2: a naive TimestampOffset value is an `unparseable` issue, not a new kind.**
  - Decision 7: it's sent as null. That is what `unparseable` means to every consumer: the write path
    warns "sent as null", and 1.3 raises.
  - Options: (a) `unparseable`, with `_issue_message` adding the stash's hint ("Values need a UTC
    offset; naive datetimes are not sent.") for TimestampOffset fields; (b) reuse `naive`; (c) a new
    `missing_offset` kind.
  - **Recommend (a).** (b) is wrong for 1.3, which ignores `naive` (Date's naive values are sent).
    (c) would make every consumer treat two kinds the same way. The hint covers numbers and bad
    strings too; it says what the type accepts.
- **T3: the deprecated fallback reports a `non_iso` kind; `enforce_types` warns it as a
  `FutureWarning`.**
  - The kind: values parsed only by the fallback (decision 2). They are sent, so 1.3 has to decide.
    It can't ignore them: the value depends on a guessed format (E). Upsert 1.3 raises on them,
    which goes in the upsert plan.
  - The category. Decision 2 says `DeprecationWarning`, but Python shows that only when the warning
    is attributed to `__main__`. `enforce_types` warns at `stacklevel=3`, which is inside archibald
    (`_features.py:141`, Phase 1 C6), so a `DeprecationWarning` there is hidden from scripts and
    notebooks by default. The deprecation policy's 6 months only count if callers see the warning.
  - Options:
    - (a) `FutureWarning` at today's `stacklevel=3`. It's shown by default, and Python's docs name it
      for deprecations aimed at end users. pandas uses it for value-handling deprecations like this
      one. Unlike the package's other deprecations, it isn't a `DeprecationWarning`.
    - (b) `DeprecationWarning` with `skip_file_prefixes`, which means doing C6 (caller-attributed
      warnings, package-wide) first. Today `_coercions` can't import `_deprecations` (cycle,
      Phase 1 C3/C6).
    - (c) `DeprecationWarning` at `stacklevel=3`: hidden; rejected.
  - **Accepted (a)** (2026-12-16), amending decision 2's wording. If C6 lands later, the category can switch to
    `DeprecationWarning` then; the 6-month clock has already been running.
- **T4: today's naive-Date warning text stays as it is in Phase 2; the zone-naming text moves to
  upsert 1.4.**
  - The settled 1.x plan (overview § Versioning) wants the naive warning to name the layer's zone
    when it isn't UTC. That zone comes from `Layer.time_zone()` and `resolve_time_zone`, with the
    vendored Windows table. Both are upsert 1.4 scope, not built, and per field after decision 11.
  - Options: (a) pull `_time_zones.py` and `time_zone(field)` into this phase; (b) defer the text to
    upsert 1.4, which builds the zone and passes it to `enforce_types`; (c) name the zone only when
    `timeZoneIANA` is in the metadata, duplicating part of 1.4's rules.
  - **Recommend (b).** The text changes no value. (a) moves a public method and a vendored table
    into a private coercer plan. (c) builds half of 1.4 twice. The upsert phase file gains a line
    under 1.4: "`enforce_types` takes the per-field zone; `_issue_message` names it for `naive`."
- **T5: the parse and render helpers go in a new `serializers/_temporal.py`; the coercers stay in
  `serializers/_coercions.py`.** (Amended 2026-12-16, before 2.1's code; rev 1 put everything in
  `_coercions.py`.)
  - `_temporal.py` holds the pure helpers: `_parse_offsets`, `_format_offsets`,
    `_split_wall_offset`, `_iso_text`, the three `_render_*` functions, and 2.3's non-ISO fallback
    parse. It knows nothing about issues or warnings.
  - `_coercions.py` keeps `_coerce_temporal`, the `_coerce_*` functions, `PANDAS_TO_ESRI` and
    `_issue_message` (Phase 1 C3: issue producers beside their one consumer). It imports from
    `_temporal`; `PANDAS_TO_ESRI` still imports from one module.
  - Why: one file would grow from 477 to about 700 lines. `_coercions.py` now grows by about 60–100,
    `_temporal.py` starts near 130. `_date_literals.py` (where-clause regexes, no parsing) doesn't
    overlap.
  - A class (`TemporalValues(series)` with a method per type) was considered and set aside: each
    column is parsed once for one type, the types don't share one parse (TimeOnly's `times=True`,
    Date's T6 fast paths and 2.3 fallback), and the other coercers are plain functions in
    `PANDAS_TO_ESRI`.
  - No `tests/serializers/test_temporal.py`: the helpers are tested through the coercers.
- **T6: Date keeps today's code for `datetime64` columns; object and string columns go through the
  core.**
  - Measured 2026-12-16 at 200k rows: today's aware path takes 0.02 s. The core takes 0.3–0.6 s on
    aware columns and 1.2–2.5 s on strings or objects (overview § Facts). Today's string path takes
    1.4 s on ISO strings, when it doesn't crash (A).
  - The `datetime64` (aware and naive) and all-number paths are unchanged code. Only object and
    string columns change, and that is where A–D live.
- **T7: the fallback is today's call, on the non-ISO strings only.**
  - `pd.to_datetime(errors="coerce")` on the strings that `_split_wall_offset` left unparsed, never
    on numbers or non-strings. Values it parses are `non_iso`; values it can't parse stay
    `unparseable`. ISO values never depend on non-ISO neighbours, which fixes D. E remains, but only
    for values that get the `non_iso` warning.
  - Non-ISO strings with mixed offsets (`"03/05/2024 10:00 -0700"` beside `"… -0600"`) still raise
    `Mixed timezones` in that call (checked 2026-12-16). **Recommend** catching that `ValueError` and
    reporting those strings as `unparseable`. They crash today, the path is deprecated, and
    `utc=True` would hide which values were naive.
  - A fallback result with a zone is converted to UTC; one without is read as UTC and also gets
    `naive`, as today.
  - Numeric strings (`"1709671530000"`) stay unparseable: `pd.to_datetime` returns NaT for them today
    (checked 2026-12-16), and decision 4 keeps it that way.

## Current state (`feat/date-coercion` @ `29ad954`)

`src/archibald/serializers/_coercions.py` (477 lines):
- `CoercionIssueKind = Literal["fractional", "naive", "truncated", "unparseable"]`,
  `CoercionIssue(field, kind, mask)`.
- `_coerce_datetime(series)`: all-number → epoch ms; other non-datetime → one
  `pd.to_datetime(errors="coerce")` call; aware → UTC; naive → UTC + `naive`; ms truncation; object
  Series out.
- `_coerce_integer`, `_coerce_float`, `_coerce_string`, `_coerce_guid`.
- `PANDAS_TO_ESRI`: no DateOnly, TimeOnly or TimestampOffset entry; `enforce_types` skips those
  fields, so their values reach `to_dict` unconverted.
- `_issue_message(issue, field, series)`: one template per kind.
- `enforce_types(..., direction="to_esri")`: `UserWarning` per issue at `stacklevel=3`.

`stash@{0}`: the 1.2 core and coercers (194 lines, pre-D5), described in T1.

Defects A–H reproduced on `29ad954` (after Phase 1), 2026-12-16:
- A raises `Mixed timezones`;
- B, C and D null the second value;
- E reads month first;
- F gives 1970;
- G is unparseable;
- H is midnight UTC with `naive`.

Tests:
- `tests/serializers/test_coercions.py` `TestCoerceDatetime` (lines 27–226): 19 tests. Every string
  input is ISO or unparseable (`"not-a-date"`, `"bad"`), so none changes outcome under ISO-first. The
  fallback leaves both unparsed (`pd.to_datetime` gives NaT).
- `TestIssueMessage`, `TestEnforceTypes` in the same file; `summarize_issues` in `tests/helpers.py`.
- `tests/serializers/test_features.py`: write-path warnings.
- Fixtures: `fields_result` in `tests/conftest.py` has no temporal field beyond Date (checked
  2026-12-16); 2.1 adds the three types to it, or a sibling fixture if existing tests count its fields.

## 2.1 Temporal core and the DateOnly, TimeOnly, TimestampOffset coercers

**Code** (`serializers/_temporal.py`, new; `serializers/_coercions.py`)
- From the stash (T1), into `_temporal.py` (T5): `_parse_offsets`, `_format_offsets`,
  `_split_wall_offset`, `_iso_text`, `_render_date_only`, `_render_time_only`,
  `_render_timestamp_offset`. Names `_coercions.py` imports lose the leading underscore, as in
  `_date_literals.py` (the module is private): `render_date_only`, `render_time_only`,
  `render_timestamp_offset` in 2.1; 2.2's `utc_from_numbers`, `utc_from_objects` and `epoch_ms`.
  `_split_wall_offset` stays private: only `_temporal.py` calls it (review of 2.2, 2026-12-16).
  - The stash's module-level `_ISO_DATE` and `_ISO_OFFSET` patterns become locals of
    `_split_wall_offset`, their only user (review, 2026-12-16).
- `_coerce_temporal(series, render) -> tuple[pd.Series, list[CoercionIssue]]`: nulls → `None`;
  values `render` leaves null → `None` plus one `unparseable` issue. No `type_name` or `hint`
  arguments: the text is `_issue_message`'s job (Phase 1 C1).
  - The non-null values are written back by position (`.to_numpy()`), not by label: the stash's
    `result[~null_mask] = render(...)` aligns on labels, which fails on duplicate index labels
    (Phase 1 Risks).
- `_coerce_date_only`, `_coerce_time_only`, `_coerce_timestamp_offset`: one line each over
  `_coerce_temporal`, with the stash's docstrings reworded ("reports … as an `unparseable` issue").
- `PANDAS_TO_ESRI`: three entries.
- `_issue_message`: for `unparseable` on a TimestampOffset field, append the offset hint (T2).

| Type | Accepts | Sends |
|---|---|---|
| DateOnly | `date`, datetimes (time dropped; aware keeps its local date), ISO date or datetime strings | `"YYYY-MM-DD"` |
| TimeOnly | `time`, datetimes (date dropped; aware → UTC), `HH:MM[:SS[.fff]]`, ISO datetime strings | `"HH:MM:SS"`, `.fff` when ms ≠ 0 |
| TimestampOffset | aware datetimes, ISO strings with an offset or `Z` | `"YYYY-MM-DDTHH:MM:SS[.fff]±HH:MM"`, ms trailing zeros trimmed |

Numbers, bools and anything else are `unparseable` for all three (F5: none takes epoch ms).

**Tests** (`tests/serializers/test_coercions.py`; cases inline in each `parametrize`)
- `TestCoerceDateOnly`, `TestCoerceTimeOnly`, `TestCoerceTimestampOffset`, each with:
  - a parametrized input → wire-value table (`ids=`), the rows of the table above;
  - nulls → `None`, no issues (`test_returns_no_issues_when_input_is_clean`);
  - unparseable → `None` and an `unparseable` issue; naive TimestampOffset is one of the rows;
  - `test_follows_positions_when_index_has_duplicate_labels`.
- `TestIssueMessage`: the TimestampOffset hint, exact string.
- `TestEnforceTypes`: the three types are routed (one parametrized test).
- `tests/serializers/test_features.py`: a DateOnly column serializes through `serialize_features`.

**Done when:** `uv run pytest` passes; pyright on `_coercions.py` reports no error on lines this
bullet wrote.

## 2.2 Date on the core

**Code** (`_coerce_datetime`)
- One helper per path (T5 amendment), in `_temporal.py` (review of 2.2, 2026-12-16: they return
  datetimes and masks, not issues): `utc_from_numbers` (all-number columns), `utc_from_objects`
  (object and string columns through the core; 2.3 adds the fallback inside it) and `epoch_ms(utc)`,
  the ms encoding every path shares. `_coerce_datetime` picks the path and collects the issues.
- `datetime64` columns (aware or naive) and all-number columns: unchanged code (T6).
- Object and string columns: `_split_wall_offset(non_null)` gives wall and offset per value. The
  instant is `wall - offset` where there's an offset (aware); otherwise `wall`, read as UTC, with a
  `naive` issue (decision 1, 1.x). Then today's ms encoding.
  - Fixes A (offsets per value, no column-wide zone), B and C (aware objects go through `str()` with
    their own offset, beside naive ones).
- Numbers in a mixed column stay `unparseable` (decision 4): `_split_wall_offset` already leaves
  non-strings that aren't dates or times unparsed.
- Non-ISO strings are `unparseable` in this bullet; 2.3 adds the fallback. 2.2 and 2.3 are separate
  commits but ship together: 2.2 alone would null `"03/05/2024"`, which parses today.
- The docstring describes the four paths and drops "first passed through pd.to_datetime".

**Tests**
- A, B, C and D as rows of one parametrized table (`ids="A-mixed-offsets"`, …): values and issues.
- `date(2024, 3, 5)` → midnight UTC with `naive` (H, unchanged), as one row.
- The 19 existing tests pass unchanged (current state).
- The existing `test_follows_positions_when_index_has_duplicate_labels` uses an object column of ISO
  strings, so it already covers the new path (checked 2026-12-16); unchanged.

**Done when:** as 2.1.

## 2.3 Deprecated non-ISO fallback

**Code**
- `CoercionIssueKind` gains `"non_iso"`; `CoercionIssue`'s docstring describes it.
- `_coerce_datetime`: the strings 2.2 left unparsed go through `pd.to_datetime(errors="coerce")`
  (T7). Parsed ones join the result (aware → UTC, naive → UTC + `naive`) and are reported as
  `non_iso`. A `Mixed timezones` `ValueError` marks the whole fallback subset `unparseable`.
- The fallback is `_guess_utc` in `_temporal.py`, called from `utc_from_objects`, which returns a third mask
  (`non_iso_mask`). pandas' "Could not infer format" `UserWarning` is filtered inside it: the coercer's
  own issues already report every value (review, 2026-12-16).
- `_issue_message`, `non_iso`: "Column 'X': N value(s) aren't ISO 8601 and were parsed by guessing
  their format, which is deprecated; in 2.0 they won't be converted. Convert them first, e.g.
  `pd.to_datetime(df['X'], format=...)`. Examples: [...]".
- `enforce_types`: the category depends on the kind, `FutureWarning` for `non_iso` and `UserWarning`
  for the rest (T3), from a two-entry lookup beside `_issue_message`. The `Warns:` section names it.

**Tests**
- Fallback table: `"03/06/2024"` alone, `"05/03/2024"` (E, month first, now with `non_iso`),
  `"20240305"`, `"March 5 2024"`, and D's pair in both orders (ISO value parsed by the core, the other
  by the fallback, same values either way).
- `"1709671530000"` stays `unparseable` (G), and so does `"bad"`.
- Mixed-offset non-ISO strings → `unparseable`, no exception.
- `TestIssueMessage`: `non_iso` exact string.
- `TestEnforceTypes`: `non_iso` warns as `FutureWarning`, the others as `UserWarning`.

**Done when:** as 2.1.

## 2.4 Docstring pass

Docstrings only:
- `serialize_features`' "Reverse type conversions" names DateOnly, TimeOnly and TimestampOffset, and
  Date's accepted inputs (datetimes, ISO strings, epoch-ms numbers);
- the `Warns:` sections from Phase 1 1.2 (`serialize_features`, `ApplyEditsOperation.execute`,
  `Layer.apply_edits`) gain the `FutureWarning` for non-ISO Date strings.

## Behavior differences

| Input | Today | After |
|---|---|---|
| ISO strings with different offsets (A) | `ValueError` | each converted |
| aware objects in different zones (B) | later zones null | each converted |
| naive and aware objects mixed (C) | aware ones null | each converted; naive ones `naive` |
| `["2024-03-05", "03/06/2024"]` and reversed (D) | the second null | both converted; the non-ISO one warns `FutureWarning` |
| `"05/03/2024"` (E) | May 3, silent | May 3, `FutureWarning` |
| non-ISO strings with mixed offsets | `ValueError` | null + `unparseable` |
| `date`, `Timestamp`, ISO strings in DateOnly / TimeOnly / TimestampOffset | sent unconverted (a `date` fails to serialize) | wire strings (table in 2.1) |
| naive value in TimestampOffset | sent unconverted | null + `unparseable` with the offset hint |

Unchanged: `datetime64` columns, epoch-ms numbers (F), numeric strings (G), the naive rule and its
warning text (H, I; T4), every non-temporal type.

## Files touched

```
src/archibald/serializers/_temporal.py          (2.1, 2.2, 2.3; new)
src/archibald/serializers/_coercions.py         (2.1, 2.2, 2.3)
src/archibald/serializers/_features.py          (2.4, docstring)
src/archibald/operations/apply_edits.py         (2.4, docstring)
src/archibald/services/layer.py                 (2.4, docstring)
tests/serializers/test_coercions.py             (2.1, 2.2, 2.3)
tests/serializers/test_features.py              (2.1)
tests/conftest.py                               (2.1, temporal_fields_result)
.claude/plans/upsert-sync-perf/phase-1-key-lookup.md   (T3, T4 notes for 1.3, 1.4; done 2026-12-16)
```

## Risks

- **Object-column speed.** Strings and Python objects go from about 1.4 s to 1.2–2.5 s per 200k rows
  (T6). Columns read with `parse_dtypes=True` and tz-aware frames stay on the 0.02 s path.
- **`str()` of datetime objects.** The core reads objects through their ISO `str()`.
  `np.datetime64` inside an object column isn't a `date`; today's `pd.to_datetime` parses it, so
  `_split_wall_offset` accepts it too (its `str()` is ISO, no offset → naive). Added in 2.2 after
  its test row showed the regression (review, 2026-12-16); applies to all four temporal types.
- **Fallback and ISO overlap.** The ISO regex needs `YYYY-MM-DD` at the start. Anything else
  (`20240305`, `2024/03/05`) goes to the fallback and warns. That's intended (2.0 rejects them), but
  it's the noisiest part of the change for callers who never saw a warning.
- **Mask alignment.** As Phase 1: masks are on the input's index, built by position.

## Out of scope

- The naive-Date warning that names the layer's zone (T4, upsert 1.4).
- The naive default switch and fallback removal (2.0 checklist).
- Inbound parsing of DateOnly, TimeOnly and TimestampOffset (`to_frame(parse_dtypes=True)`).
- Caller-attributed warnings (Phase 1 C6).
- `docs/usage.md` and CHANGELOG (Phase 3).
