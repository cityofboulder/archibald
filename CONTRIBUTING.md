# Contributing to archibald

## Prerequisites

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/) for dependency management

## Getting started

1. Fork and clone the repository
2. Install dependencies:
   ```sh
   uv sync
   ```
3. Install the pre-commit hooks (runs ruff format and lint on every commit):
   ```sh
   pre-commit install
   ```
   If you don't have `pre-commit` installed: `uv tool install pre-commit`

## Running tests

```sh
uv run pytest
```

Tests marked `integration` hit a mocked HTTP transport and are included by default. To run only unit tests:

```sh
uv run pytest -m "not integration"
```

Async tests run on the asyncio backend by default. To also run them on trio:

```sh
uv run pytest --trio
```

A `DeprecationWarning` raised from `archibald` fails the test, so tests that exercise deprecated behavior must expect the warning.

## Code style

Ruff handles formatting and linting. The pre-commit hooks run both automatically on every commit. To run them manually:

```sh
uv run ruff format .
uv run ruff check .
```

All public functions and methods (outside of tests) require docstrings in [Google style](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings).

## Branches

| Branch       | Purpose                                                   |
| ------------ | --------------------------------------------------------- |
| `main`       | The current 1.x release line. Patch releases are cut here. |
| `next-minor` | Backwards-compatible features for the next minor release. |

Pick your base branch by the kind of change:

- **Bug fix** — branch `fix/<slug>` off `main` and open the PR against `main`.
- **New feature** (backwards compatible) — branch `feat/<slug>` off `next-minor` and open the PR against `next-minor`.
- **Breaking change** — open an issue first. There is no branch for the next major version yet.

Use `feat/`, `fix/`, `chore/` or `docs/` as the branch prefix.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`, e.g. `fix(query): raise when the server truncates an ids response`.

Keep each concern in its own commit, in this order:

1. The change itself — `feat(...)` or `fix(...)`
2. Its tests — `test(...)`
3. Its changelog entry — `docs(changelog): ...`

## Changelog

Every user-facing change gets an entry under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), following [Keep a Changelog](https://keepachangelog.com/en/1.0.0/). Keep entries short: what changed, who it affects, and a link to the relevant section of the [usage guide](https://cityofboulder.github.io/archibald/usage/). Put the detail in `docs/usage.md`, not the changelog.

## Documentation

Install the docs dependencies and serve locally:

```sh
uv sync --group docs
uv run mkdocs serve
```

Documentation is deployed automatically to GitHub Pages on every push to `main`, so docs for a new feature go live when `next-minor` is released. You don't need to deploy manually.

## Opening issues

**Bug reports** — include steps to reproduce, expected vs. actual behavior, your Python version, and a stack trace if one is available.

**Feature requests** — describe the use case and, if possible, what you'd want the API to look like.

For non-trivial changes, open an issue to align on the approach before investing time in a PR.

## Submitting a pull request

- Target the branch listed under [Branches](#branches) for your kind of change
- Keep PRs focused; one logical change per PR

## Maintainers only

### Multi-phase features

A feature built in several phases gets a trunk branch, `feat/<feature>`, cut from `next-minor`:

- Each phase is a `feat/<feature>-<slug>` branch off the trunk (hyphen, not slash: git can't hold both `feat/query` and `feat/query/x`), merged back into the trunk without a PR.
- Whenever `next-minor` moves, merge it into any open trunks.
- The trunk merges into `next-minor` only once the whole feature is complete.

Pull requests are reserved for `fix/` branches into `main` and for `next-minor` into `main`.

### Releases

The package version comes from the git tag (hatch-vcs); there is no version to edit in `pyproject.toml`. Pushing a `v*` tag runs the publish workflow, which waits for approval on the `pypi` environment and then publishes to PyPI via OIDC — no manual upload or API token required. It then creates a GitHub release whose notes are that version's CHANGELOG section, so the section must exist under the exact `## [x.y.z]` heading before you tag; otherwise the workflow fails before publishing.

**Patch release (`1.x.y`)**

1. Merge the `fix/` PR into `main`.
2. On `main`, commit `chore(release): bump version to 1.x.y`, moving the `[Unreleased]` entries under a dated `## [1.x.y]` heading in CHANGELOG.md.
3. Tag and push:
   ```sh
   git tag v1.x.y
   git push origin main --tags
   ```
4. Merge `main` forward into `next-minor` (and from there into any open trunks).

**Minor release (`1.x.0`)**

1. On `next-minor`, commit `chore(release): bump version to 1.x.0`, moving `[Unreleased]` under a dated `## [1.x.0]` heading.
2. Open a PR from `next-minor` into `main` and merge it.
3. Tag the merge commit on `main` and push the tag.
