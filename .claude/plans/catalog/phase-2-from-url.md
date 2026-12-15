# Catalog Phase 2 (`from_url`): detailed plan

> **For future chats:** this is the detailed plan for Phase 2 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

Phase 1 is merged into `feat/catalog` (`c14f7f9`). `feat/catalog-from-url` is branched off it.
After Phase 1, a client may have no `base_url`, and an absolute endpoint passes through
`_build_url` unchanged (C2). Phase 2 adds sync `from_url` constructors (C6) that turn a pasted
REST URL into a service or layer whose `_service_path` is that absolute URL.

Lifecycle per bullet: code → review → tests → review → commit when told. Commits are atomic
(`feat(services): ...`, `test(services): ...`, `docs(plans): ...`). Docs and CHANGELOG land in
Phase 7.

**Security (C4):** after this phase, the Bearer token goes to whatever host a `from_url` URL
names. `feat/catalog` must not merge into `next-minor` before Phase 3.3 (token host scoping).

### What already works

- **`BaseService._validate_path` already accepts a full URL.** It only checks
  `path.endswith(self.expected_type)`, so `FeatureService(client,
  "https://h/arcgis/rest/services/X/FeatureServer")` constructs today. (This corrects the Phase 1
  wrap-up, which said `_validate_path` would need changes.) The work here is parsing (query
  string, fragment, layer id), not validation.
- **Every request path derives from `_service_path`.** `BaseService._get_service_metadata` sends
  `endpoint=self._service_path`; `BaseLayer` builds `_layer_path = f"{_service_path}/{layer_id}"`
  and every operation appends to that. Nothing in `src/` constructs a service or layer
  internally, so there are no other call sites to update.

### Classes

| Class | Bases (MRO order) | `expected_type` | Constructor |
|---|---|---|---|
| `FeatureService` | `BaseService` | `FeatureServer` | `(client, service_path)` |
| `MapService` | `BaseService` | `MapServer` | `(client, service_path)` |
| `GeocodeService` | `BaseService` | `GeocodeServer` | `(client, service_path)` |
| `FeatureLayer` | `FeatureService`, `BaseLayer` | `FeatureServer` | `(client, service_path, layer_id)` |
| `MapLayer` | `MapService`, `BaseLayer` | `MapServer` | `(client, service_path, layer_id)` |

`FeatureLayer.from_url` resolves to `BaseLayer.from_url` only because `FeatureService` and
`MapService` don't define one. That stays true as long as `from_url` lives on the two base
classes only; the tests below pin the resolved behavior on each concrete class.

## Decisions (settled 2026-12-07)

| ID | Question | Decision |
|----|----------|----------------|
| U1 | Must the URL be absolute (`http`/`https`)? | **Yes.** A relative string raises `InvalidServiceURL` ("use the constructor for a path relative to base_url"). `from_url` exists for pasted URLs; accepting relative paths makes it a second constructor with the same job. Checked with `httpx.URL(url).is_absolute_url`, the same test `_build_url` uses. |
| U2 | Query string and fragment? | **Strip both, silently**, with `httpx.URL.copy_with(query=None, fragment=None)`. A pasted `?token=...` is dropped, not used: auth comes from the client. Documented in the docstring. A warning was considered and rejected: pasted browser URLs often carry harmless params (`?f=pjson`), and warning on those is noise. |
| U3 | Trailing operation segments (`.../FeatureServer/0/query`)? | **Reject** via the existing checks: `FeatureLayer.from_url(".../0/query")` has no trailing `/<int>`, so it raises `InvalidServiceURL`. No attempt to strip known operation names. |
| U4 | `BaseLayer.from_url` given a service URL (no `/<int>`)? | **Raise `InvalidServiceURL`** naming the expected shape (`.../FeatureServer/<layer id>`). No `layer_id=` kwarg: picking a layer by id or name is `from_item`'s job (C6), and a caller with a service URL can use the constructor. |
| U5 | Case of the service type (`featureserver`)? | **Unchanged: case-sensitive**, as `_validate_path` is today. ArcGIS returns canonical casing in every URL it hands out (item URLs, directory listings), so a mismatch means a hand-typed URL. Changing it would affect the constructor too, which is out of scope. |

## 2.1 `BaseService.from_url`

```python
@classmethod
def from_url(cls, client: ArchieClient, url: str) -> Self:
```

- `httpx.URL(url)`; if not `is_absolute_url`, raise `InvalidServiceURL` (U1).
- Drop query and fragment (U2), `str(...)`, `rstrip("/")`.
- Return `cls(client, cleaned)`; the constructor's `_validate_path` does the `expected_type`
  check and raises `InvalidServiceURL` on mismatch.
- `Self` from `typing` (Python ≥ 3.12; already used in `models/capabilities.py`).
- Docstring: Args, Returns, Raises; note that a query string (including a token) is ignored.

## 2.2 `BaseLayer.from_url`

Same signature, overriding `BaseService.from_url`.

- Same absolute check and cleanup as 2.1, shared through one private helper on `BaseService`
  (e.g. `_clean_url(url) -> str`) so the layer override doesn't repeat it.
- Split the cleaned URL with `re.fullmatch(r"(.+)/(\d+)", cleaned, re.ASCII)`; no match raises
  `InvalidServiceURL` (U3, U4) with a message naming `.../<expected_type>/<layer id>`.
- Return `cls(client, service, int(layer_id))`; the constructor validates `expected_type`.

## 2.3 Refactor `BaseService` layout

Behavior-preserving `refactor(services)` commit, requested 2026-12-07: banners and alphabetical
order per the class-layout convention (Properties, Public methods, Private methods). Today the
class mixes them (`_validate_path` and `_clean_url` sit above the public methods).

## Tests (written after each bullet's code is confirmed)

Fixtures in `tests/conftest.py`, URL constants in `tests/helpers.py` (e.g.
`FEATURE_SERVICE_URL = f"https://other.com/arcgis/rest/services/MyService/FeatureServer"`),
`ids=` on every parametrize.

- **2.1** (`tests/services/test_base.py`, new `TestFromUrl`), parametrized over
  `FeatureService`, `MapService`, `GeocodeService`:
  - returns an instance of the class with `_service_path` equal to the cleaned URL;
  - strips a trailing `/`, a query string, a fragment, and both;
  - raises `InvalidServiceURL` for a relative path (U1) and for the wrong service type;
  - an end-to-end check that `_get_service_metadata` calls `client.get` with the absolute URL
    as `endpoint` (mocked client), so the Phase 1 pass-through is exercised from a service.
- **2.2** (`tests/services/layers/test_base.py`, new `TestFromUrl`), parametrized over
  `FeatureLayer`, `MapLayer`:
  - returns the class with the split `_service_path` and `_layer_id`, and `_layer_path` equal to
    the cleaned URL;
  - multi-digit layer ids (`/12`); query string and trailing `/` stripped before the split;
  - raises `InvalidServiceURL` for: a service URL with no layer id (U4), a trailing operation
    (`/0/query`, U3), a non-numeric last segment, the wrong service type (`MapServer/0` into
    `FeatureLayer`), a relative path (U1).
