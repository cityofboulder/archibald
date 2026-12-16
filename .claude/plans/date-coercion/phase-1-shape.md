# Date coercion Phase 1 (shape): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 1 only. The overview, the decision log
> (decisions 1–11) and the progress log are in `.claude/plans/date-coercion-plan.md`. Resume at the
> first bullet below that isn't checked in the overview's § Phases.

## Context

Phase 0 (discovery) is done. Phase 1 applies decision 5: the `to_esri` coercers stop calling
`warnings.warn`, and return their wire values plus the issues they found. Callers decide what an
issue means:
- the write path (`enforce_types(direction="to_esri")`) warns, as today;
- upsert 1.3's `_resolve_keys` raises `InvalidParameterError`;
- upsert 1.5's layer-side canonicalization ignores them (server values are already wire values);
- Phase 2 adds kinds (the deprecated non-ISO fallback warns as a `DeprecationWarning`) and the
  1.x naive-Date warning that names the layer's zone, which only the caller knows.

**What's sent doesn't change.** Warnings change only in wording (C7) and in one edge case (C4).

- **Branch:** `feat/date-coercion`, rebased 2026-12-16 onto `18621db` (typed truncation helper)
  so that refactor is in, without the 1.1 `warn` commits that decision 5 replaces. Local only.
  One phase, so no phase branch.
- **Private throughout:** `serializers/_coercions.py` only. No public API, no `models/` change.
- **Rev 2** (2026-12-16, review): the issue type stays out of `models/` (C3), and caller-attributed
  warnings are deferred (C6). Rev 1 moved both into `models/` / `_deprecations.py`, which needed
  the `models` ↔ `_coercions` import cycle broken by local imports in three places.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`refactor(serializers): ...`, then `test(serializers): ...`).

## Decisions (2026-12-16; C3 and C6 settled at review)

- **C1: an issue holds field, kind and mask.**
  - `mask` is a boolean Series on the input's index, True where the issue applies. 1.3 takes row
    labels from it (`mask[mask].index`), and the write path takes examples (`series[mask]`).
  - No message. The warning site formats the text from the kind, the field definition (ESRI type,
    `length`) and the input Series. The texts live in one place, and Phase 2's zone-naming text
    needs context the coercer doesn't have.
  - Rejected: row positions or labels instead of a mask (every consumer converts back); examples in
    the issue (the caller holds the input already); the text in the issue (above).
  - `@dataclass(frozen=True, eq=False)`: the generated `__eq__` compares Series, whose `==` is a
    Series that `bool()` refuses. Tests compare `field`, `kind` and `mask.tolist()`.
- **C2: four kinds.**

  | Kind | Meaning | Sent | Upsert 1.3 |
  |---|---|---|---|
  | `unparseable` | value couldn't be converted | null | raises |
  | `fractional` | integer field got a fractional number | truncated toward zero | raises (D9) |
  | `truncated` | string longer than the field's `length` in UTF-8 bytes | cut to fit | raises (D10) |
  | `naive` | datetime without a zone | read as UTC | ignores |

  - `fractional` and `truncated` are not merged into one `lossy` kind: their warning texts and 1.3's
    errors differ, so every consumer would split it again.
  - `naive`, not `assumed_utc`: the kind names the input's problem. What's assumed changes in 2.0
    (decision 1).
  - Phase 2 adds kinds when it needs them.
- **C3: `CoercionIssue` and `CoercionIssueKind` live in `serializers/_coercions.py`** (settled
  2026-12-16: option (a)).
  - **Why not `models/`:** `models/__init__` imports `query_result` and `statistics_result`, which
    import `decode_frame` from `_coercions` at module level. Any runtime import of `archibald.models.*`
    from `_coercions`, `models/_literals.py` included, fails with a circular `ImportError` in every
    import order (checked 2026-12-16). Breaking it means local imports at three call sites. The type
    is internal and never returned to a caller, so it doesn't need to be a model.
  - **Options:**
    - (a) in `_coercions.py`, above the outbound coercers, beside `PANDAS_TO_ESRI`;
    - (b) a sibling `serializers/_coercion_issue.py`, like `operations/query/_filter.py` holds
      `QueryFilter` beside the operations that use it.
  - **Recommend (a).** `_filter.py` earns its own file with `__post_init__` validation; this type
    has none, and its producers and the write-path consumer are all in `_coercions`. Upsert 1.3
    imports it from there with `PANDAS_TO_ESRI`.
  - **The Literal stays beside the class**, as `PercentileOrder` sits in `models/statistics.py`
    beside `StatisticSpec`. That's an exception to `_literals.py`'s rule (a named Literal used in more
    than one module), forced by the same cycle; the definition's comment says so.
- **C4: a coercer returns `tuple[pd.Series, list[CoercionIssue]]`.**
  - Every caller unpacks at once, as with `Layer._resolve_rollback_and_server_async`'s pair. A result
    class would hold no behavior.
  - An issue is returned only when its mask has a True. **Edge change:** a naive `datetime64` column
    of only `NaT` warns "timezone-naive" today, with nothing to send. It no longer does. No test
    covers it.
