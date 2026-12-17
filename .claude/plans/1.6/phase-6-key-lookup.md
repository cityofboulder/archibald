# 1.6.0 Phase 6 (key-lookup): detailed plan, rev 3

> **For future chats:** the detailed plan for Phase 6 only (was upsert Phase 1, bullets 1.x → 6.x). The overview
> (decisions, other phases, progress log) is `.claude/plans/1.6-plan.md`. Resume at the first unchecked bullet in
> the overview's Phase 6 list.

## Where we stand (2026-12-16)

- **Done:** 6.0 discovery (findings F1–F7 below). Side-trip: the epoch-ms Date write bug found during discovery
  shipped as 1.5.1 (PR #14) and is merged into the trunk.
- **Moved to the date coercion phases** (1–3 in `.claude/plans/1.6-plan.md`), which 6.2 turned up:
  - 6.1 is superseded: coercers return `(values, issues)` (DC5), so there is nothing to
    silence. The `warn` flag was coded and then deleted with the first `feat/upsert-key-lookup`, unmerged.
  - 6.2 is done as date-coercion 2.1 (`8ffae50`, tests `b95ce9e`): issue-shaped, helpers in
    `serializers/_temporal.py`.
- **Next:** 6.3. `feat/date-coercion` is merged into the trunk (`feat/1.6`, 2026-12-17). 6.3–6.5 need re-planning against these
  amendments before code:
  - **6.3 reads issues.** `_resolve_keys` calls each key field's `PANDAS_TO_ESRI` coercer and raises on
    `unparseable` (null/unconvertible), `fractional` (D9) and `truncated` (D10) instead of re-deriving them, and on
    `non_iso` (Date strings parsed by the deprecated fallback, whose value depends on a guessed format;
    date-coercion T3). `naive` stays informational. Masks are on the Series passed in; don't re-index
    (Phase 1 risks, `1.6/phase-1-shape.md`).
  - **Open for 6.3:** `recode_domains` still warns on unmapped names. 6.1 would have silenced it; with
    `apply_coded_values`, an unmapped key name now warns and then raises as `unparseable`.
  - **6.3 Date keys at the field's precision** in `_canonical_keys` (DC10, amended 2026-12-17): rounded half up
    to whole seconds where the field has no `"precision": 1`, ms kept where it does; two keys that round to the
    same second raise as duplicates. TimeOnly keys always round half up to the second (R16-1).
  - **Open for 6.5: duplicate layer keys.** Today `_diff`'s `key_to_oid` dict silently keeps the last OBJECTID
    when two layer rows share a key (`services/layer.py:1505`): one is updated, the other left. Rounded TimeOnly
    keys (R16-1) add a case: on a server that keeps ms (AGOL), two rows in the same second share a key. Decide
    whether a duplicate layer key raises or matches neither.
  - **6.4 Date literals** (DC10, amended): whole-second keys go in the `IN` list; fractional keys (precision
    fields only) keep D5's ±1 s `BETWEEN`.
  - **6.4 time zone per field:** `Layer.time_zone(field: str | None = None)`; editor-tracking fields use
    `editFieldsInfo.dateFieldsTimeReference` (DC11).
  - **6.4 naive warning names the zone:** `enforce_types` takes the per-field zone, and `_issue_message` names it
    for `naive` when it isn't UTC (date-coercion T4).
- **Branch:** `feat/1.6-key-lookup`, cut from trunk `feat/1.6`, after Phases 4 and 5 (precision decides whole-second keys; layer keys need the read parsers).
- **Public API:** one addition, `Layer.time_zone()` (6.4). No signature change.
- **Per bullet:** code → review → tests → review → commit when told (feat, test, changelog commits separate).

## The problem and the fix, in short

`Layer._diff` (`services/layer.py`) fetches every feature's OBJECTID and keys with `where="1=1"`, then matches
`df[key].astype(str)` against the layer's raw JSON. Two consequences:

1. **Slow:** cost grows with the layer, not the edit (21 rows into 196k features ≈ 99 requests).
2. **Wrong:** keys that print differently on each side never match (datetime vs epoch ms, `{UPPER}` vs lowercase
   GUID, `5.0` vs `5`, domain name vs code, float32 vs float64). Each miss becomes an add → duplicate features.

The fix has one idea and two rules:

- **Canonical keys.** Convert both sides to the exact form the write path sends (the `to_esri` coercers), then
  match in pandas. Same pipeline both sides → equal values compare equal.
- **The invariant.** The lookup's `where` must return *every* layer row the pandas match could pair with an
  input row. Extra rows are harmless; the pandas match decides. Every literal rule follows from this.
- **No silent duplicates.** Any key that can't reliably find its feature again is an error before anything is
  written: null, unconvertible or lossily converted keys, and unmatched rows whose key can't be written (D8).

## Bullet order and why

| # | What | Why it comes here |
|---|---|---|
| ~~6.1~~ | ~~`warn` flag~~ | Superseded by DC5 |
| ~~6.2~~ | ~~Coercers for DateOnly, TimeOnly, TimestampOffset~~ | Done as date-coercion 2.1 |
| 6.3 | `_resolve_keys`: canonical incoming keys + validation | Needs the issue-returning coercers; produces the values 6.4 renders and 6.5 matches |
| 6.4 | `Layer.time_zone()` (with the vendored Windows zone table) and `_build_key_where_clause` | Renders 6.3's canonical values; Date literals need the layer's zone |
| 6.5 | `_diff`: batched lookup, canonical layer keys, non-editable keys | Wires 6.3 and 6.4 together |
| 6.6 | Docstrings, `docs/usage.md`, CHANGELOG | Describes the finished behaviour |

---

### 6.1 `warn` flag on the `to_esri` coercion path (superseded)

> Superseded by DC5; kept for the reasoning. Not built.

**Why.** `_resolve_keys` (6.3) runs the same coercers as the write, but their warnings say values "will be sent",
which is wrong for a lookup. A flag is better than `warnings.catch_warnings()`: that changes process-wide filters
for its duration, so it can also hide other threads' warnings and unrelated pandas warnings. Silencing loses
nothing, because every key problem that could change a match is an error in 6.3 (D9, D10, null and
unconvertible checks). The one remaining warning, "naive datetime assumed UTC", is informational, and the write
still shows it for editable keys.

**What.** `serializers/_coercions.py`: `warn: bool = True` keyword on `enforce_types` and `recode_domains`, passed
to every `PANDAS_TO_ESRI` coercer (each lambda gains it), guarding each `warnings.warn`. Default `True`, so
`serialize_features` is unchanged. Private module: no CHANGELOG.

**Tests** (`tests/serializers/test_coercions.py`): for each warning coercer and `recode_domains`, `warn=False`
returns the same values as `warn=True` with no warning (parametrized, one case per warning site); `enforce_types`
and `recode_domains` pass the flag through.

---

### 6.2 Outbound coercers for DateOnly, TimeOnly and TimestampOffset (done as date-coercion 2.1)

> Built in `1.6/phase-2-temporal-core.md` 2.1 without `warn`: unparseable values, naive
> TimestampOffset included, are `unparseable` issues, warned by `enforce_types`. Text below is the original plan.

**Why.** These types have no coercer, so writes send whatever pandas holds (a `date` or `Timestamp` can't even
serialize), and 6.3 can't canonicalize them as keys. Each coercer must also re-render server values to the same
string as equivalent input (D6), or `"…30.25-07:00"` and `"…30.250-07:00"` won't match.

**What.** `serializers/_coercions.py`: `_coerce_date_only`, `_coerce_time_only`, `_coerce_timestamp_offset`,
registered in `PANDAS_TO_ESRI`, taking `warn` from the start (6.1). Model on `_coerce_datetime`: nulls → `None`;
unparseable → `None` plus one `UserWarning` (count and examples); object Series out.

| Type | Accepts | Sends |
|---|---|---|
| DateOnly | `datetime.date`, datetimes (time dropped; tz-aware keeps its local date), ISO strings | `"YYYY-MM-DD"` |
| TimeOnly | `datetime.time`, datetimes (tz-aware → UTC, as the server does), `HH:MM[:SS[.fff]]` | `"HH:MM:SS"`, or `.fff` when ms ≠ 0 |
| TimestampOffset | tz-aware datetimes, ISO strings with offset or `Z`; **naive warns and sends null** | `"YYYY-MM-DDTHH:MM:SS[.fff]±HH:MM"`, ms trailing zeros trimmed |

Inbound parsing is out of scope (it would change `to_frame(parse_dtypes=True)`). CHANGELOG `### Fixed`.

**Tests** (`tests/serializers/test_coercions.py`, one parametrized table per type): each input → wire value; wire
values re-render unchanged (incl. `.25` vs `.250`); nulls → `None`; unparseable warns → `None`; naive
TimestampOffset warns; `warn=False` is silent. `enforce_types(..., "to_esri")` routes the three types. A DateOnly
column serializes through `serialize_features` (`tests/serializers/test_features.py`).

---

### 6.3 `_resolve_keys(df, key_fields, fields, *, apply_coded_values) -> pd.DataFrame`

**Why.** One place turns incoming keys into the canonical form and refuses keys that can't reliably find their
feature again. Today a null or unconvertible key is quietly added with a null key, and the next run adds it again.

**What.** Replaces `_validate_key_fields`. Returns the canonical key frame (same index as `df`):
`recode_domains(..., "to_esri", warn=False)` if `apply_coded_values` → `enforce_types(..., "to_esri", warn=False)`
→ `_canonical_keys(frame, fields)` (shared with the layer side in 6.5), which applies:
- **Single** → `float(np.float32(v))` (D2): the layer stores float32; widened, it no longer equals the float64 input.
- **TimestampOffset** → its UTC rendering `…+00:00` (D3): the server compares instants (F5).

Non-editable keys (OBJECTID, GlobalID, read-only fields) are **allowed** here; whether their rows can be written
is checked after the lookup, in 6.5 (D8).

Raises `InvalidParameterError` when:

| Rule | Why |
|---|---|
| `key_fields` empty | nothing to match on |
| key missing from `df` or the layer | can't compare |
| key type is Geometry, Blob, Raster or XML | not comparable in SQL |
| key value null (field + example row indexes) | a null matches nothing |
| non-null value the coercer turned into `None` (examples) | same, silently |
| integer key with a fractional part (D9) | `_coerce_integer` truncates `5.7` → `5`, matching the wrong feature |
| String key longer than the field's length (D10) | truncation can make two different keys equal, or match a feature that isn't this row's |
| two rows share a canonical key | ambiguous update; checked *after* coercion |

**Tests.** One raise per rule: each unsupported type; `None`, `NaN`, `pd.NA`, `NaT`; `"abc"` in an integer field,
`"not-a-date"` in a date field; `5.7` in an integer field; a string one character over the field length;
`"abc"`/`"ABC"` as GUIDs. No warning escapes (a naive datetime key resolves silently). OBJECTID, GlobalID and a
read-only key resolve without error. Returns: datetime → epoch ms; epoch-ms int → same ms; `"5"` and `5.0` → `5`;
domain name → code; lowercase unbraced GUID → `{UPPER}`; `30.19` in Single → float32 value; `-07:00` and `Z`
forms of one instant → same key.

---

### 6.4 `Layer.time_zone()` and `_build_key_where_clause(keys, fields, time_zone) -> str`

**Why.** The server must return every possible match (the invariant), and each type has its own literal
semantics on the server (F1–F5). Getting a literal wrong means missed matches, i.e. duplicates. Date literals are
read in the layer's declared zone, on 11.4+ and on 10.9.1 alike (F1, F7). The zone is only in the **layer** JSON
(F6), so the getter goes on `Layer`. Pre-11.4 servers give only a Windows name, so converting it to an IANA
zone lets those layers use exact literals instead of a ±14 h range.

**What, time zone module.** A private `serializers/_time_zones.py`, beside `_date_literals.py`, holding:
- `WINDOWS_TO_IANA: dict[str, str]`, vendored from CLDR `common/supplemental/windowsZones.xml`: the territory
  `001` entry of each Windows name (about 140). The module docstring names the CLDR release it came from and how
  to regenerate it. No new dependency (`tzlocal` ships the same table, but as an extra dependency for one dict).
- `resolve_time_zone(metadata: dict) -> ZoneInfo | None`: the rules in the table below.

**What, getter.** Public `async def time_zone(self) -> ZoneInfo | None` in the Layer Metadata section: passes the
cached layer metadata to `resolve_time_zone` (no request). It returns the zone the server stores and queries `Date` fields in; the docstring
says it doesn't apply to DateOnly, TimeOnly or TimestampOffset. No new model: one zone is the useful value, and
`ZoneInfo` goes straight into pandas (`.dt.tz_convert(...)`; `tzdata` comes with pandas, so it works on Windows).
CHANGELOG `### Added`.

| `dateFieldsTimeReference` | Returns |
|---|---|
| `timeZoneIANA` set (11.4+) | `ZoneInfo(timeZoneIANA)` |
| absent, null, or `timeZone` is `UTC` | `ZoneInfo("UTC")` (F1) |
| Windows `timeZone` only, `respectsDaylightSaving` true | `ZoneInfo(WINDOWS_TO_IANA[timeZone])`, e.g. `America/New_York` |
| Windows `timeZone` only, `respectsDaylightSaving` false | the mapped zone if it has no DST; otherwise its standard offset as `Etc/GMT±N`, which is what 11.4+ itself reports (`Mountain Standard Time` → `Etc/GMT+7`, sign inverted as `Etc` names are) |
| Windows name not in the table; a standard offset that isn't whole hours; or `datesInUnknownTimezone` true | `None`: the zone can't be known |

**What, clause.** Static. Per key field, an `IN` list of the batch's distinct canonical values; fields AND-ed
(UP4: can only return extra rows).

| Type | Literal | Why |
|---|---|---|
| SmallInteger, Integer, BigInteger, OID | `str(int)` | exact above 2^53 |
| Double | `repr(float)` | round-trips |
| Single | `str(np.float32(v))` | the full float64 repr matched 0 rows (F3, D2) |
| String | `'…'`, `'` doubled | |
| GUID, GlobalID | `'{UPPER}'` | server accepts any form (F2) |
| Date | `TIMESTAMP 'YYYY-MM-DD HH:MM:SS'` in the declared zone | server reads literals in that zone (F1, D4) |
| DateOnly | `DATE 'YYYY-MM-DD'` | F5 |
| TimeOnly | `TIME 'HH:MM:SS'` | F5 |
| TimestampOffset | `TIMESTAMP 'YYYY-MM-DD HH:MM:SS +00:00'` | compares instants (F5, D3) |

Date zone (D4): render in `time_zone()`'s zone. When it returns `None`, use a ±14 h `BETWEEN` per value, which
is correct whatever zone the server uses.

Fractional seconds (Date, TimeOnly, TimestampOffset; D5) → ±1 s `BETWEEN` of whole-second literals, because
`validate_date_literals` (run by `query()`) rejects fractional literals and Enterprise is untested. Range terms
are OR-ed beside the field's `IN` list.

**Tests.** `resolve_time_zone` (`tests/serializers/test_time_zones.py`, parametrized over each row of the table
above; the getter test in `tests/services/test_layer.py` only checks it passes metadata through without a request):
`America/Denver`; `Etc/UTC`; absent and null; `Eastern Standard Time` with DST → `America/New_York`;
`Mountain Standard Time` without DST → `Etc/GMT+7`; a no-DST Windows zone without DST → its mapped zone; an
unknown Windows name, `datesInUnknownTimezone` true, and a non-whole-hour standard offset without DST → `None`.
Clause: a literal per type; `'` doubled; BigInteger above 2^53; composite
AND; Date in a declared zone (summer and winter values), in UTC, and with a `None` zone (±14 h `BETWEEN`);
fractional `BETWEEN`; every clause passes `validate_date_literals`.

---

### 6.5 Restructure `_diff(df, key_fields, *, apply_coded_values, find_deletes)`

**Why.** This is where the speed-up and the matching fix land, and where non-editable keys are made safe.

**What.**
- Resolve keys (6.3). Empty `df` under `upsert` → no request.
- **`upsert`:** batch canonical rows (D1) and run `self.query(where=_build_key_where_clause(batch, …))` per batch
  through `fetch_all_or_raise` (`errors.py`); concatenate. A small upsert costs **one** request (D7).
- **`sync`** (`find_deletes=True`): still one `query(where="1=1")`, since it needs every row to find deletes.
- Canonicalize the layer's keys with the same pipeline (`to_frame()` → `to_esri` with `warn=False` →
  `_canonical_keys`).
