# Query Phase 7 (capability classes): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 7 only. The overview, decision log
> (Q-entries) and progress log are in `.claude/plans/query-plan.md`. Resume at the first bullet
> below that isn't checked in query-plan.md §7.

## Context

Phase 6 (6.1–6.5) is merged into `feat/query` (`ba59d84`). Before the trunk merges into
`next-minor` (moved from 6.6 to 8.6), Phase 7 replaces the per-flag `supports_*` accessors with
three parsed capability classes (Q12, amended 2026-12-04). Branch: `feat/query-capabilities`,
off `feat/query`.

**Why before the merge:** 8 of the 17 layer accessors are unreleased. They can be removed now; once
they're released, removing them takes a deprecation cycle. The 9 released ones are deprecated
here and removed in 2.0.

- **Accessors today (17 on layers):**

  | Accessor | Metadata source | Released | Becomes |
  |---|---|---|---|
  | `BaseLayer.supports_query` | `"query"` in `capabilities` | 1.3.1 | `QueryCapabilities.query`, deprecated |
  | `BaseLayer.supports_distinct` | adv `supportsDistinct` | no | `QueryCapabilities.distinct`, removed |
  | `BaseLayer.supports_having_clause` | adv `supportsHavingClause` | no | `.having_clause`, removed |
  | `BaseLayer.supports_pagination_on_aggregated_queries` | adv `supportsPaginationOnAggregatedQueries` | no | `.pagination_on_aggregated_queries`, removed |
  | `BaseLayer.supports_percentile_statistics` | adv `supportsPercentileStatistics` | no | `.percentile_statistics`, removed |
  | `BaseLayer.supports_query_with_distance` | adv `supportsQueryWithDistance` | no (geocode, on `next-minor`) | `.query_with_distance`, removed |
  | `BaseLayer.supports_returning_query_extent` | adv `supportsReturningQueryExtent` | no | `.returning_query_extent`, removed |
  | `BaseLayer.supports_statistics` | adv `supportsStatistics` | no | `.statistics`, removed |
  | `BaseLayer.supported_spatial_relationships` | `supportedSpatialRelationships` | no (geocode, on `next-minor`) | `.spatial_relationships`, removed |
  | `BaseLayer.supports_attachments` | `hasAttachments` | 1.3.1 | `AttachmentCapabilities.enabled`, deprecated |
  | `BaseLayer.supports_query_attachments` | adv `supportsQueryAttachments` | 1.3.1 | `.query`, deprecated |
  | `BaseLayer.supports_query_attachments_count_only` | adv `supportsQueryAttachmentsCountOnly` | 1.3.1 | `.query_count_only`, deprecated |
  | `BaseLayer.supports_query_attachments_order_by_fields` | adv `supportsQueryAttachmentsOrderByFields` | 1.3.1 | `.query_order_by_fields`, deprecated |
  | `FeatureLayer.supports_apply_edits` | `"editing"` in `capabilities` | 1.3.1 | `EditCapabilities.apply_edits`, deprecated |
  | `FeatureLayer.supports_update` | `"update"` in `capabilities` | 1.3.1 | `.update`, deprecated |
  | `FeatureLayer.supports_rollback_on_failure` | `supportsRollbackOnFailureParameter` | 1.3.1 | `.rollback_on_failure`, deprecated |
  | `FeatureLayer.supports_async_apply_edits` | `advancedEditingCapabilities.supportsAsyncApplyEdits` | 1.3.1 | `.async_apply_edits`, deprecated |

  `geometry_type()`, `max_record_count()`, `objectid_field()` and the other metadata accessors
  are layer facts, not capabilities, and stay.
- **Internal callers:** `_resolve_query_filter`, `_check_filter_capabilities`,
  `_check_{extent,distinct,statistics}_capabilities`, `fetch_aggregate_pages` (query);
  `BaseLayer.query_attachments` and `QueryAttachmentsOperation` (attachments);
  `FeatureLayer.apply_edits`, the attachment add/update/delete guards and `ApplyEditsOperation`
  (edits). After Phase 7, none of them
  calls a deprecated accessor.
