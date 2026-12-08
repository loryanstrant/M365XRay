# Changelog

## Unreleased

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