- Match on `_composite_key` of the two canonical frames. Updates are the **original** `df` rows with OBJECTID
  injected; deletes unchanged.
- **Non-editable keys (D8):** if any key field isn't editable and some rows didn't match, raise
  `InvalidParameterError` before any `applyEdits` (count and example keys). An add would be created without its
  key, so the next run couldn't match it and would add it again. The message suggests keying on the editable
  fields the key is computed from, or `append` for rows known to be new. When everything matches, drop the
  non-editable key columns (other than OBJECTID, which is re-injected) from the update frame, so the write
  doesn't warn "not editable and will not be sent" on every run.
- `upsert` and `sync` pass `apply_coded_values` through.

**Tests** (`tests/services/test_layer.py`; cases and fake-server builder in `helpers.py`, fixture in `conftest.py`):
- Matching fix: date, GUID (layer lowercase unbraced), float-typed integer, domain name, Single and
  TimestampOffset keys whose feature exists → update, not add.
- Request count: 10,000-feature fake layer, 20 matches; `upsert` of 20 rows sends 1 key-clause query; `sync`
  sends `"1=1"` and fetches all 10,000.
- Batching: 2,500 rows on a 2-field key → 5 batch queries; a failing batch raises with the "key batch i of n" note.
- Non-editable keys: OBJECTID, GlobalID and a read-only key with every row matched → updates, no "not sent"
  warning; one unmatched row → raises, no `applyEdits` request sent (`upsert` and `sync`).
