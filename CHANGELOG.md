# Changelog

## Unreleased

- Add CI and the test harness (#9): a Gitea Actions workflow (`.gitea/workflows/ci.yml`) runs
  pytest, a migration test against `postgres:16-alpine` (upgrade → downgrade → upgrade, then
  `alembic check` for drift) and the front-end type-check and build on every pull request; the
  GitHub mirror's `tests.yml` runs the same jobs. Add synthetic Graph payload builders and a fake
  Graph (`tests/payloads/graph.py`, `fake_graph` and `graph_client` fixtures) for paged, empty,
  throttled, unavailable, partial `$batch` and delta responses. A local `.env` no longer changes
  test results.
- Add the collector framework (#5): the `@collector(...)` registry with dependency validation,
  a DAG runner (`worker.collectors.runner.run_collection`) that skips dependants of a failed
  collector and reuses existing data for one-collector runs, prerequisite checks that skip with a
  plain reason and a Setup guide link (connection, permissions, licences, optional sources), soft
  delete only after a complete run, checkpoints for resumable fan-out, and
  `python -m worker.run <collector-id>`. The Graph client gains per-host concurrency,
  `Retry-After` and backoff for 429/503/504 with a shared pause per host, `$batch` (≤20, throttled
  items retried), delta queries with resync, and permission and licence detection. Migration 0003
  adds `collector_runs`, `collector_state` and `collection_runs.trigger` / `collector_id`; Run
  history nests each run's collector rows. No real collectors are registered yet.
- Add the four-role access model (#4): person, manager, adoption and admin, re-checked on every
  request. One adoption group replaces the organisation-view and executive-view groups
  (migration 0002); admins now see everything; managers are derived from the collected manager
  chain (`api/scope.py`, empty until phase 1). Per-audience routers (`/me`, `/team`, adoption),
  out-of-scope objects return 404, and `/auth/me` reports `is_admin`, `is_adoption`, `is_manager`
  and `has_person_view` for the front end to gate routes and fetches on.
- Add the phase 0 scaffold (#1), copied from the Cowork Insights sibling and stripped of its
  domain code: tasks, messages, audit enrichment, costs, Azure OpenAI analysis, catalogue,
  opportunities, backfill and demo data (demo data returns in #8). Renamed to M365 X-Ray: the
  `m365_xray` Python package, `m365-xray-frontend`, the `mxr_` browser storage prefix, the
  `m365-xray-api` and `m365-xray-worker` images, and version 0.1.0. A fresh initial migration
  creates the platform tables. Runs locally under Rancher Desktop or Docker Desktop on ports 8005
  (dashboard) and 5437 (Postgres); see the README quick start and `docs/development.md`.
- Add the M365 X-Ray logo (`frontend/public/app-logo.png`, `favicon.png`), with the SVG source
  and the lockup in `docs/branding/`.
- Add the build plan (`docs/plan/`), agent instructions (`AGENTS.md`, `CLAUDE.md`,
  `.github/copilot-instructions.md`), decisions log, README and MIT licence.
