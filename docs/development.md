# Development

Notes for contributors. To run M365 X-Ray locally, start with the quick start in the
[README](../README.md#quick-start-local). The standing rules for code changes are in
[AGENTS.md](../AGENTS.md).

For hot reload on an isolated development host, use
`docker compose -f docker-compose.yml -f docker-compose.dev.yml up` from the repository
root. The frontend defaults to <http://localhost:5178> (`WEB_PORT`). The development
override publishes a separate frontend port; do not use it for a shared deployment.

## Repository layout

| Folder | What it holds |
|---|---|
| `api/` | FastAPI app: routes, sign-in (local and Entra), run history; serves the built SPA in production |
| `worker/` | Scheduled and on-demand collection runs |
| `shared/` | Code both use: settings, database models and session, encryption, security, migration runner |
| `alembic/` | Database migrations (`alembic/versions/`) |
| `frontend/` | React 18 + Vite + TypeScript + Tailwind SPA |
| `scripts/` | Command-line helpers (`seed_admin.py`, `seed_demo.py`) and the demo-data generators (`scripts/demo/`) |
| `infra/` | Bicep for Azure Container Apps and Azure Database for PostgreSQL, plus the Deploy to Azure template |
| `install/` | Installer scripts and the compose file used by the release package |
| `release/` | Builds the release package; `release-notes.sh` and `tag-rank.sh` are used by the publish workflow |
| `tests/` | pytest suite |

## Running the tests

The tests need Python 3.12. They run against a throwaway SQLite database, so you do not need
Postgres or Docker.

```
pip install -e ".[dev]"
pytest -q
```

Run the files you changed first (`pytest -q tests/test_auth.py`), then the whole suite.

## Front-end checks

```
cd frontend
npm ci
npx tsc --noEmit
npm run build
```

`npm run build` writes `frontend/dist`, which the API serves when `FRONTEND_DIST` points at it.

On a disposable demo database, follow **Group without owners** from Overview through
Concerns to Groups. The selected check and the group filter should match. Open a preview,
follow its full details link and go Back. The same group must be selected. Escape should
return focus to its name without clearing the filter. Repeat on a narrow screen and in dark
mode. With an adoption-only account, confirm the admin links and requests are absent.

For the sidebar regression pass, save `/users?licensed=false` as a named view, add
Users to favourites, then reload. Only the named view should restore the filter.
Confirm the menus start collapsed. In Ctrl+K, choose Find an item in Ask and search for `Project`. Open a group result,
check Recent objects, then reload Overview: recent links should be gone and the named
view should remain. At 390 px, the device preview heading must be visible immediately
after selecting a row. Confirm Escape restores focus and the search drawer works.

## Migrations

Every schema change is an Alembic migration in `alembic/versions/`. The API applies pending
migrations when it starts (`shared/migrate.py`). The worker does not migrate: it waits until
`alembic_version` reaches the head revision it ships with (`wait_for_schema`), logging
"Waiting for the database schema to reach …" every 30 seconds at most, and only then starts its
run queue and scheduler. Nothing relies on start order, because Azure Container Apps has no
`depends_on`.

Before you open a pull request with a migration, test upgrade → downgrade → upgrade against a
throwaway Postgres 16 container, so you know the downgrade works too:

```
docker run -d --rm --name mxr-migtest -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:16-alpine
```

Then, with `DATABASE_URL=postgresql+psycopg://postgres:test@localhost:55432/postgres` set:

```
alembic upgrade head
alembic downgrade base
alembic upgrade head
```

Stop the container afterwards with `docker stop mxr-migtest` (it removes itself).

### Join coverage

To see how well each cross-domain join resolves in a populated database (user to manager, group to
owners, app to service principal, usage report to user, and so on), run
`python -m scripts.join_coverage [--json /tmp/join_coverage.json]` inside the worker container
(working directory `/app`). It prints a table of check, total rows, resolved rows, percentage and
notes, and writes the same to the JSON file. It reports counts only and never prints a name, email,
UPN or ID. Soft-deleted rows are ignored; a join the models have no key for is listed as "no key",
and a failing check shows `error: <type>` without stopping the others. Use it to decide which joins
are reliable enough to build pages and charts on.

## Demo data

Demo data is a fictional "Contoso (demo)" tenant for trying the app and taking screenshots. It is
opt-in and explicit: an administrator loads or clears it in Settings (**Load demo data** /
**Clear demo data**), through `POST /admin/seed-demo[?reset=true]` and `POST /admin/clear-demo`,
or from the command line:

```
python -m scripts.seed_demo            # load (does nothing if already loaded)
python -m scripts.seed_demo --reset    # clear the demo rows and load them again
python -m scripts.seed_demo --clear    # remove the demo rows
```

Nothing seeds or clears it on start-up or on saving settings. Loading refuses when real collected
rows exist, so demo and tenant data never mix. While demo rows exist, every page shows a banner
(`GET /metrics/demo-status`).

### Adding a generator for a new collector

Every collector that adds a table also adds one file to `scripts/demo/generators/` (modules there
are imported automatically):

```python
from scripts.demo.registry import DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.models import User


@demo_generator("users", order=20)
class UsersDemo(DemoGenerator):
    model = User

    def generate(self, rng, ctx):
        return [
            {"id": p.object_id, "display_name": p.display_name, "upn": p.upn,
             "department": p.department}
            for p in ctx.tenant.people
        ]

    def demo_rows(self):
        return User.id.startswith(DEMO_GUID_PREFIX)
```

- **Draw on the shared tenant** (`ctx.tenant`, from `scripts/demo/tenant.py`): people
  `user-001` … ("Demo User 001", `user-001@contoso-demo.example`), departments, and a manager
  tree. Use `demo_guid(kind, n)` for GUID columns (`00000000-0000-0000-…`) and `demo_id(kind, n)`
  for text IDs (`demo-group-007`). Add a kind to `_GUID_KINDS` if yours is new. Never use real
  names, domains or IDs.
- **`demo_rows()` is the marker**: a SQL condition matching your demo rows and nothing else.
  Clearing, the banner and the "real data present" check are built on it.
- **`order`** sets insert order: give a table a higher number than the tables it references
  (`collection_runs` is 10). Clearing runs in reverse.
- **Deterministic**: use only the `rng` you are given (it is seeded per table) and `ctx.now`
  for dates. To reference rows from an earlier generator, read `ctx.inserted["<table>"]`.
- Never generate rows for `app_config`, `app_users` or `branding_asset`; the registry refuses.
- Extend `tests/test_demo_data.py` if your table needs more than the shared seed/clear tests.

## Pinned dependencies

### Python packages

`requirements.lock` pins every package with its hashes; the Dockerfile installs it with
`--require-hashes`. After changing dependencies in `pyproject.toml`, regenerate it under
Python 3.12 (on Linux, as the image is — the `python:3.12-slim` container is the easiest way):

```
pip install pip-tools
pip-compile --allow-unsafe --generate-hashes --no-emit-index-url --output-file=requirements.lock --strip-extras pyproject.toml
```

Add `--upgrade` only when you mean to move pins forward.

### Base images

The `FROM` lines in the `Dockerfile` pin `python:3.12-slim` and `node:22-alpine` by digest. To
refresh one:

```
docker pull python:3.12-slim
docker image inspect python:3.12-slim --format "{{index .RepoDigests 0}}"
```

Paste the `@sha256:…` part into the matching `FROM` line, rebuild (`docker compose build`) and
run the tests. Refresh deliberately, at least before each release.

### Front-end packages

`frontend/package-lock.json` pins the front end; the image installs it with `npm ci`. Run
`npm update` in `frontend/` to take updates.

## CI

Pull requests on Gitea run `.gitea/workflows/ci.yml` (Gitea Actions); the GitHub mirror runs the
same jobs from `.github/workflows/tests.yml`. Keep the two in step. Three jobs:

| Job | What it runs |
|---|---|
| `pytest` | Python 3.12, `pip install --require-hashes --no-deps -r requirements.lock` plus the test extras, then `pytest -q -m "not postgres"` (SQLite, no services) |
| `migrations (postgres 16)` | A `postgres:16-alpine` service, then `pytest -q -m postgres` with `MXR_TEST_DATABASE_URL` set |
| `types and build` | Node 22, `npm ci`, `npx tsc --noEmit`, `npm run build` in `frontend/` |

Actions are pinned to commit SHAs. To move one forward, find the tag's commit with
`git ls-remote https://github.com/actions/<name> <tag>` and update both workflow files.

The migration test (`tests/test_migrations.py`, marker `postgres`) runs upgrade head → downgrade
base → upgrade head and then `alembic check`, which fails if the models and the migrations have
drifted apart. It is skipped unless `MXR_TEST_DATABASE_URL` is set, and it wipes that database, so
point it only at a throwaway one:

```
docker network create mxr-migtest
docker run -d --rm --name mxr-migtest-db --network mxr-migtest -e POSTGRES_PASSWORD=test postgres:16-alpine
docker run --rm --network mxr-migtest -v "$PWD:/src:ro" python:3.12-slim sh -c \
  "cp -r /src /app && cd /app && pip install -q --require-hashes --no-deps -r requirements.lock && \
   pip install -q pytest pytest-asyncio aiosqlite asgi-lifespan && \
   MXR_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@mxr-migtest-db:5432/postgres pytest -q -m postgres"
docker stop mxr-migtest-db && docker network rm mxr-migtest
```

Your local `.env` does not affect the tests: `tests/conftest.py` pins the settings that matter
and switches `.env` reading off before any app module is imported
(`tests/test_env_isolation.py` proves it).

## Releasing a version

Container images and GitHub releases are built on the GitHub mirror by
`.github/workflows/publish-images.yml`, from a version tag. Gitea creates the tag; you never
publish from GitHub directly.

1. On a branch, set the new version everywhere it is stated (`shared/version.py`, `pyproject.toml`,
   `frontend/package.json`, `frontend/package-lock.json` (twice), `azure.yaml`) and in
   `tests/test_version.py`. `tests/test_version.py` fails if they disagree.
2. In `CHANGELOG.md`, move the items under **Unreleased** into a new `## x.y.z — YYYY-MM-DD`
   section. That section becomes the GitHub release notes.
3. Open the pull request and merge it to `main`.
4. In Gitea, open the repository, then **Releases**, then **New release**.
5. Type the tag `vx.y.z` (with the `v`), choose `main` as the target, use `M365 X-Ray x.y.z` as
   the title, paste the changelog section as the notes, and select **Publish release**. This
   creates the tag.
6. Push the tag to GitHub straight away: the push mirror is not set to sync on every change and
   otherwise waits for its next scheduled sync (hours). In Gitea, open the repository's
   **Settings**, find **Mirror settings**, and select **Synchronize now** on the GitHub mirror.
7. On GitHub, the **Publish container images** workflow builds `m365-xray-api` and
   `m365-xray-worker`, tags each `x.y.z`, `x.y` and `latest`, then creates the release
   `vx.y.z` with the changelog section and the image names as its notes. It takes about 10
   minutes.
8. First release only: a new GHCR package can start private. On GitHub, open each package
   (**Packages** on the repository page), then **Package settings**, then **Change
   visibility**, and choose **Public**, so the Deploy to Azure button and anonymous `docker pull`
   work.

If the changelog has no section for the version, the release is still published, with a line
pointing at the changelog. Releases are never marked as pre-release. Only the newest version is
marked as GitHub's latest release and gets the `latest` image tag, and only the newest of each
`x.y` series gets the `x.y` image tag (`release/tag-rank.sh`), so rebuilding an older version
never moves them back to it.

Running the workflow by hand (**Run workflow** on GitHub) on a branch builds images tagged with
the short commit only and creates no release. Run it on a tag to rebuild that version: its
`x.y.z` images are pushed again and its release is updated instead of failing. The release zip
(`release/build-package.ps1`) is still built by hand.

## Test fixtures

`tests/payloads/graph.py` builds synthetic Microsoft Graph responses (all fictional, Contoso):

| Builder | Gives you |
|---|---|
| `page(items, next_link=…, delta_link=…)`, `empty_page()` | One collection page |
| `paged(items, url, page_size=…)` | Pages chained by `@odata.nextLink` (`$skiptoken`) |
| `delta_pages(items, url, delta_token=…)`, `removed(id)` | A delta round ending in `@odata.deltaLink`; deleted objects |
| `throttled(retry_after=…)`, `unavailable(retry_after=…)`, `forbidden()`, `not_found()`, `error(...)` | `429` / `503` / `403` / `404` responses with Graph's error body |
| `batch_item`, `batch_throttled_item`, `batch_error_item`, `batch_response`, `batch_handler(fn)` | `$batch` responses with per-item status (partial batches) |

`FakeGraph` serves those through `httpx.MockTransport`. Routes match on method, host and path
(not the query), so a collection's first request and its `nextLink` follow-ups take the queued
pages in order; an unscripted request fails the test.

```python
async def test_users_paging(graph_client, fake_graph):
    fake_graph.add("GET", "/v1.0/users", *paged(users, f"{GRAPH_V1}/users", page_size=2))
    fake_graph.add("GET", "/v1.0/groups", throttled(retry_after=3), empty_page())
    ...
    assert fake_graph.sleeps == [3.0]
    fake_graph.assert_all_consumed()
```

Fixtures in `tests/conftest.py`: `fake_graph` (a fresh `FakeGraph`) and `graph_client` (a
`worker.graph.GraphClient` with a static fake token, wired to `fake_graph`, whose `Retry-After`
and backoff waits return at once and are recorded in `fake_graph.sleeps`). For other clients, pass
`fake_graph.transport` or `fake_graph.client()` in place of a real `httpx.AsyncClient`.