- Extra server rows don't change adds or updates; `sync` still computes deletes.

---

### 6.6 Docstrings and docs

**Why.** Rejections, the non-editable-key rule and the batching cost are user-visible behaviour changes.

**What.** Docstrings for `upsert`, `sync`, `_diff`. `docs/usage.md` § Upsert: lookup cost and batching; key rules
(non-null, convertible without loss, unique after conversion); non-editable keys (OBJECTID, GlobalID, read-only)
work only when every row matches, with the "key on the source fields" advice; domain names matched under
`apply_coded_values=True`. § What happens automatically: the three new types. Layer metadata section:
`time_zone()`, with a `tz_convert` example and what `None` means. CHANGELOG `### Added` (`time_zone()`); `### Changed` (key-filtered lookup;
null, unconvertible, fractional-integer and over-length keys rejected; unmatched rows on a non-editable key
rejected); `### Fixed` (date, GUID, float-typed integer, domain-name, Single and TimestampOffset keys match instead
of duplicating; the three new types converted on write).

---

## Reference

### Decisions from discovery and review (cited by the overview)

| ID | Decision | From | Used in |
|---|---|---|---|
| D1 | Batch the lookup in the layer: `_KEY_BATCH_ROWS = 1000 // len(key_fields)`, batches via `fetch_all_or_raise`, no OR-ed `IN` lists, not pushed into the query operation | F4 | 6.5 |
| D2 | Single: canonical `float(np.float32(v))`, literal `str(np.float32(v))` | F3 | 6.3, 6.4 |
| D3 | TimestampOffset: canonical and literal are the UTC rendering | F5 | 6.3, 6.4 |
| D4 | Date literals in `Layer.time_zone()`'s zone: IANA when given, UTC when none, a Windows name converted through the vendored CLDR table (pre-11.4); ±14 h `BETWEEN` only when the zone can't be known. **Revised 2026-12-15** after F7: Windows-only zones used to always take the range | F1, F7 | 6.4 |
| D5 | Fractional seconds → ±1 s `BETWEEN` | F5 | 6.4 |
| D6 | Outbound coercers re-render to one canonical string | F5 | 6.2 |
| D7 | Small `upsert` = one lookup request (`fetch_pages` skips ids when not truncated) | code | 6.5 |
| D8 | **Revised 2026-12-15.** Non-editable keys (OBJECTID, GlobalID, read-only) are allowed, but every row must match: unmatched rows raise before any write, since an add can't carry the key and would duplicate on every run. Replaces "key fields must be editable", which blocked valid update-only use | review | 6.3, 6.5 |
| D9 | Integer keys with a fractional part are rejected | design | 6.3 |
| D10 | String keys longer than the field are rejected (lossy, like D9), which is what makes `warn=False` safe | review | 6.1, 6.3 |

