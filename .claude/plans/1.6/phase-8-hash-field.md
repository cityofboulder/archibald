# 1.6.0 Phase 8 (hash-field): design, rev 0

> **For future chats:** the `hash_field` design from the upsert plan, moved here when the 1.6.0 plans were
> merged (2026-12-17). Overview: `.claude/plans/1.6-plan.md`. Rewrite into the phase format (decisions, current
> state, bullets with Code / Tests / Done when) when the phase starts; it builds on Phase 6.

Branch `feat/1.6-hash-field`, built on Phase 6.

1. **Signature:** `upsert(df, key_fields, *, hash_field: str | None = None, ...)`, and the same for `sync`. `None` keeps Phase 6's behaviour exactly.
2. **Validation in `_resolve_keys`:** it raises `InvalidParameterError` when `hash_field`:
   - is not a column of `df`;
   - is in `key_fields`;
   - is not an **editable** field of the layer. Without that check, the serializer would drop the column with a warning, the hash would never be stored, and every row would update on every run.
3. **Lookup:** add `hash_field` to `out_fields`.
4. **Diff:**
   - Adds are unchanged.
   - Updates are matched rows where `incoming.isna() | existing.isna() | (incoming.astype(str) != existing.astype(str))`.
   - The null checks have to be explicit. `astype(str)` turns NaN into `"nan"` on both sides, which would wrongly count as equal.
   - A null on the layer backfills the hash. A null in the source is never skipped.
   - Matched rows with equal hashes are dropped. Deletes (under `sync`) are unchanged.
5. **Writes carry the hash.** `hash_field` is an ordinary column of `df`, so adds and updates write it. This needs no code, only a test.
6. **All rows unchanged:** `apply_edits` already returns an empty `ApplyEditsResult` without a request (`operations/apply_edits.py`). Test that no `applyEdits` request is sent.
7. **Docs:**
   - `docs/usage.md`: a "Skipping unchanged rows" subsection under Editing. It covers the caller-computed hash, the null rules, the editable-field rule, the unchanged-count recipe from UP5, and a warning that **only columns in the hash count as changes** (geometry included).
   - CHANGELOG `### Added`.

### Tests

- A hash that differs gives an update, and an equal hash isn't sent.
- A null hash on the layer, in the source, or on both sides gives an update.
- These raise `InvalidParameterError` with a matching message: `hash_field` missing from `df`, equal to a key field, or not editable on the layer. Each check runs before any query.
- The lookup's `out_fields` includes `hash_field`, and the update payload includes the incoming hash.
- `sync` with `hash_field` still adds and deletes.
- When every row is unchanged, `upsert` makes no `applyEdits` request.