- **C5: no new entry point; coercers stay per Series.**
  - Every consumer already works per field: `enforce_types` loops over `fields.fields`; 1.3 and 1.5
    loop over key fields and call `PANDAS_TO_ESRI[type](series, field)`. 1.3 checks the type is
    supported before that (its "unsupported key type" rule).
  - Rejected: rev 0's frame-level `coerce_to_esri(df, fields)`, which no consumer needed.
- **C6: where warnings point is out of scope** (settled 2026-12-16: deferred to a package-wide change).
  - Today every write warning points at `serializers/_features.py:141` (`serialize_features`)
    whichever public method was called (checked 2026-12-16), never at the caller's line. No fixed
    `stacklevel` can fix that: `append`, `apply_edits`, `upsert` and `sync` reach the coercers at
    different depths.
  - The fix is `skip_file_prefixes` (as `warn_deprecated` does). Its helper and `_SKIPPED_FILES` live
    in `_deprecations.py`, which `_coercions` can't import: `_deprecations` needs
    `serializers._query`, which builds `FieldsResult`, the same cycle as C3.
  - The other package warnings (layer capability warnings, `_select_attr_columns`,
    `recode_domains`, `attachments_query_result`) have the same problem. One change for all of them
    is better than a coercer-only one.
  - **Phase 1:** `enforce_types` warns at `stacklevel=3`, which lands on the same
    `_features.py:141` frame as today (1 `enforce_types`, 2 `_coerce_columns`, 3
    `serialize_features`). `recode_domains` is untouched. Rev 1's C8 (`recode_domains` →
    `warn_caller`) goes with this.
- **C7: warning texts name the ESRI type.**
  - One template per kind in `_coercions`, filled from the field definition and the input Series.
  - "could not be converted to Integer" rather than "to Int32"; Double and Single rather than
    "a float"; Date rather than "parsed as datetime". Users see ESRI types in the layer, and the
    stashed Phase 2 coercers already say "converted to DateOnly".
  - Unchanged: the `Column 'X': N value(s)` lead, `Examples: [...]` (first five distinct), the
    `tz_localize` hint, the byte-length wording.
  - One test matches a changed word: `tests/serializers/test_features.py:145`
    (`match="could not be converted to Int32"`), updated in 1.1's tests.

## Current state (`feat/date-coercion` @ `70900cc`)

`src/archibald/serializers/_coercions.py` holds the following:
- Inbound: `ESRI_TO_PANDAS`.
- Outbound coercers, each returning an object Series:
  - `_coerce_datetime(series)`: unparseable and naive warnings;
  - `_coerce_integer(series, nullable_dtype)`: unparseable and fractional warnings;
  - `_coerce_float(series)`: unparseable warning;
  - `_coerce_string(series, max_length=None)`: truncation warning (its `truncate` helper is typed
    since `18621db`);
  - `_coerce_guid(series)`: no warning.
  - Each warning is `warnings.warn(..., UserWarning, stacklevel=5)`.
- `PANDAS_TO_ESRI`: ESRI type → `lambda s, f: ...`.
- `recode_domains(df, fields, *, direction)`: unmapped-name warning at `stacklevel=4`.
- `enforce_types(df, fields, *, direction)`: one dict comprehension per direction.
- `decode_frame(...)`, imported by `models/query_result.py` and `models/statistics_result.py`.

Callers of the outbound path: `serialize_features` → `_coerce_columns` → `enforce_types`
(`serializers/_features.py`), reached from `ApplyEditsOperation` for adds and updates.

Tests:
- `tests/serializers/test_coercions.py`: `TestCoerceDatetime`, `TestCoerceInteger`, `TestCoerceFloat`,
  `TestCoerceString`, `TestCoerceGuid` call the coercers directly (65 tests, all asserting on the
  returned Series and/or `pytest.warns`); `TestEnforceTypes`; `TestRecodeDomains`.
- `tests/serializers/test_features.py`: write-path warnings, one matching "Int32" (C7).
- Fixtures: `fields_result`, `fields_result_with_domains` in `tests/conftest.py`.

## 1.1 Coercers return issues; `enforce_types` warns

**Code**
- `_coercions.py`, top of the outbound section:
  - `CoercionIssueKind = Literal["fractional", "naive", "truncated", "unparseable"]`, with a comment
    on why it isn't in `models/_literals.py` (C3).
  - `CoercionIssue(field: str, kind: CoercionIssueKind, mask: pd.Series)`, frozen, `eq=False`,
    `Attributes:` docstring.
- The five coercers return `(values, issues)`. Each `warnings.warn` becomes an appended
  `CoercionIssue`. Docstrings: "Emits a UserWarning ..." becomes "Reports ... as a `<kind>` issue";
  `Returns:` names both parts.
  - Masks are built positionally on the input's index (C4's "only when the mask has a True"). In
    `_coerce_string`, the mask over non-null values is placed with `.to_numpy()` into a full-length
    False Series, not `.reindex`, which fails on duplicate index labels (Risks).
