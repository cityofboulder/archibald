# 1.6.0 Phase 8 (hash-field): detailed plan

> **For future chats:** the plan for Phase 8 only. The overview and progress log are `.claude/plans/1.6-plan.md`.
> Resume at the first unchecked Phase 8 bullet there.

## Context

`upsert` and `sync` send every matched row as an update, changed or not (Phase 0 discovery, item 2). A caller that
keeps a content hash per row on the layer could skip the unchanged ones. Phase 8 adds an optional `hash_field`:
archibald compares the row's hash with the feature's and leaves equal ones out of the update. archibald never
computes a hash.

- **Branch:** `feat/1.6-hash-field`, cut from the trunk `feat/1.6` at `b904e36`.
- **Public API:** `upsert(..., hash_field=None)` and `sync(..., hash_field=None)` (new keyword). `None` behaves as
  today.
- **Per bullet:** code → review → tests → review → commit when told.

| Bullet | Does |
|---|---|
| 8.1 | `hash_field` keyword; `_resolve_hash_field` validates and converts it |
| 8.2 | Lookup reads the hash; `_diff` drops unchanged matched rows |
| 8.3 | Docstrings, `docs/usage.md` § Skipping unchanged rows, CHANGELOG `### Added` |

## Decisions

- **H1. Keyword-only `hash_field: str | None = None` on `upsert` and `sync`,** after `key_fields`, passed to
  `_diff(df, key_fields, hash_field=..., find_deletes=...)`. Alternative: a frame-level option on `apply_edits`;
  set aside, since only the matching methods know which feature a row is.
- **H2. Validated in a new `_resolve_hash_field(df, hash_field, key_fields)`, not in `_resolve_keys`.** One
  resolver per input. It returns the converted incoming hashes (H4) and runs in `_diff` right after
  `_resolve_keys`, before any query. Alternative: extend `_resolve_keys` as first sketched; it would then return
  two things and mix two inputs.
- **H3. Raises `InvalidParameterError` when `hash_field`:**
  - is not a column of `df`;
  - is one of `key_fields`;
  - is not an editable field of the layer (`fields.filter(editable=True)`, the writer's rule). Otherwise the
    write drops the column with a warning, the hash is never stored, and every row updates on every run;
  - is not a String field (H4).
- **H4. String fields only; both sides compared as the write sends them.** Incoming values go through
  `canonicalize_hashes` in `serializers/_keys.py`, beside `canonicalize_keys`, so `123` and `"123"` are equal. It
  converts with the field's write coercer and lists problems without raising; `_resolve_hash_field` raises. A hash
  longer than the field raises: it would be stored truncated and never match again. Layer values come back as strings already.
  Alternative: any type compared with `astype(str)`; set aside, since an integer column holding nulls reads as
  float (`"123.0"` vs `"123"`), and hex digests are strings anyway.
- **H5. A matched row is an update when its hash is null, the feature's is null, or they differ.** The null
  checks are explicit. A null on the layer backfills the hash; a null in `df` always updates. Matched rows with
  equal hashes are dropped. Adds, deletes and the multiple-match and unmatched-key checks are unchanged.
- **H6. Lookup:** `hash_field` is appended to `out_fields` for both `_query_keys` and `sync`'s full read. Deletes
  keep their columns (OBJECTID, then key fields).
- **H7. Writes carry the hash** as an ordinary editable column of `df`; no code. When nothing is left to send,
  `ApplyEditsOperation.execute` already returns an empty result without a request (`operations/apply_edits.py`).
- **H8. No new result field (UP5).** The guide gives the count: `len(df) - len(result.add_results) -
  len(result.update_results)`.
- **H9. CHANGELOG `### Added`:** one sentence, linking § Skipping unchanged rows.

## Where we stand (`feat/1.6` @ `b904e36`, Phase 7 done)

- `upsert` and `sync` (`services/layer.py`) recode domains, call `_diff`, then `apply_edits` with empty frames as
  `None`.
- `_diff` calls `_resolve_keys`, builds `out_fields = [oid, *keys]`, reads features (`_query_keys`, or a full
  `query()` for `sync`), matches on converted keys with an inline join, then runs `_check_multiple_matches` and
  `_check_unmatched_keys`. `updates` is `df.loc[matched]` with the OBJECTID set from `pairs`.
- `_coerce_string` keeps nulls as `None` and reports values over the field's length as `truncated`.
- Tests: `TestResolveKeys`, `TestUpsert`, `TestSync`, `TestDiff`, `TestQueryKeys` in `tests/services/test_layer.py`.

## 8.1 Signature and `_resolve_hash_field`

`hash_field` on `upsert` and `sync`, passed to `_diff` (H1). `_resolve_hash_field` in Private methods,
alphabetical before `_resolve_keys`: returns `None` when `hash_field` is `None`, else the converted
incoming hashes on df's index (H3, H4). `canonicalize_hashes` converts and lists over-length hashes (H4).

Tests (`TestResolveHashField`): `None` returns `None`; each H3 case and the over-length case raises with a matching
message (parametrized, with `ids=`); integer and string hashes convert to equal strings, nulls kept.

## 8.2 Lookup and diff

`_diff` adds `hash_field` to the read (H6) and keeps only changed matched rows (H5). `_query_keys`' `out_fields`
docstring gains the hash field.

Tests (`TestDiff`, `TestUpsert`, `TestSync`):
- An equal hash drops the row; a different hash updates it (parametrized with nulls on either side or both).
- The lookup's `out_fields` ends with `hash_field`; the update sent carries the incoming hash.
- `sync` with `hash_field` still adds and deletes; deletes keep OBJECTID and key fields only.
- Every row unchanged: `upsert` sends no `applyEdits` request.
- Validation runs before any query.

## 8.3 Docs

Docstrings of `upsert`, `sync` and `_diff`. `docs/usage.md`: a `### Skipping unchanged rows` section after § Key
fields: the caller computes and stores the hash; String fields only; null rules; the editable rule; only columns in
the hash count as changes (geometry included); the unchanged-count recipe (H8). CHANGELOG per H9.

**Done when (each bullet):** its tests pass, pyright and Pylance are clean on the changed files, and the full suite
passes before commit.

## Out of scope

- Computing the hash in archibald.
- An `unchanged` field on `ApplyEditsResult` (UP5).
- Hash fields of types other than String.
