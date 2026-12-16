# Architecture

## Components

```mermaid
flowchart LR
  subgraph Container["docker compose / Azure Container Apps"]
    FE[frontend<br/>React + Vite, served by api]
    API[api<br/>FastAPI]
    W[worker<br/>scheduler + collectors + derive]
    DB[(PostgreSQL 16)]
  end
  W -->|app-only| G[Microsoft Graph]
  W -->|optional| PBI[Power BI / Fabric admin API]
  W -->|optional| PP[Power Platform API]
  W --> DB
  API --> DB
  FE --> API
  User((Signed-in user)) -->|Entra sign-in or local admin| FE
```

| Part | Responsibility |
|---|---|
| `api/` | Auth (local + Entra OIDC), role checks, REST routes for every page, Settings, admin actions (`Run now`, demo data) |
| `worker/` | APScheduler, the collector registry and runner, Graph / Power BI / Power Platform clients, transforms, derive step, retention pruning |
| `shared/` | Config, DB session, models, crypto (Fernet), version, constants (thresholds) |
| `alembic/` | Migrations — the only way the schema changes |
| `frontend/` | Pages, components, charts; suite UI standard |
| `scripts/` | `seed_demo.py`, `seed_admin.py`, local-account tools, the scale simulator |
| `infra/`, `install/`, `release/` | Bicep, installers and release packaging (as in the sibling repos) |

## Starting point: the Cowork Insights scaffold

Phase 0 copies the scaffold from `M365Copilot-Cowork-Insights` and strips its domain code (tasks,
messages, audit enrichment, costs, Azure OpenAI analysis, catalogue, opportunities). Keep: auth
and OIDC, role groups, app config with Fernet, setup wizard, Settings, Run history (`job_runs`),
About page, branding, installer, Bicep, release packaging, demo-data plumbing.

Cowork Insights is a *customer edition*. M365 X-Ray is a *community edition*, so restore what the
customer edition removed:

- `LICENSE` (MIT), `Community project · MIT-licensed` on the login panel, the About footnote
  `MIT-licensed. Community project — no Microsoft support agreement or SLA.`
- The About page **suite block**, headed **"Part of a suite of Microsoft 365 reporting tools"**,
  listing the siblings with M365 X-Ray highlighted, and the **Created by** card for Loryan Strant
  with the GitHub link.
- Deploy to Azure button, `.github/workflows/publish-images.yml`, GitHub push mirror.
- Login: Entra first with the `or admin sign-in` divider.

Names: product **M365 X-Ray** everywhere visible; Python package `m365_xray`; front-end package
`m365-xray-frontend`; localStorage prefix `mxr_`; images `m365-xray-api`, `m365-xray-worker`.

## Collector framework

A **collector** collects one kind of object (or one relationship) from one source.

```python
@collector(
    id="entra.groups",
    title="Groups",
    source="graph",                 # graph | powerbi | powerplatform | reference
    depends_on=["tenant.organisation"],
    permissions=["Group.Read.All"],
    default_schedule="weekly",
    phase=1,
)
async def collect_groups(ctx: CollectorContext) -> CollectorResult: ...
```

- **Registry and DAG.** Collectors declare `depends_on`. A *collection run* topologically sorts
  the enabled collectors and runs each once its dependencies have succeeded in the same run (or
  have a recent enough successful result). A failed dependency skips its dependants with a
  reason.
- **Fetch → transform → upsert.** Fetching is I/O only (paging, `$batch`, backoff). Transforming is
  a pure function from API payloads to row dicts (unit-tested against `tests/payloads/`).
  Upserting writes current-state rows, marks rows not seen in a *complete* run as deleted, and
  appends change-log rows.
- **Isolation.** Every collector can be run on its own: `Run` per collector in the UI, and
  `python -m worker.run <collector-id>` for development. A one-collector run uses existing
  foundation data rather than re-collecting it.
- **Telemetry.** Each collector run writes a `collector_runs` row: start, end, status
  (succeeded / partial / failed / skipped), items read, rows inserted/updated/deleted, API calls,
  throttling waits, and the error or skip reason. The *Run history* page shows these.
- **Prerequisite checks.** Before running, a collector checks its source is configured and its
  permissions are in the token's `roles`. Missing → *skipped* with a plain-language reason and a
  link to the Setup guide section.
- **Concurrency.** Bounded per API host (a semaphore per host), adaptive on 429s.
- **Resumability.** Long collectors (per-group, per-site fan-out) checkpoint their position so a
  restarted worker continues rather than starts over.