- **`feat/geocode`** calls `supports_query_with_distance` and `supported_spatial_relationships`
  only in `_check_filter_capabilities` and its tests, the same code as on `next-minor`, which
  this trunk already reworked. Expect `test_base.py` conflicts when geocode next merges
  `next-minor`; take `next-minor`'s side.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(layers): ...`, `refactor(query): ...`, `test(...): ...`, `docs(...): ...`).

## Decisions (all approved 2026-12-04)

- **K1. The 8 unreleased accessors are removed**, not kept as wrappers.
- **K2. The 9 released accessors are deprecated** (amended by the user 2026-12-04, from "leave
  until 2.0"). Each becomes a one-line read of its class field plus a `DeprecationWarning` naming
  the replacement. They're removed in 2.0.
- **K3. `spatial_relationships: frozenset[str] | None`**: the class is frozen, so the set is too.
  `None` still means "not advertised", which the filter check treats as "all allowed". The type
  change is unreleased, so it's free.
- **K4. New capability flags become class fields**, never new `supports_*` methods (amends Q12).
- **K5. three accessors, not one composite.** `BaseLayer.query_capabilities()`,
  `BaseLayer.attachment_capabilities()` and `FeatureLayer.edit_capabilities()`, each async and
  built from the cached metadata with no extra request.
  - Rejected: one `capabilities() -> LayerCapabilities(query=, attachments=, edit=)`. Map layers
    would carry `edit=None`, and every caller would await the whole bundle to read one flag.
- **K6. one module, `models/capabilities.py`**, holding all three frozen dataclasses,
  each with `from_metadata(metadata: dict) -> Self`. Exported from `archibald.models` and the top
  level, like `ExtentResult`. Field names drop the `supports_` prefix because the class name
  carries it.
- **K7. parse `capabilities` as a set** (`{c.strip().lower() for c in
  s.split(",")}` via a private `_capability_set` in the module). Today's substring checks
  (`"query" in caps.lower()`) would match a hypothetical `QueryX`. No real server string differs
  between the two, so it isn't a behavior change; it's just the shape both `QueryCapabilities`
  and `EditCapabilities` need.
- **K8. attachment field names:** `enabled` (`hasAttachments`), `query`,
  `query_count_only`, `query_order_by_fields`. The query flags live under
  `advancedQueryCapabilities` in the metadata but belong with attachments by topic.
- **K9. edit fields are only the four in use:** `apply_edits` (`Editing`), `update`,
  `rollback_on_failure`, `async_apply_edits`. No `create`/`delete`/`sync` until something reads
  them.
- **K10. the deprecation mechanism is `typing_extensions.deprecated`.** It emits the
  runtime `DeprecationWarning` and makes Pylance strike through the call. `warnings.deprecated`
  is 3.13+, and the project supports 3.12. `typing_extensions` already comes in through pydantic;
  add it as a direct dependency since we'd import it.
  - Check before 7.2: the decorator wraps an `async def` correctly (`typing_extensions` ≥ 4.12
    marks the wrapper as a coroutine function), and `stacklevel` points at the caller, using a
    `filename` test like 5.3's on asyncio and trio.
  - Fallback: a `deprecated_accessor(replacement)` decorator in
    `services/layers/_deprecations.py` beside `deprecate_positional`.
- **K11. `GeocodeService` is out of scope.** Its four `supports_*` are unreleased and
  live on the geocode trunk. `supports_batch_geocode` also derives from `max_batch_size`, not a
  flag. Add a note to geocode-plan.md proposing a `GeocodeCapabilities` there for consistency,
  without deciding it here.

## Current state (`feat/query` @ `a97f102`)

- Accessors as in the table above, each reading `_get_layer_metadata()` (cached).
- `tests/helpers.py::make_layer_metadata` builds `capabilities` + 6 `advancedQueryCapabilities`
  flags + `geometry_type`; `queryable_layer` (conftest) uses it. Layer query tests drive
  capabilities through metadata, not patched accessors (2.2 refactor).
- Edit and attachment tests still patch accessors: `test_feature_layer.py` (`supports_attachments`
  ×7, `supports_rollback_on_failure` ×4, `supports_async_apply_edits` ×4, `supports_update` ×3,
  `supports_apply_edits` ×3), `test_apply_edits.py` (`supports_async_apply_edits` ×5),
  `conftest.py` (`supports_apply_edits` ×2), `test_base.py` (`supports_query_attachments*`).

## 7.1 Capability models

**Code**
- **`models/capabilities.py`**:
  ```python
  @dataclass(frozen=True)
  class QueryCapabilities:
      query: bool
      distinct: bool
      having_clause: bool
      pagination_on_aggregated_queries: bool
      percentile_statistics: bool
      query_with_distance: bool
      returning_query_extent: bool
      statistics: bool
      spatial_relationships: frozenset[str] | None

      @classmethod
      def from_metadata(cls, metadata: dict) -> QueryCapabilities: ...

  @dataclass(frozen=True)
  class AttachmentCapabilities:
      enabled: bool
      query: bool
      query_count_only: bool
      query_order_by_fields: bool
      ...

  @dataclass(frozen=True)
  class EditCapabilities:
      apply_edits: bool
      update: bool
      rollback_on_failure: bool
      async_apply_edits: bool
      ...
  ```
  - Missing keys → `False` (and `None` for `spatial_relationships`), same as the accessors.
  - Class docstrings name the metadata key behind each field (the ESRI name is what users search
    for).
- Exports: `archibald.models` and the top-level package; `docs/api/models.md` in 7.5.

**Tests**
- `tests/models/test_capabilities.py`: `from_metadata` per class, parametrized over a flag
  present/`true`, present/`false`, absent (ids). `capabilities` string parsing: case, spaces,
  substring non-match (K7). `spatial_relationships` absent → `None`, present → `frozenset`. No
  mocks.
- `tests/helpers.py`: no change here.

## 7.2 `QueryCapabilities` wired in

**Code**
- `BaseLayer.query_capabilities() -> QueryCapabilities`:
  `QueryCapabilities.from_metadata(await self._get_layer_metadata())`.
- Internal callers read it: `_resolve_query_filter` (`query`), `_check_filter_capabilities`
  (`spatial_relationships`, `query_with_distance`), `_check_extent_capabilities`,
  `_check_distinct_capabilities`, `_check_statistics_capabilities`, `fetch_aggregate_pages`
  (`pagination_on_aggregated_queries`). Each check awaits it once.
- Remove the 8 unreleased accessors (K1).
- `supports_query` becomes deprecated (K2, K10). This bullet sets up the deprecation mechanism
  that 7.3 and 7.4 reuse.

**Tests**
- `test_base.py`: accessor tests for the removed 8 go away (covered by 7.1). `TestResolveQueryFilter`
  and the mode capability tests keep their assertions; they're metadata-driven already.
  `query_capabilities()` delegation: one test that it reflects `make_layer_metadata`.
- `test_pagination.py`: `fetch_aggregate_pages` tests patch `supports_pagination_on_aggregated_queries`
  today; switch them to layer metadata (or patch `query_capabilities` with an autospec'd
  instance).
- Deprecation: `supports_query` warns with the replacement in the message
  (`pytest.warns(DeprecationWarning, match="query_capabilities")`) and returns the field's value;
  the `filename` check for `stacklevel`.

## 7.3 `AttachmentCapabilities` wired in

**Code**
- `BaseLayer.attachment_capabilities() -> AttachmentCapabilities`.
- Callers: `query_attachments` (`query`, `query_count_only`), `QueryAttachmentsOperation`
  (`query_order_by_fields`), `FeatureLayer` attachment edits (`enabled`).
- `supports_attachments`, `supports_query_attachments`, `supports_query_attachments_count_only`,
  `supports_query_attachments_order_by_fields` deprecated.

**Tests**
- `test_feature_layer.py` / `test_base.py` / `tests/operations/test_query_attachments.py`: swap
  accessor patches for metadata or an autospec'd `attachment_capabilities`. If the swap needs a
  metadata builder, extend `make_layer_metadata` with `has_attachments` and the three query
  flags (default `True`, so existing callers are unaffected) rather than adding a second builder.
- Deprecation tests for the four, parametrized (ids = accessor names).

## 7.4 `EditCapabilities` wired in

**Code**
- `FeatureLayer.edit_capabilities() -> EditCapabilities`.
- Callers: `apply_edits` (`apply_edits`, `rollback_on_failure`, `async_apply_edits`), attachment
  updates (`update`), and `ApplyEditsOperation` (`async_apply_edits`; check whether it can take
  the resolved flag from the layer instead of reading the accessor itself).
- The four edit accessors deprecated.

**Tests**
- `test_feature_layer.py`, `test_apply_edits.py`, `conftest.py`: as 7.3. `make_layer_metadata`
  gains `supports_rollback_on_failure` / `supports_async_apply_edits` if needed (default
  `True`), with `capabilities` already a param.
- Deprecation tests for the four, parametrized.

## 7.5 Docs

- `docs/api/models.md`: the three classes.
- `docs/usage.md`: "Checking capabilities" (attachments, line ~633) uses
  `attachment_capabilities()`. The statistics paragraph (line ~459) uses
  `query_capabilities()`. Add a short capabilities subsection under Querying, with
  `print(await layer.query_capabilities())` as the one-shot inspection example. No deprecation
  callout (6.2's rule: docs show only the current API).
- README: check for accessor mentions.

## 7.6 CHANGELOG

`Unreleased`:
- `Added`: `QueryCapabilities`, `AttachmentCapabilities`, `EditCapabilities` and their
  accessors.
- `Deprecated`: the 9 released accessors, each with its replacement field (removed in 2.0).
- Rewrite the unreleased entries that name the removed accessors (spatial filters, `extent()`,
  `distinct()`, `statistics()`) to name `QueryCapabilities` fields instead.

## Files touched

```
src/archibald/models/capabilities.py               (new, 7.1)
src/archibald/models/__init__.py, src/archibald/__init__.py  (7.1)
src/archibald/services/layers/base.py              (7.2, 7.3)
src/archibald/services/layers/feature_layer.py     (7.3, 7.4)
src/archibald/services/layers/_deprecations.py     (7.2, only on the K10 fallback)
src/archibald/operations/query/_pagination.py      (7.2)
src/archibald/operations/query_attachments.py      (7.3)
src/archibald/operations/apply_edits.py            (7.4)
pyproject.toml                                     (7.2: typing_extensions, K10)
tests/models/test_capabilities.py                  (new, 7.1)
tests/... per bullet; tests/helpers.py (make_layer_metadata), tests/conftest.py
docs/api/models.md, docs/usage.md, README.md       (7.5)
CHANGELOG.md                                       (7.6)
```

## Risks

- **Mock churn in the edit and attachment tests** (about 30 accessor patches). The swap to
  metadata-driven layers is the fix the 2.2 refactor already applied to query tests. If an
  autospec'd capability instance ends up simpler than metadata for a test, use it; don't build
  a second metadata builder.
- **Deprecated accessors called internally** would warn on user code paths. Guard: run the
  suite with `-W error::DeprecationWarning` once at the end of 7.4, or add a
  `filterwarnings = ["error::DeprecationWarning:archibald"]` check. Decide at 7.2 review.
- **`typing_extensions.deprecated` on async methods** (K10) is unverified here; the fallback is
  local and small.
- **Geocode merge conflicts** (Context). Mechanical, but note in geocode-plan.md's progress log
  when 7.2 lands.
