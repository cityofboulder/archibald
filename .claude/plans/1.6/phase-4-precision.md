# 1.6.0 Phase 4 (field precision and key rounding): detailed plan, rev 2

> **For future chats:** this is the detailed plan for Phase 4 only. The overview, the decision log
> (R16, UP, DC, TR) and the progress log are in `.claude/plans/1.6-plan.md`. Resume at the first
> bullet below that isn't checked in the overview's § Phases.

## Context

R16-1 brings field precision into 1.6.0 for one purpose: upsert's canonical keys must equal what the
server stores, or a key with milliseconds never matches after its first write and is re-added on
every run (Phase 0, F10 / J). Phase 0 settled what the server stores:

| Field | Stored | Predicted by |
|---|---|---|
| Date, `"precision": 1` | ms kept (AGOL; Enterprise run 5) | layer metadata |
| Date, no `precision` key | nearest second, half up; `23:59:59.5` → next day | layer metadata (key absent) |
| TimeOnly | AGOL ms kept; Enterprise nearest second, half up, `23:59:59.5` → `00:00:00` | nothing |
| DateOnly, TimestampOffset | as sent | — |

R16-1 (user, 2026-12-17): writes go as given; only keys round; Date keys round by the field's
precision, TimeOnly keys always.

Who consumes it:
- 6.3 `_canonical_keys` (incoming keys) and 6.5 (layer keys), which call the rounding after the
  `to_esri` coercers, beside the D2 (Single) and D3 (TimestampOffset) adjustments;
- callers reading `layer.fields()` who want to know whether a Date field keeps milliseconds (4.1).

- **Branch:** `feat/1.6-precision`, cut from the trunk `feat/1.6`; merges back into it. Runs
  alongside Phase 5 (`feat/1.6-temporal-reads`); see Risks for the shared test file.