- `PANDAS_TO_ESRI`'s annotation: `Callable[[pd.Series, dict | None], tuple[pd.Series, list[CoercionIssue]]]`.
- `enforce_types`, `to_esri` branch: loop over the registered fields, unpack each result, and for
  each issue call `warnings.warn(_issue_message(issue, field, series), UserWarning, stacklevel=3)`.
  - `_issue_message(issue, field, series) -> str` holds the four templates (C7): ESRI type name from
    `field["type"]` (prefix stripped), `length` for `truncated`, count from the mask, examples from
    `series[mask]`.
  - `from_esri` is unchanged. `enforce_types` gains a `Warns:` section.
- `recode_domains`, `decode_frame`, `_features.py`: unchanged.

**Tests** (`tests/serializers/test_coercions.py`; case lists in `tests/helpers.py`, fixtures in
`tests/conftest.py`)
- Coercer tests stop using `pytest.warns`.
  - Each warning test asserts the returned issue: `kind`, `field`, `mask.tolist()`.
  - Value tests unpack `values, _ = ...`; assertions are otherwise unchanged.
  - Where tests repeat one pattern across inputs, fold them into a parametrized table (`ids=`).
- Clean input returns no issues: one `test_returns_no_issues_when_input_is_clean` in each coercer
  class, not parametrized across coercers (review, 2026-12-16), replacing the
  `simplefilter("error")` tests.
- The all-`NaT` naive column returns no issue (C4).
- A series with duplicate index labels: every coercer class has
  `test_follows_positions_when_index_has_duplicate_labels`, checking values and masks by position
  (Risks; widened from string and integer at review, 2026-12-16).
- `TestIssueMessage`: one test per kind calling `_issue_message` directly with an exact expected
  string (ESRI type name per C7, field length, `tz_localize` hint), plus the five-distinct-examples
  cap. Replaced a parametrized `enforce_types` warning table at review (2026-12-16).
- `TestEnforceTypes`: one test that `to_esri` emits one warning per issue, in field order.
- `tests/serializers/test_features.py:145`: `match` → "could not be converted to Integer".
- No mocks: coercers are pure.

**Done when:** `uv run pytest` passes; pyright on `_coercions.py` reports no error on lines this
bullet wrote.

## 1.2 Docstring pass

Docstrings only. The value warnings (unparseable values sent as null, fractional parts and
over-length strings truncated, naive datetimes sent as UTC) are named in:
- `serialize_features`: new `Warns:` section, with the dropped-columns warning it also emits;
- `ApplyEditsOperation.execute`: beside its dropped-columns entry;
- `Layer.apply_edits`: beside its capability entries, plus the dropped-columns warning, which it
  didn't list (as built, 2026-12-16; the plan assumed it did).

`append`, `upsert` and `sync` have no `Warns:` section and say they write through `apply_edits`;
left as they are. The 1.x compat classes are untouched.

## 1.3 CHANGELOG

No entry (confirmed at review, 2026-12-16): everything is private and what's sent doesn't change.
The C7 wording change and C4's edge are too small for an entry, and no doc quotes warning text.

## Behavior differences

| Input | Today | After |
|---|---|---|
| `"abc"` in an Integer field | "could not be converted to Int32" | "could not be converted to Integer" |
| `"abc"` in a Double field | "converted to a float" | "converted to Double" |
| `"abc"` in a Date field | "could not be parsed as datetime" | "could not be converted to Date" |
| naive `datetime64` column, all `NaT` | "timezone-naive" warning | no warning |

Everything sent, every other warning, and where warnings point are unchanged.

## Files touched

```
src/archibald/serializers/_coercions.py         (1.1)
src/archibald/serializers/_features.py          (1.2, docstring)
src/archibald/services/layer.py                 (1.2, docstrings)
tests/serializers/test_coercions.py             (1.1)
tests/serializers/test_features.py              (1.1, one match string)
tests/helpers.py                                (1.1, case lists)
```

## Risks

- **Test churn:** about 65 coercer tests change mechanically. Keep assertions as they are apart
  from the unpacking and issue checks, so a reviewer can see nothing else moved.
- **Duplicate index labels:** frames built with `pd.concat` without `ignore_index` can repeat labels.
  Masks are built positionally; `.reindex` and label-based `.loc` assignment on such an index fail or
  misplace values. Tested in 1.1.
- **Mask alignment in 1.3:** `_resolve_keys` must use masks against the Series it passed in, not a
  re-indexed copy. Noted for the upsert plan.
- **`stacklevel=3` is tied to the call path:** it lands on `serialize_features` only through
  `_coerce_columns`. That's today's behavior, kept until C6's package-wide change.

## Out of scope

- Caller-attributed warnings (C6), for the whole package. Needs the `models` ↔ `_coercions` cycle
  broken or a dependency-free home for the helper; its own change.
- `recode_domains`' warning (C6).
- The unused `f` in most `PANDAS_TO_ESRI` lambdas (Pylance hints).
- Older pyright errors in `_coercions.py` (about 95, mostly pandas stubs).