**Why raise rather than add or skip (D8).** The field metadata says "not editable", not why. Three cases:
1. A key an attribute rule computes from other fields: adding would work, since the server fills the key.
2. OBJECTID as key, after a feature was deleted: the row is re-added under a new OBJECTID on every run.
3. A read-only field nobody fills: the row is added with a null key on every run.

Add-and-warn duplicates in cases 2 and 3 while only warning. Skip-and-warn quietly drops rows you asked to write.
Raising fails loudly before anything is written. Case 1 has a clean workaround: key on the editable source fields
the rule uses, which makes `upsert` fully work.

### Discovery findings

Scripts and captures: gitignored `discovery/upsert-sync-perf/` (`README.md` has the tables). Servers: City
Enterprise 11.5 (read-only) and AGOL (editable dev layer `ArchibaldTestLayer/FeatureServer/0`, item
`af73a61c46aa44a6ba2b5e1bebbf91bb`).

- **F1 Date literals** are read in the layer's declared zone (`dateFieldsTimeReference.timeZoneIANA`, 11.4+, DST
  folded in); UTC when null or `UTC`. Responses are true UTC epoch ms. Not a contradiction: epoch ms is an
  instant and needs no zone, while a `TIMESTAMP '…'` literal is a wall-clock time with no zone, so the server
  reads it in the zone the data is stored in.
