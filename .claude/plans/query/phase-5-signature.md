# Query Phase 5 (`query()` signature): detailed plan, rev 4

> **For future chats:** this is the detailed plan for Phase 5 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 4 is merged into `feat/query` (`641349d`). Phase 5 (`feat/query-signature`, branched off
`feat/query`) moves `query()` toward its 2.0 shape (Q15): response-mode kwargs raise (#10), the
common raw kwargs get named params, and the released positional args and raw kwargs are
deprecated. `feat/query`, `next-minor` and `main` (1.3.1) are in sync as of 2026-12-03.

- **Released 1.x signature:** `query(where, out_fields, return_geometry, out_sr,
  apply_coded_values, **kwargs)`. `geometry`, `in_sr`, `spatial_rel`, `relation_param`, `distance`
  and `units` are unreleased, so they become keyword-only with no shim.
- **Raw kwargs today** (`params = {**extra, **filter, **feature_params}`):
  - `outFields`, `returnGeometry`, `outSR`: silently overwritten by the named values.
  - `inSR`, `spatialRel`, `relationParam`, `geometryType`: passed through, cross-checked against
    the named filter by `_validate_extra`.
  - `orderByFields`, `resultOffset`, `resultRecordCount`: passed through; the window keys are cast
    to `int`. `resultRecordCount` defines a window that `fetch_pages` fills by paging, so it may
    exceed `maxRecordCount` (documented in `docs/usage.md`).
  - Response-mode keys (`returnCountOnly`, `outStatistics`, ...): passed through, so the call
    returns an empty `QueryResult` or 400s (#10).
- **The plain #10 guard never shipped on `main`** (Q6 planned it as a `fix/` patch). 5.1 is its
  only version.
- **Callers:** `FeatureLayer._diff` is the only internal caller and uses keywords without raw
  kwargs, so the library never triggers its own warnings. `FeatureLayer` and `MapLayer` don't
  override `query()`. `docs/usage.md` shows `orderByFields`, `geometryType`, `spatialRel` and
  `inSR` as kwargs; Phase 6.2 rewrites those examples.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`refactor(query): ...`, `fix(query): ...`, `feat(query): ...`, `test(query): ...`,
`docs(changelog): ...`).

## Decisions (settled 2026-12-03)

- **F1. No `main` patch for #10 (amends Q6).** The guard ships only in the next minor, with
  method hints, under `Fixed`.
- **F2. Raw kwargs are removed in 2.0, and 2.0 names the long tail (amends Q15 (2)).** In 2.0,
  `**kwargs` goes away and named params cover the rest (`result_type`, `gdb_version`, `time`,
  `return_z`, `return_m`, `max_allowable_offset`, `object_ids`, `sql_format`, ...; the full list
  is settled in the 2.0 plan). No `extra_params` escape hatch. **In this phase, only kwargs with a
  named replacement warn.** A warning the caller can't act on is noise; the long-tail keys start
  warning in the 1.x minor that adds their named params, ahead of 2.0.
- **F3. `order_by: str | list[str] | None`, validated like `out_fields`.** A list or a
  comma-separated string of `"FIELD"` or `"FIELD ASC|DESC"` entries. Field names are checked
  against the layer before the request, with the same unknown-names check (and message) as
  `out_fields`. `None` keeps the `<OID> ASC` default. (Amended 2026-12-03 at the user's
  suggestion; rev 3 had passed entries through unchecked.)
  Names go through `_resolve_field_names` (F8).
- **F4. No `result_record_count` cap at `maxRecordCount`.** Considered (user, 2026-12-03) and
  rejected: the param defines a window that `fetch_pages` fills by paging, so a value above the cap
  is valid and documented 1.x behavior. Only its type and sign are checked.
- **F5. Bare `*`, with the shim as a decorator.** `query()`'s real signature is its 2.0 shape,
  `query(self, where="1=1", *, ...)`. A decorator maps legacy positional args onto their names and
  warns. `functools.wraps` keeps `inspect.signature`, IDEs and docs on the real signature. 2.0
  deletes the decorator line and its module. Rejected: `*args` in the signature itself, which needs
  an `_UNSET` sentinel per param to detect duplicates and leaves the 2.0 shape hidden until then.
- **F6. Warnings:** `DeprecationWarning` (Q15), `stacklevel=2` from the decorator, so they point at
  the caller's `await layer.query(...)` (a coroutine's frame chains to the one awaiting it). At
  most one warning per kind per call, naming every offending argument.
