# Catalog Phase 1 (client): detailed plan

> **For future chats:** this is the detailed plan for Phase 1 only. The overview, decision log
> (C-entries) and progress log are in `.claude/plans/catalog-plan.md`. Resume at the first bullet
> below that isn't checked in catalog-plan.md §6.

## Context

`feat/catalog-client` is branched off `feat/catalog` (`5dd4d92`, one plan commit ahead of
`next-minor` @ `3147fa7`). Phase 1 changes only `ArchieClient` and the deprecation module; no
service or operation code changes. Lifecycle per bullet: code → review → tests → review → commit
when told.

## 1.1 Move `_deprecations.py` (refactor)

- `git mv src/archibald/services/layers/_deprecations.py src/archibald/_deprecations.py`.
- Update imports: `services/layers/base.py`, `tests/helpers.py`.
- `git mv tests/services/layers/test_deprecations.py tests/test_deprecations.py`; update its
  import; assertions unchanged.
- No import cycle: the module imports only `models._literals` and `serializers._query`, neither
  of which imports the client.
- Commit: `refactor: move deprecation shims to archibald/_deprecations.py` (tests move in the same
  commit, since nothing new is tested).

## 1.2 Client signature (C1, C3)

- `deprecate_legacy_client_args` in `_deprecations.py`: sync, `ParamSpec`-typed decorator on
  `__init__`; behavior table in catalog-plan.md (C1 detail).
- `__init__(self, auth: ArcGISAuth | None = None, *, base_url: str | None = None, ...)`;
  `auth=None` → `NoAuth()`; `_validate_base_url` only when `base_url` is given.
- Callers: `tests/conftest.py:102` and `tests/test_client.py` use keywords (no change needed,
  except any that rely on positional order); `docs/usage.md:558` and the other doc examples go
  auth-first (docs land in Phase 7 or with this bullet's docs commit, user's call).
- Mocks: `create_autospec(ArchieClient, instance=True)` in `tests/conftest.py:110,337`; instance
  autospec doesn't call `__init__`, so no change expected.

## 1.3 Absolute endpoints (C2)

- `_build_url`: an `endpoint` with a URL scheme is returned as-is (trailing `/` stripped).
- A relative endpoint with no `url` and no `base_url` raises `ConfigurationError`.

## Tests (written after each bullet's code is confirmed)

- 1.2: `tests/test_deprecations.py` (shim table rows, `stacklevel` via `filename`),
  `tests/test_client.py` (no-auth default, optional `base_url`, invalid `base_url` still raises).
- 1.3: `tests/test_client.py` (`_build_url` parametrized: absolute endpoint, absolute with
  trailing `/`, relative with base, relative without base raises).
