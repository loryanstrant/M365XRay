# AGENTS.md — M365 X-Ray

<!-- navgen:start-here:begin -->
## Start here (generated)

1. Read [NAVIGATION.md](NAVIGATION.md) - the repository map: docs, headings,
   entry points, public symbols, operations.
2. Use [`.agent/navigation.json`](.agent/navigation.json) when structured paths
   are easier to consume than prose.
3. Use the Gitea MCP server for live state: issues, pull requests, CI results.

Do not hand-edit `NAVIGATION.md` or `.agent/navigation.json`; they are generated
by navgen (`tools/navgen/navgen repo` in dev-standards) and refreshed nightly.
<!-- navgen:start-here:end -->


Standing rules for any coding agent (Claude Code, GitHub Copilot, others) working in this
repository. `CLAUDE.md` and `.github/copilot-instructions.md` both defer to this file.

## What this project is

**M365 X-Ray** is a self-hosted, containerised tool that inventories an entire Microsoft 365 tenant
— people, guests, groups, Teams, SharePoint and OneDrive, devices, licences, apps and service
principals, admin roles, Bookings, Planner, OneNote, Power Platform and Power BI — and reports on
it in a connected way: who owns what, how active it is, how objects relate, what has changed
and what is risky. It goes beyond the Microsoft 365 admin centres by joining domains together
(user → devices, groups owned, sites, apps, flows, reports; group → team, site, channels, plans,
notebooks, apps) and by flagging governance concerns.

It is a ground-up rebuild of an older Power Platform / Power BI solution and an
abandoned Azure Logic Apps rewrite (M365 Reporter). The plan, the insight catalogue and the
lessons from those builds are in [`docs/plan/`](docs/plan/README.md). Read that first.

It is a **community project, MIT-licensed**, and one of Loryan Strant's suite of Microsoft 365
reporting tools. It shares their scaffold and UI standard; keep it consistent with them.

## Stack (do not substitute without being asked)

- **Backend / worker:** Python 3.12, FastAPI, SQLAlchemy 2.x (typed, async), Alembic, httpx (async),
  MSAL, APScheduler, Pydantic v2 + pydantic-settings, psycopg (v3).
- **Database:** PostgreSQL 16. Every schema change goes through an Alembic migration.
- **Frontend:** React 18 + Vite + TypeScript + Tailwind CSS 3 (blue `brand` palette, `.card` /
  `.btn-*` / `.input` / `.muted` component classes), React Router, Recharts (ECharts only by
  exception — treemap, sankey, network graph — with a comment saying why). FastAPI serves the
  built bundle in production.
- **Packaging:** Docker + docker compose (runs under Rancher Desktop or Docker Desktop). Cloud:
  Bicep → Azure Container Apps + Azure Database for PostgreSQL, with a Deploy to Azure button.
- **Secrets:** encrypted at rest with Fernet; client secret entered in Settings, write-only.
- A language model is an **optional** dependency, used only by Ask (`docs/plan/ask.md`): a Responses API
  endpoint configured in Settings, off until an admin enables it. Everything else works without it.

The scaffold comes from the sibling `M365Copilot-Cowork-Insights` repository (auth, roles, Entra
sign-in, setup wizard, installer, branding, run history). That repo is a *customer edition*; this
one is a *community edition* — see the UI standard notes in `docs/plan/architecture.md`.

## Build in stages — mandatory

The original solution was last run in mid-2024 and Microsoft's APIs have changed since. **Nothing
is assumed to work until it has been run.**

- Work phase by phase (`docs/plan/phases.md`), and inside a phase, collector by collector.
- For every collector: confirm the endpoint, version (v1.0 vs beta), permission and licence
  requirement against current Microsoft Learn docs **before** writing it; record anything that
  differs from the plan in `DECISIONS.md` and update `docs/plan/collectors.md` in the same change.
- Each collector must be runnable on its own (`Run` for one collector from the UI and the CLI) so
  it can be tested live in isolation before the next one is built.
- A phase is not done until it has been run against a real tenant by the maintainer and the
  results checked. Agents work against demo data and synthetic payloads; they never have tenant
  credentials.

## Microsoft Graph and other APIs

- App-only (client credentials) via MSAL. Credentials live in the `app_config` table (secret
  Fernet-encrypted), entered in Settings — never in env files or code.
- Always page (`@odata.nextLink` / continuation tokens). Always honour `429` and `503` with
  `Retry-After` and exponential backoff. Use `$select` everywhere; use `$batch` (max 20) for
  per-object detail; use delta queries where Graph offers them.