- **F7. Deprecation shims live at the service layer** (they're about the public signature, Q17),
  in a new `services/layers/_deprecations.py`; the legacy-kwarg *validation* stays in
  `QueryOperation._validate_extra`.
- **F8. Split `_resolve_out_fields` (user, 2026-12-03).** It does two jobs: resolving names to a
  validated list, and `out_fields`' own rules (`None`/`"*"` → all fields, joined string). Only
  `query()` wants the second. `statistics` calls it just to validate; `statistics` (`group_by`)
  and `distinct` guard `"*"` and split the returned string back; `order_by` would be a fourth
  workaround.
  - New `BaseQueryOperation._resolve_field_names(fields: list[str] | str) -> list[str]`: parse
    and validate, with no `"*"` expansion (`"*"` fails as an unknown field).
  - `_resolve_out_fields` keeps only its own rules: `None`/`"*"` → all fields, else
    `",".join(await self._resolve_field_names(fields))`.
  - `statistics`, `distinct` and `_resolve_order_by` call `_resolve_field_names` directly.
    `statistics` and `distinct` keep their `"*"` guards for the better message.
  - Rejected (rev 3): extracting only a `_validate_field_names(names)` check. It leaves the
    split-backs and the validate-only call in place.
- **F9. Strip each comma-separated name (released bug, user, 2026-12-03).** A str `out_fields`
  is stripped as a whole, then split, so `"A, B"` raises "Unknown field names:  B"; list items are
  already stripped one by one. `_resolve_field_names` strips every name in either form. It ships
  as its own `fix(query)` commit after the F8 refactor, with a CHANGELOG `Fixed` entry, and also
  covers `distinct()` fields, `statistics()` `group_by` and the new `order_by`.

## Current state (`feat/query` @ `641349d`)

- `BaseLayer.query(where, out_fields, return_geometry, out_sr, apply_coded_values, geometry,
  in_sr, spatial_rel, relation_param, distance, units, **kwargs)`: `_resolve_query_filter` →
  `_query_op.execute(query_filter, out_fields=, return_geometry=, out_sr=, extra=kwargs)` →
  `apply_coded_values` via `dataclasses.replace`.
- `QueryOperation.execute`: `_resolve_out_fields` → `_validate_extra(query_filter, extra)` →
  `_resolve_out_sr` → `_build_params` (merges `extra`, filter, `feature_params`; casts the window
  keys; defaults `orderByFields`) → `fetch_pages`.
- `_validate_extra`: duplicates table (`in_sr`/`inSR`, `spatial_rel`/`spatialRel`,
  `relation_param`/`relationParam`, `distance`, `units`), the raw `relationParam` rule, and the
  `geometryType` agreement check.
- `count_params` denylist includes a "competing response modes" block.
- Tests: `tests/operations/query/test_query.py` (`TestValidateExtra`, `TestBuildParams`,
  `TestExecute`), `tests/services/layers/test_base.py::TestQuery` (delegation, default args, extra
  kwargs, `apply_coded_values`). Fixtures `query_op`, `query_filter`, `queryable_layer`;
  `DEFAULT_FILTER_KWARGS` in helpers.

## 5.1 Response-mode kwargs raise, with a method hint (Q6)

**Code**
- **`QueryOperation._validate_extra`**: first check, before the duplicates. A dict local to the
  method maps each key to its method:

  | Key | Hint |
  |---|---|
  | `returnCountOnly` | `count()` |
  | `returnIdsOnly`, `returnUniqueIdsOnly` | `ids()` |
  | `returnExtentOnly` | `extent()` |
  | `outStatistics`, `groupByFieldsForStatistics`, `having`, `havingClause` | `statistics()` |
  | `returnDistinctValues` | `distinct()` |

  Raises on the key's presence, whatever its value (`returnCountOnly=False` too): simpler than
  parsing ESRI booleans, and nobody needs to send one. Message: `"returnCountOnly selects a
  different response mode; use layer.count() instead of query()."` The first offending key wins,
  like the other checks.
- **`QueryOperation.execute`**: `_validate_extra` moves ahead of `_resolve_out_fields`. It's sync
  and metadata-free, so a bad kwarg fails before the out-fields metadata lookup. New precedence
  case: a bad kwarg now wins over a bad `out_fields`.
- **`count_params`**: the "competing response modes" block is removed (unreachable: `query()` is
  its only caller). Docstring drops "or that select a competing response mode".
- **Docstrings:** `_validate_extra` and `BaseLayer.query` `Raises:` gain one item.

**Tests**
- `test_query.py::TestValidateExtra`: new `test_raises_with_method_hint_when_extra_selects_a_
  response_mode`, parametrized over the 9 keys with the expected method (`ids=` the key), plus
  `returnCountOnly=False` (`ids="falsy_value"`).
- `test_query.py::TestExecute`: one test that a response-mode key raises without calling
  `fields()` (asserts the precedence move).
- `tests/operations/query/test_pagination.py`: no change (nothing tests the removed entries; check
  at review).

## 5.2 Named `order_by`, `result_offset`, `result_record_count`

Three code commits, in order, each through its own review and tests: the F8 refactor, the F9
fix, then the named params.

**Code: refactor (F8, behavior unchanged)**
- **`base.py`:** `_resolve_field_names` as in F8, parsing exactly as today (a str is stripped as a
  whole and split; list items are stripped). `_resolve_out_fields` delegates to it.
- **`statistics.py`:** the stat-field check calls `_resolve_field_names`; `group_by` uses its list
  directly instead of splitting `_resolve_out_fields`' string.
- **`distinct.py`:** `_resolve_distinct_fields` checks the OID against `_resolve_field_names`'
  list and still returns the joined string that `feature_params` needs.

**Code: fix (F9)**
- **`_resolve_field_names`** strips every name after splitting a str: `"A, B"` → `["A", "B"]`.

**Code: named params**
- **`BaseLayer.query`** gains `order_by: str | list[str] | None = None`, `result_offset: int |
  None = None`, `result_record_count: int | None = None`, after `out_sr` (output params together;
  all keyword-only by 5.3), and passes them to `execute` by name. Docstring: `order_by` replaces
  the `<OID> ASC` default; the window wording moves from `**kwargs` to the two window params.
- **`QueryOperation.execute`** takes the three by name and resolves them (resolve convention):
  - `async _resolve_order_by(order_by) -> str | None` (F3):
    1. `None` → `None` (the `<OID> ASC` default applies).
    2. A str is split on commas; each entry is stripped and split on whitespace into a name and
       an optional direction.
    3. Raises `InvalidParameterError` on: an empty str/list or empty entry; a non-str entry; more
       than two tokens; a direction other than `ASC`/`DESC` (case-insensitive).
    4. `await self._resolve_field_names(names)`; `"*"` fails here as an unknown field.
    5. Returns `"NAME DESC,OBJECTID ASC"`-style: direction upper-cased, kept only when given.
  - `_resolve_window(result_offset, result_record_count) -> dict`: `result_offset` an `int` ≥ 0,
    `result_record_count` an `int` ≥ 1 (`bool` rejected), else `InvalidParameterError`; returns
    the ESRI keys for the values given. No `maxRecordCount` check (F4).
- **`_build_params`** gains `order_by: str | None` and `window: dict`, merged after `extra`, so a
  named value always wins; `orderByFields` defaults only when neither is given. The `int()` cast
  stays for the raw window keys.
- **`_validate_extra`** gains the three values and adds `order_by`/`orderByFields`,
  `result_offset`/`resultOffset`, `result_record_count`/`resultRecordCount` to the duplicates
  table ("Pass either X or the Y kwarg, not both").
- **Pagination:** unchanged; `fetch_pages` reads the window from the built params.

**Tests**
- Refactor: `tests/operations/query/test_base.py::TestResolveOutFields`, `test_statistics.py`
  and `test_distinct.py` stay green unchanged. New `TestResolveFieldNames` (list and str forms,
  `"*"` rejected, unknown and case-mismatched names), parametrized with `ids=`.
- Fix: `TestResolveFieldNames` gains `"A, B"` and `" A ,B "` str cases; `TestResolveOutFields`
  gains `"OBJECTID, Name"` (`ids=` `string_strips_whitespace_per_item`).
- `test_query.py`: new `TestResolveOrderBy` (async, against `query_op`'s layer fields:
  parametrized valid str/list/direction cases and each invalid case, plus an unknown field) and
  `TestResolveWindow` (sync, no mocks), both with `ids=`. `TestValidateExtra`: three cases added
  to the duplicates parametrization. `TestBuildParams`: named values placed and winning over the default,
  parametrized.
- `test_base.py::TestQuery`: the delegate-all-args and default-args expectations include the
  three params.

## 5.3 Keyword-only params after `where`, with a positional shim

**Code**
- **`services/layers/_deprecations.py`** (new): `deprecate_positional(*names)`, a decorator for an
  async method whose first parameter after `self` stays positional:
  - `wrapper(self, *args, **kwargs)`: the first arg is `where`; the rest map onto `names` in
    order.
  - More than `len(names)` extra positionals → `TypeError` worded like Python's (`query() takes
    from 1 to 6 positional arguments but N were given`).
  - A name given both positionally and by keyword → `TypeError` (`query() got multiple values for
    argument 'out_fields'`).
  - Any mapped positional → one `DeprecationWarning` (F6): `"Passing out_fields, return_geometry
    to query() positionally is deprecated and will be removed in 2.0; pass them by keyword."`
  - Typed with `ParamSpec`, so type checkers see the real signature (and flag legacy positional
    calls statically).
- **`BaseLayer.query`**: `@deprecate_positional("out_fields", "return_geometry", "out_sr",
  "apply_coded_values")`; signature becomes `query(self, where="1=1", *, out_fields=None, ...)`.
  Docstring gains a `Warns:` section; `Raises:` gains the two `TypeError`s.

**Tests**
- New `tests/services/layers/test_deprecations.py::TestDeprecatePositional`, against a small
  decorated dummy coroutine in `tests/helpers.py`, so it doesn't need a layer:
  - 1–4 positionals map to their names and warn naming them (parametrized, `ids=`).
  - No positionals beyond `where` → no warning (`warnings.catch_warnings` +
    `simplefilter("error")`).
  - Too many positionals → `TypeError`; positional + keyword duplicate → `TypeError`.
  - The warning's `filename` is the test file (proves `stacklevel`).
  - `inspect.signature` of the decorated function shows the keyword-only params.
- `test_base.py::TestQuery`: one test that a legacy positional call (`query("1=1", ["A"],
  False)`) warns and still delegates `out_fields=["A"], return_geometry=False`.

## 5.4 `DeprecationWarning` for raw kwargs that have a named replacement

**Code**
- **`_deprecations.py`**: `warn_replaced_kwargs(kwargs, replacements)`, one warning per call
  (F6) naming each replaced key and its param, e.g. `"These query() kwargs are deprecated and will
  be removed in 2.0: orderByFields → order_by, spatialRel → spatial_rel (simple names, e.g.
  'intersects')."` Called from `BaseLayer.query` with `stacklevel=3` (`query` → wrapper →
  caller); the test for it asserts the warning's `filename`.
- **Replacements** (passed from `BaseLayer.query`, a dict local to it):

  | Raw kwarg | Named replacement |
  |---|---|
  | `outFields` | `out_fields` |
  | `returnGeometry` | `return_geometry` |
  | `outSR` | `out_sr` |
  | `inSR` | `in_sr` |
  | `spatialRel` | `spatial_rel` (simple names) |
  | `relationParam` | `relation_param` |
  | `geometryType` | none needed: inferred from `geometry` |
  | `orderByFields` | `order_by` |
  | `resultOffset` | `result_offset` |
  | `resultRecordCount` | `result_record_count` |

  Other keys don't warn yet (F2).
- Behavior is otherwise unchanged: keys still pass through, or are overwritten for
  `outFields`/`returnGeometry`/`outSR`, as today.
- Docstring: `**kwargs` Arg says it's deprecated, which keys have replacements, and that 2.0
  removes it; `Warns:` gains the item.

**Tests**
- `test_deprecations.py::TestWarnReplacedKwargs`: parametrized over a replaced key, `geometryType`
  and a mix (one warning naming all); an unreplaced key (`resultType`) and no kwargs don't warn.
- `test_base.py::TestQuery`: one test that `query(orderByFields=...)` warns and still forwards the
  kwarg.

## 5.5 CHANGELOG

`Unreleased`:
- `Fixed`: #10. `query()` raises `InvalidParameterError` on response-mode kwargs (list them) and
  names the method to use, instead of returning an empty result or failing with a 400.
- `Fixed`: a comma-separated `out_fields` string with spaces after the commas (`"NAME, STATUS"`)
  no longer raises for an unknown field; each name is stripped, as list items already were. The
  same applies to `distinct()` fields and `statistics()` `group_by`.
- `Added`: `order_by`, `result_offset`, `result_record_count` on `query()`; a `result_record_count`
  above the layer's `maxRecordCount` is filled by paging, as with the raw kwarg.
- `Deprecated`: ESRI unit names for `query(units=...)` (mapped to simple names with a warning). Also: passing `out_fields`, `return_geometry`, `out_sr`, `apply_coded_values`
  positionally, and the raw kwargs that now have named params (list the mapping). Both are removed
  in 2.0. Other raw kwargs keep working for now; 2.0 replaces them with named params.

## Files touched

```
src/archibald/operations/query/base.py           (5.2: _resolve_field_names)
src/archibald/operations/query/statistics.py     (5.2: F8 refactor)
src/archibald/operations/query/distinct.py       (5.2: F8 refactor)
src/archibald/operations/query/query.py          (5.1, 5.2)
src/archibald/operations/query/_pagination.py    (5.1: count_params)
src/archibald/services/layers/_deprecations.py   (new, 5.3, 5.4)
src/archibald/services/layers/base.py            (5.1–5.4)
tests/operations/query/test_base.py              (5.2: TestResolveFieldNames)
tests/operations/query/test_query.py             (5.1, 5.2)
tests/services/layers/test_deprecations.py       (new, 5.3, 5.4)
tests/services/layers/test_base.py               (5.2–5.4)
tests/helpers.py                                 (5.3: decorated dummy coroutine)
CHANGELOG.md                                     (5.5)
```

## Risks

- **Response-mode keys and 5.4:** none are in the replacement table, so a response-mode key
  raises (5.1) without a deprecation warning first. Keep it that way if the table grows.
- **`stacklevel` in async code:** relies on CPython chaining a coroutine's frame to the awaiting
  one. The `filename` assertions in 5.3/5.4 pin it.
- **`create_autospec(FeatureLayer)`** follows `__wrapped__`, so mocks of `query` take the 2.0
  signature. Tests calling a mocked `query` positionally would fail; none do today (check at 5.3).
- **`order_by` is stricter than raw `orderByFields`:** expressions or server-specific syntax
  (anything beyond `FIELD [ASC|DESC]`) are rejected by the named param. The raw kwarg still passes
  them through, unchecked, until 2.0.
- **Long-tail raw kwargs stay silent** until their named params exist (F2). The 2.0 plan must add
  those params in a 1.x minor first, or 2.0 removes them without warning.