- **Private code only** (S1): two functions in `serializers/_temporal.py`. No public API, no
  `models/` change.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(serializers): ...`, then `test(serializers): ...`; `docs(usage): ...`).

## Findings while planning (checked 2026-12-17 on `6c327f6`)

- **F-a. `layer.fields()` already exposes `precision`.** `Layer.fields()` wraps the metadata's
  field dicts unchanged (`services/layer.py:238`), so `"precision": 1` is in `fields.fields` and in
  `fields.to_frame()` as a `precision` column (NaN where the key is absent).
- **F-b. Query responses never carry `precision`.** In every Phase 0 capture
  (`discovery/temporal-reads/raw/*_capture.json`) the key appears in the layer metadata and in no
  query, statistics, group-by or distinct `fields` list, including on the AGOL and Enterprise run 5
  fields that have it. So `QueryResult.fields` and `StatisticsResult.fields` can't tell a
  millisecond field from a whole-second one. Precision must come from the layer metadata.
- **F-c. pandas rounds half to even.** `Series.dt.round("s")` gives `:30.5` → `:30` and
  `:31.5` → `:32`; the server gives `:31` and `:32`. Integer arithmetic is needed (S3).
- **F-d. Canonical forms the rounding receives** (the `to_esri` coercers' output): Date → object
  Series of `int` epoch ms or `None` (`epoch_ms`, `_temporal.py:189`); TimeOnly → `"HH:MM:SS"` or
  `"HH:MM:SS.fff"`, null where unconvertible (`render_time_only`, `_temporal.py:103`).
- **F-e. `_temporal.py` has no mirror test file;** its helpers are tested through the coercers in
  `tests/serializers/test_coercions.py`.

## Decisions (accepted 2026-12-17)

- **S1: no new public accessor; `layer.fields()` precision is documented, not added.**
  - Options:
    - (a) Document the existing `precision` key (F-a) in `### Inspecting fields`, with the
      query-result caveat (F-b). No code.
    - (b) `FieldsResult.precision_map -> dict[str, int]`, the fields carrying the key, as
      `domain_maps` omits fields without a domain. On `QueryResult.fields` it's always empty (F-b),
      which reads as "no field keeps ms".
    - (c) A normalized answer, such as `FieldsResult.stores_milliseconds(field) -> bool`: wrong on
      every query result (F-b), and silent about TimeOnly, which nothing predicts.
  - **Accepted (a).** The value is already in the result; a property adds a name for
    `f.get("precision")` and can't fix F-b. The one internal reader (6.3) reads the layer's own
    metadata. This amends R16-1's "`layer.fields()` reports each field's precision" (it already
    does) and the overview's § Versioning line ("precision goes under `### Added`"): there's no
    entry (S5).
- **S2: two rounding primitives in `_temporal.py`; the field rule lives in 6.3.**
  - `round_epoch_ms(ms: pd.Series) -> pd.Series` and `round_time_only(text: pd.Series) -> pd.Series`,
    beside `epoch_ms` and `render_time_only`, whose output they take.
  - Which fields round (Date without `"precision": 1`, TimeOnly always) is decided in 6.3's
    `_canonical_keys`, beside D2 and D3, so every post-coercer key adjustment is in one place
    (UP2's "two adjustments" become three). 6.3 reads the field dicts from `self.fields()`, never
    from a query result (F-b).
  - Options: (a) as above; (b) one dispatcher `round_keys(values, field)` here, taking the field
    dict; (c) fold all of it into 6.3 and drop 4.2.
  - **Accepted (a).** `_temporal.py` stays free of field dicts (it parses and renders values);
    (b) splits the key adjustments across two modules; (c) works too, but Phase 6 is already the
    largest phase and the primitives are testable on their own now.
- **S3: half up by integer arithmetic.**
  - Date: `(ms + 500) // 1000 * 1000` on the non-null `int`s; `None` stays `None`; object dtype
    kept, as `epoch_ms` returns.
  - TimeOnly: parse `"HH:MM:SS[.fff]"` to ms since midnight, round the same way, take it modulo
    86,400,000 (so `23:59:59.500` → `00:00:00`, as Enterprise stores it), render `"HH:MM:SS"`.
    Nulls stay null.
  - Not `dt.round` (F-c).
- **S4: pre-1970 Date keys round half toward +∞.** `//` floors, so `-1500` → `-1000`. The server's
  rule for negative epoch values wasn't probed. Only values exactly at `.500` before 1970 can
  differ.
  - Options: (a) accept and note in Risks; (b) a probe write on Enterprise run 6.
  - **Accepted (a).** A pre-1970 key with exactly half a second is not a real case for City data.
- **S5: docs and CHANGELOG.**
  - `docs/usage.md` § Inspecting fields gets one sentence on `precision` (4.1). The Precision
    bullet in § Date and time fields (`d672b9c`) already says which fields keep ms; unchanged.
  - **No CHANGELOG entry in Phase 4.** S1 adds no API; the rounding is internal until 6.3 uses it,
    and upsert's 6.6 entry says what callers see (ms keys now match). The overview's § Versioning
    line is amended to say so.

## 4.1 Docs: `precision` in Inspecting fields

**`docs/usage.md`, `### Inspecting fields`,** after the `to_frame()` example, before the
`QueryResult` paragraph. Draft:

```markdown
Date fields that keep milliseconds have `"precision": 1` in their definition (a `precision` column
in `to_frame()`); a Date field without it stores whole seconds. See
[Date and time fields](#date-and-time-fields). Only `layer.fields()` has this key: query results
leave it out.
```

**Done when:** `uv run mkdocs build --strict` passes and the link resolves.

## 4.2 Rounding primitives

**`serializers/_temporal.py`:**

```python
def round_epoch_ms(ms: pd.Series) -> pd.Series:
    """Round epoch milliseconds to the nearest second, half up; None stays None."""

def round_time_only(text: pd.Series) -> pd.Series:
    """Round "HH:MM:SS[.fff]" to the nearest second, half up, wrapping past midnight; nulls stay null."""
```

Both keep the input's index and dtype (object), so 6.3's issue masks still line up (Phase 1 risk:
don't re-index).

**Tests: `tests/serializers/test_temporal.py`** (new mirror file, F-e; Phase 5's parser tests go
there too). Parametrized, ids inline:
- `round_epoch_ms`: `.250` → down, `.499` → down, `.500` → up, `.999` across midnight → next
  day's `00:00:00`, whole seconds unchanged, `None` kept, negative `.500` → toward +∞ (S4).
- `round_time_only`: `"13:45:30.250"` → `"13:45:30"`, `.499`, `.500` → `"13:45:31"`,
  `"23:59:59.500"` → `"00:00:00"`, `"13:45:30"` unchanged, null kept; index preserved.

**Done when:** the cases above match Phase 0's stored-precision table; pyright clean on
`_temporal.py`.

## 4.3 CHANGELOG

No entry (S5). The overview's § Versioning line, R16-1 and § Context outcome were amended when
S1–S5 were accepted (2026-12-17). Nothing left but checking the box after 4.2.

## Files touched

```
docs/usage.md                          (4.1)
src/archibald/serializers/_temporal.py (4.2)
tests/serializers/test_temporal.py     (4.2, new)
.claude/plans/1.6-plan.md              (4.3: § Phases wording, § Versioning line, R16-1 note)
```

## Risks

- **A Date field without `precision` that keeps ms.** Pre-11.2 servers have no `precision` key at
  all; Phase 0 saw whole seconds on such Enterprise fields and the public scan found no ms in 87 of
  them, but a server that keeps ms there would get rounded keys that never match. Detecting it
  needs a probe write (DC10 (b), rejected).
- **TimeOnly on AGOL** keeps ms, so two stored values in the same second share one rounded key.
  R16-1 accepts it; 6.5 decides what a colliding layer key does.
- **Pre-1970 `.500` Date keys** (S4).
- **`test_temporal.py` created on both phase branches.** Phase 5 adds parser tests to the same new
  file. Whichever merges second rebases onto the trunk and adds its classes to the existing file.

## Out of scope

- Rounding writes (R16-1: writes go as given).
- Calling the rounding: 6.3 (incoming keys) and 6.5 (layer keys), with the field rule (S2).
- Date literals for fractional keys (6.4, DC10).
- A precision accessor on `FieldsResult` (S1 (b), not chosen).