- Design every collector for a **330,000-user tenant**. No per-user calls where a tenant-wide
  endpoint or report exists; bounded concurrency per API host; record duration and item count.
- Graph usage reports may have names concealed (tenant privacy setting). Detect it
  (`admin/reportSettings`) and show it in the UI rather than silently failing to join.
- Power BI and Power Platform have their own setup (Power BI admin API tenant setting + security
  group; Power Platform management app registration) and no on/off switch: they are always
  collected. A collector whose source is not configured or whose permission is missing is
  *skipped with a reason*, not failed.
- Never hard-code a tenant, domain, SKU, client id or secret.

## Data rules

- **One identity key:** the Entra object ID. Sources that give only a UPN or email are resolved to
  an object ID at ingest (`principals` lookup); keep the original value too, and record rows that
  could not be resolved.
- Current-state tables hold the latest view of every object, with `first_seen_run_id`,
  `last_seen_run_id` and `deleted_at` (an object missing from a complete run is soft-deleted,
  never hard-deleted).
- History is kept as per-run aggregate metrics and an object change log, both pruned by the
  retention setting (`docs/plan/architecture.md` → History). Never "wipe and reload" a table.
- Transforms are **pure functions** with unit tests against synthetic payloads in
  `tests/payloads/`. Never commit real tenant data, real names, real IDs or screenshots
  containing them.
- Derived data (concerns, activity states, risk flags, metrics) is rebuilt wholesale by the derive
  step after every run, never updated piecemeal. Thresholds live in one constants module and are
  editable in Settings where the plan says so.
- Name tables and columns after Microsoft 365 concepts (`users`, `groups`, `sites`,
  `service_principals` …). Do not reuse table, column or prefix names from the original
  solution's schema.

## Access model

Four roles, from Entra groups configured in Settings and re-checked on every request
(`docs/plan/access-model.md`): **person** (own footprint), **manager** (their reporting line),
**adoption** (organisation-wide adoption and inventory views), **admin** (everything, plus
Settings). A local admin account remains as break-glass. Routes *and* data fetches are gated on
the server; the front end only hides what the server already refuses.

## UI

- Follow the suite UI standard: 240 px left sidebar, split-panel login with Entra first, `.card`
  surfaces, `max-w-[1600px]` content, `text-2xl font-bold` page titles, every colour utility with
  its `dark:` counterpart, `KpiCard`, `ChartCard`, `chartTheme`, `EmptyState`.
- British/Australian spelling, sentence case, "you". Buttons that trigger collection say **Run**
  (`Run now`, `Run <collector>`); history is **Run history**.
- Every object page links to its related objects. Status is shape + word, never colour alone.
- **Every table** is sorted alphabetically by default (by its name / display-name column, or the
  first text column when there is no name), and offers sorting on its columns and filtering
  (at least a text search; plus a filter for each low-cardinality column such as type or state).
  Server-paged tables sort and filter on the server. This applies to every list, including small
  tables inside 360 pages and Settings.
- Demo data is opt-in (`scripts/seed_demo.py`, `POST /admin/seed-demo`, Settings buttons) and
  never seeded or wiped automatically.

## Validation

Once the scaffold lands (phase 0) the expected gates are:

- Build: `docker compose build`; front end `cd frontend && npm ci && npm run build` and
  `npx tsc --noEmit`.
- Test: `pip install -e ".[dev]"` then `pytest -q` (targeted files first).
- Migrations: upgrade → downgrade → upgrade on a throwaway `postgres:16-alpine` container.
- UI changes: screenshots (light and dark, demo data only) in the pull request.

## Workflow

- Gitea (`gitea.strant.com/loryanstrant/M365XRay`) is the source of truth; GitHub is a push mirror.
  Work on a branch, one logical change per branch, PR on Gitea against `main`. **Do not merge
  pull requests**; the maintainer merges.
- Work is tracked as Gitea issues grouped into one milestone per phase. Reference the issue in
  the PR (`Closes #n`).
- Imperative commit subjects; a body explaining why. Update `CHANGELOG.md`, `DECISIONS.md` (dated
  entry + one-line lesson for any non-obvious choice) and the affected `docs/` in the same change.
- Every collector change includes its `docs/collectors/<id>.md` page (dashes for dots), covering
  change detection, caps, identity resolution and skip reasons. Every derived value or concern
  change updates `docs/calculations.md` (exact rule, thresholds, Settings key) in the same PR, so
  the maintainer can validate the logic.
- Never commit secrets, `.env`, tenant data or credentials.