- **F2 GUIDs:** both servers match `{UPPER}`, `{lower}` and unbraced. AGOL *returns* them lowercase unbraced.
- **F3 Single:** `= 30.19` matched 58 rows; `= 30.190000534057617` matched 0 (Enterprise; AGOL has no Single).
- **F4 `IN` size:** AGOL fails above ~4,000 values *in total* per clause; Enterprise took 20,000; Oracle caps
  each list at 1,000.
- **F5 DateOnly / TimeOnly / TimestampOffset** (AGOL; 11.3 GA):

  | Type | Write accepts | Returned | Literal |
  |---|---|---|---|
  | DateOnly | ISO date/datetime, `03/05/2024`; not epoch ms | `"2024-03-05"` | `DATE 'YYYY-MM-DD'` |
  | TimeOnly | `HH:MM[:SS[.fff]]`; offsets → UTC; not epoch ms | `"13:45:30"`, `"13:45:30.250"` | `TIME 'HH:MM:SS'` |
  | TimestampOffset | ISO with `T`/space, `Z`, `±HH:MM`; naive stored `+00:00`; not epoch ms | `"…30.25-07:00"` (zeros trimmed, `Z` → `+00:00`) | `TIMESTAMP '… ±HH:MM'` |

  TimestampOffset equality compares instants. AGOL accepts fractional literals but `validate_date_literals` doesn't.
- **F6 Where the zone lives** (checked 2026-12-15): `dateFieldsTimeReference` is in the layer JSON only. The
  service roots (Enterprise FeatureServer and MapServer, AGOL FeatureServer) carry only `datesInUnknownTimezone`.
- **F7 Pre-11.4** (Esri's public `sampleserver6`, 10.9.1; README § Pre-11.4 time reference): no layer has
  `timeZoneIANA`; references are null, `UTC`, or a Windows name like
  `{"timeZone": "Eastern Standard Time", "respectsDaylightSaving": true}`. On an Eastern layer, the Eastern
  literal matched 3,134 of 3,134 rows and the UTC literal 0, so 10.9.1 also reads literals in the declared zone.
  One layer, one winter date; DST transitions not exercised. (`returnCountOnly` gave 0 for every clause on that
  layer, `1=1` included; counts used `returnIdsOnly`.)

### Out of scope for Phase 6

- Inbound parsing of the three new types (changes `to_frame(parse_dtypes=True)`).
- `applyEdits` reading Date epoch ms on a non-UTC layer, and localizing naive datetimes (overview § Open questions).
