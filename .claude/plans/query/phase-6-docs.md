# Query Phase 6 (docs): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 6 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 5 is merged into `feat/query` (`70ff4a2`). Phase 6 runs on `feat/query-docs`, branched off
`feat/query` at `9c3a3f3` (2026-12-03). `next-minor` has not moved since the trunk was cut.

Bullets are docs only, so the lifecycle is: edit → user review → commit (no tests), except 6.4
(scripts: edit → review → live run → commit). Commits are `docs(...)` per bullet; the smoke scripts
are `chore(scripts)`.

**What exists today:**
- `docs/api/services.md` renders `BaseLayer`, `FeatureLayer`, `MapLayer` with mkdocstrings, so
  `count()`, `ids()`, `extent()`, `distinct()`, `statistics()` and the `supports_*` accessors
  already appear from their docstrings. No page edits needed there.
- `docs/api/models.md` lists `QueryResult`, `FieldsResult`, `ApplyEditsResult`, `EditResultItem`,
  `EditKind`, `EditStatus`. Missing: `ExtentResult`, `StatisticsResult`, `StatisticType`,
  `StatisticTuple` (new), and `AttachmentsQueryResult`, `AttachmentsResult` (pre-existing gap).
- `docs/usage.md` "Querying" (lines 169–278) documents the released 1.x `query()` only: the
  parameter table lists `**kwargs` as pass-through, and the examples use the now-deprecated raw
  kwargs (`orderByFields`, `geometryType`, `spatialRel`, `inSR`).
- `README.md` "Services" lists `query()`, `fields()`, `crs()`, `query_attachments()`;
  "Data Models" shows `QueryResult` only for queries.
- CHANGELOG `Unreleased` has `Added` (count/ids, extent, distinct, statistics, named params),
  `Deprecated` and `Fixed` from Phases 2–5. Phase 1 added nothing (Q17).
- `scripts/smoke_test_*.py` take connection details via `argparse` (`--base-url`,
  `--service-path`, `--username`, ...), use `gis.example.gov` placeholders in the docstring, and
  print PASS/FAIL per check. The two capture scripts to port hardcode City/AGOL URLs and print
  frames rather than checking anything.

## Open questions (settle before the bullet they block)

- **D1 (6.2, 6.3): who documents the spatial filter params? DECIDED 2026-12-03: (a).** `geometry`, `in_sr`, `spatial_rel`,
  `distance`, `units` came from geocode Phase 2 and are already on `next-minor`, with their docs
  and CHANGELOG `Added` entry deferred to geocode 7.2/7.3. But this phase's `Deprecated` entry
  already points `inSR`/`spatialRel`/`relationParam` users at those params, and every mode shares
  them, so the usage section can't describe "the shared filter" without them.
  - **(a) Recommended:** query Phase 6 documents them (usage + a CHANGELOG `Added` entry for the
    filter params on `query()` and every mode) and geocode 7.2/7.3 drops them from its scope. The
    query trunk likely reaches `next-minor` first, and the `Deprecated` entry needs the target to
    exist.
  - (b) Leave them to geocode; the usage section mentions them by name only.
- **D2 (6.1): fill the pre-existing `models.md` gap? DECIDED 2026-12-03: yes** (overrides the recommendation below). (`AttachmentsQueryResult`,
  `AttachmentsResult`)? Recommended: no, out of scope; note it for geocode 7.2, which rewrites the
  same page.
- **D3 (6.4): one script per mode or one script for all modes? DECIDED 2026-12-03: one script.** Recommended: one
  `smoke_test_query_modes.py` with a check per mode, matching `smoke_test_query_paging.py`'s CLI,
  plus `--layer-id` and optional field args. The capture scripts' layer-specific cases (joined CIS
  layer, AGOL `having`) become `--` options or stay out, since the repo scripts must not hardcode
  City URLs.

- **D4 (6.1): the four pre-existing griffe `**kwargs` warnings.** Recommended: leave them; 2.0
  removes `query()`'s `**kwargs` anyway.

## Bullets

### 6.1 `docs/api` pages
- `models.md`: add `ExtentResult` and `StatisticsResult` after `QueryResult`, and
  `StatisticType` / `StatisticTuple` (mkdocstrings renders module attributes; check the alias
  docstrings render, and add one if missing).
- `services.md`: no change; verify the new methods render with `uv run mkdocs build`.
- `mkdocs build --strict` already fails before this phase: griffe warns about unannotated
  `**kwargs` (`client.py:188`, `:212`; `layers/base.py:419`, `:568`). Bar for this phase: no
  *new* warnings (D4).

### 6.2 `docs/usage.md` querying section
Rewrite "Querying" around the modes:
1. Intro: one method per response mode, table (method → returns → one-line purpose), all sharing
   the filter params.
2. **Filtering** (shared): `where` positional, then `geometry` / `in_sr` / `spatial_rel` /
   `relation_param` / `distance` / `units` (scope per D1). Note that AGOL honors `relation` and
   `disjoint` only for counts, so use `count()` there.
3. **Features: `query()`**: parameter table rewritten for named params (`out_fields`,
   `return_geometry`, `out_sr`, `order_by`, `result_offset`, `result_record_count`,
   `apply_coded_values`); managed params (`f`, default OID ordering); pagination/window; raw
   kwargs → short note that the remaining ones still pass through, and that response-mode keys
   raise. Existing "Converting results" and "Coded-value domain translation" kept.
4. **`count()` and `ids()`**, **`extent()`** (`ExtentResult`, null-geometry count caveat,
   `to_shapely()`), **`distinct()`** (paging vs raise on Enterprise), **`statistics()`** (named
   aggregation, percentiles, `group_by` / `having`, `to_frame()`).
5. A short **Deprecations** callout: keyword-only params after `where`, and the raw kwarg →
   named param mapping (link to CHANGELOG).
Every example calls with keywords after `where`.

### 6.3 README and CHANGELOG
- README "Services": add `count()`, `ids()`, `extent()`, `distinct()`, `statistics()`;
  "Data Models": add short `ExtentResult` and `StatisticsResult` snippets; fix the `query()`
  examples to positional `where` if they read oddly.
- CHANGELOG: read `Unreleased` end to end for consistency of terms and ordering; add the filter
  params entry if D1 = (a). Confirm Phase 1 needs nothing.

### 6.4 Smoke scripts
Per D3. Read-only. Checks (each PASS/FAIL against ground truth from a raw request or from
`query()`):
- `count()` equals `len(ids())` equals the raw `returnCountOnly`.
- `ids()` is sorted ascending and empty for `where="1=0"`.
- `extent()` bounds contain every returned feature; empty for `1=0`.
- `distinct(field)` equals the unique values of `query(out_fields=[field])`.
- `statistics()` count/min/max match pandas over `query()`, grouped and ungrouped; percentile runs
  when `supports_percentile_statistics()` (and is skipped, not failed, otherwise).
Then a live run against City FS/MS and AGOL before committing.

### 6.5 Merge `feat/query` → `next-minor`
After 6.1–6.4 merge into `feat/query`: full suite (`uv run pytest`, plus `--trio`), `mkdocs build`
with no new warnings, merge `--no-ff`, log it. No PR (PRs only `next-minor` → `main`).
