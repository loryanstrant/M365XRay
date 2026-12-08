# Development

Notes for contributors. To run M365 X-Ray locally, start with the quick start in the
[README](../README.md#quick-start-local). The standing rules for code changes are in
[AGENTS.md](../AGENTS.md).

## Repository layout

| Folder | What it holds |
|---|---|
| `api/` | FastAPI app: routes, sign-in (local and Entra), run history; serves the built SPA in production |
| `worker/` | Scheduled and on-demand collection runs |
| `shared/` | Code both use: settings, database models and session, encryption, security, migration runner |
| `alembic/` | Database migrations (`alembic/versions/`) |
| `frontend/` | React 18 + Vite + TypeScript + Tailwind SPA |
| `scripts/` | Command-line helpers (for example `seed_admin.py`) |
| `infra/` | Bicep for Azure Container Apps and Azure Database for PostgreSQL, plus the Deploy to Azure template |
| `install/` | Installer scripts and the compose file used by the release package |
| `release/` | Builds the release package |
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

## Migrations

Every schema change is an Alembic migration in `alembic/versions/`. The API applies pending
migrations when it starts (`shared/migrate.py`).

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