Built in issue #5: `worker/collectors/` (registry, `CollectorContext` / `CollectorResult`,
prerequisite checks, `run_collection(session_factory, *, trigger, collector_ids=None)`),
`worker/graph.py` (paging, `$batch`, delta, throttling, per-host concurrency, skip detection) and
`shared/upsert.py` (`upsert_objects`, `soft_delete_missing`, `mark_deleted`). Collectors run one at
a time in dependency order; concurrency is inside each collector. Rows not seen are soft-deleted
by the runner only after a collector succeeded with a complete enumeration. Decisions and the
Microsoft Learn pages checked are in `DECISIONS.md` (2026-12-08, issue #5).

## Scheduling

- Default: one full collection run **weekly** (configurable day and time, tenant time zone).
- Per-collector override (for example licences daily, Power BI fortnightly, or *off*).
- `Run now` (all), `Run <collector>` (one) — admin only.
- One collection run at a time; a second request queues.

Built in issue #6 (`worker/scheduler.py`, `api/routers/runs.py`): the API queues `Run` requests in
`run_requests`; the worker claims them one at a time (`FOR UPDATE SKIP LOCKED`) and calls the
derive step (`worker.derive.run_derive`) after every run. `python -m worker.run` runs it too (since #105), so a one-collector run from the CLI rebuilds concerns and states. The worker ticks daily at
the configured time (default Saturday 01:00, tenant time zone, `run_schedule`); on each tick
`daily` collectors are due, `weekly` ones on the configured day, `fortnightly` / `monthly` ones on
that day once 13 / 27 days have passed since their last success. *Off* also disables the
collector for `Run now`; `Run <collector>` still runs it. A worker restart requeues the request it
was running. Details in `DECISIONS.md` (2026-12-08, issue #6).

## History

The original replaced every table on every run. M365 X-Ray keeps history in two compact forms,
both pruned by a **retention setting** (default 104 weeks, admin-editable):

1. **Run metrics** — after each run the derive step writes aggregate figures to `run_metrics`
   (`run_id`, `metric`, `dimension`, `value`): counts by type and state (users, guests by
   activity, groups by type and activity state, sites by template, storage totals, licence
   assigned/available per SKU, concerns per check …). Trend charts read these, so they stay cheap
   at 330,000 users.
2. **Change log** — the upsert step writes `object_changes` (`run_id`, `object_type`,
   `object_id`, `change` = added / removed / changed, `field`, `old`, `new`) for a defined set of
   tracked fields per object type. "What changed since last run" and per-object history read
   these.

Current-state tables keep `first_seen_run_id`, `last_seen_run_id` and `deleted_at`, so "created
in the last 30 days" and "removed since last run" need no snapshots. Measure the storage cost in
phase 2 with the scale simulator before adding anything heavier.

Built in issue #7: `shared/history_models.py` (tables and `ObjectMixin` with the tracked-field
declaration), `shared/history.py` and `worker/retention.py`. Collectors write the change log by
upserting through `shared.history.upsert_with_history` (it snapshots the tracked fields, calls
`shared.upsert.upsert_objects`, and diffs only the keys the upsert reports as changed). Removals
are logged by the derive step from `deleted_at` (the runner's sweep does not report which rows it
deleted). Retention prunes on each table's `recorded_at`, in batches, at the end of every derive.

## Derive step

Runs after every collection run (and after a one-collector run) and **rebuilds wholesale**:

- derived columns and states (group activity state, site active/stale, guest activity, device
  staleness, licence health, service-principal risk flags);
- `concerns` — one row per failing object per check, with evidence and a suggestion;
- `run_metrics` for the run.

Deterministic, idempotent, pure functions where possible, each tested. Thresholds come from
`shared/thresholds.py`, with the editable ones stored in `app_config`.

Built in issue #7 as a skeleton: `worker/derive.py`, `run_derive(session_factory,
collection_run_id)`, called by the scheduler after every run. Steps register with
`@derive_step(name, order=…)` and run in their own transaction each; a failing step is recorded
and the rest still run. Metrics the steps add replace the run's `run_metrics` wholesale, then
the retention prune runs, and the outcome goes to `collection_runs.stats["derive"]`.

## Identity resolution

`principals` maps every known identifier to an Entra object ID: user and guest object IDs, UPNs
(lower-cased), primary SMTP and proxy addresses, OneDrive URLs. Collectors that receive UPNs or
email addresses (usage reports, search results, Power BI, Bookings) resolve them through it at
ingest. Unresolved identifiers are kept as text and counted in the run telemetry. Concealed names
in usage reports (privacy setting on) are detected and reported, not resolved.

Built in issue #7: `shared/principals.py`. Pure normalisers and `resolve()`, row builders from
Graph user and group payloads (`rows_from_user` reads `mySite` for the OneDrive URL when
selected), and a per-run `Resolver` whose `telemetry()` (identifiers, resolved, unresolved,
concealed, empty, a sample of unresolved values) a collector puts in
`CollectorResult.detail["principals"]`. Concealed names are recognised as 32-digit hex hashes.

## Authentication and authorisation

- App registration (single tenant) with client secret or certificate, created by the PowerShell
  script in the setup wizard (Microsoft Graph PowerShell module, never `AzureAD`/`MSOnline`).
- Optional second redirect URI for Entra sign-in to the app itself.
- Roles in [access-model.md](access-model.md). Enforced in API dependencies; the front end hides
  what the API refuses.

## Deployment

- **Local:** `docker compose up` (Rancher Desktop or Docker Desktop), `.env` from `.env.example`
  with a Fernet key, first-run admin bootstrap, setup wizard.
- **Azure:** Bicep → Container Apps (api, worker) + Azure Database for PostgreSQL Flexible
  Server + Key Vault for the Fernet key; Deploy to Azure button; GHCR images from the GitHub
  mirror, built when a release is created in Gitea (the mirror carries the tag; the workflow
  also creates the GitHub release — `docs/development.md` → Releasing a version). Parameters `adminUsername`, `adminPassword`, `postgresAdminPassword` as in the siblings.
