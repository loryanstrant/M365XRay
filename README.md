# M365 X-Ray

M365 X-Ray is a self-hosted reporting tool for organisations running Microsoft 365.
It connects people, groups, services and activity so you can see what needs attention,
why it matters and who can act. It runs in containers with PostgreSQL.

> Community project, MIT-licensed. Not covered by a Microsoft support agreement.

**[Operator guide](docs/operator-guide.rst)** — deploy X-Ray, connect a tenant and keep collection running.

[Quick start](#quick-start-local) · [First run](#first-run-checklist) ·
[Configuration](#configuration) · [Security and privacy](SECURITY.rst) ·
[Operations](#operations-and-troubleshooting)

## Screenshots

### Overview

Start with the services and people in your organisation. Screenshots use fictional data.

![M365 X-Ray overview](docs/screenshots/overview.png)

### Groups and Teams

Filter groups with no recorded owner and inspect the selected group's membership and activity.

![Groups without owners and the selected group's details](docs/screenshots/groups-filtered.png)

**How fast is the tenant growing?** Compare six months of changes across services.

![Six months of tenant growth in dark mode](docs/screenshots/admin-trends.png)

Select a screenshot below to open it at full size.

| Where are licences running low? | Ask about available seats |
| --- | --- |
| [![Licence utilisation by product](docs/screenshots/admin-licences.png)](docs/screenshots/admin-licences.png) | [![Illustrative Ask answer about licence capacity](docs/screenshots/ask-answer.png)](docs/screenshots/ask-answer.png) |
| **Which concerns need attention?** | **Investigate groups without owners** |
| [![Severity breakdown and credential expiry trend](docs/screenshots/concerns-overview.png)](docs/screenshots/concerns-overview.png) | [![Evidence and next steps for ownerless groups](docs/screenshots/admin-concerns.png)](docs/screenshots/admin-concerns.png) |
| **Compare group types and privacy** | **My team: spot adoption gaps** |
| [![Group types, ownership and privacy](docs/screenshots/admin-groups-overview.png)](docs/screenshots/admin-groups-overview.png) | [![Activity across direct reports](docs/screenshots/my-team.png)](docs/screenshots/my-team.png) |

**My M365** brings your activity, assets and sponsored guests together.

[![Personal inventory and activity in My M365](docs/screenshots/my-m365.png)](docs/screenshots/my-m365.png)

## What to try

| Question | Start here | What to do next |
|---|---|---|
| Is a quiet team ready to archive? | Group activity, SharePoint lists and Planner | Compare dates across services and ask the owner what still depends on the team. |
| What might break when someone leaves? | User details | Check ownership and arrange a handover. Verify flow connections separately in Power Automate. |
| Who runs an official-sounding calendar? | Bookings | Check staff roles and confirm the name with the relevant department. |
| Who can confirm whether a guest still needs access? | Guests | Compare sponsor, invitation state and last successful sign-in. |
| Which teams need another owner? | Groups & Teams | Check for zero owners, then sort by owner count to find teams with just one. |
| Who might share a useful practice? | My team | Ask what works for them. Activity counts are not performance scores. |
| How much storage belongs to this team? | Team and channel storage | Include private and shared channel sites; count the main site only once. |
| Have I built this before? | My M365 | Look across calendars, apps, flows and reports before starting again. |
| Which plans need a follow-up? | Planner | Distinguish empty boards from quiet boards with open work. |
| Will these files fit before migration? | OneDrive accounts | Compare remaining capacity with the incoming data. Check sync separately. |

Available reports depend on access, collection coverage and licensing. See the
[collector reference](docs/collectors/README.md) and [calculation rules](docs/calculations.md).

## Prerequisites and permissions

For a local evaluation, use Docker Compose v2 with Linux containers. Start with fictional
data if you do not have approval to connect a tenant. For a live connection, arrange an
Entra app registration and a Global Administrator or Privileged Role Administrator to
grant consent for the Microsoft Graph **application** permissions you need. The person
running the dashboard does not need a standing Microsoft 365 administrator role.

Review [security and privacy](SECURITY.rst) before connecting. The in-app **Setup guide**
lists every permission alphabetically with the collectors that use it, network destinations,
licence requirements and separate steps for Power BI and Power Platform. The setup script
grants every permission (all read only); if you grant by hand, collectors whose permission is
missing are skipped with the reason.

**Azure:** the [deployment template](infra/azuredeploy.json) is untested. Use the
source build below for evaluation. Do not assume published images are available.

## Quick start (local)

Use the repository root containing [docker-compose.yml](docker-compose.yml).
The dashboard port is published on **all host interfaces** by default. For a local trial,
set `API_PORT=127.0.0.1:8005` in `.env` so Docker binds it only to this computer.
The bundled database port is already bound to loopback.

1. **Install a container engine.** Either works:
   - **Rancher Desktop** on Windows. In *Preferences → Container Engine*, choose **dockerd
     (moby)**, not containerd. You can turn Kubernetes off; it is not needed. In *Preferences →
     Virtual Machine* (or *WSL*), give it enough memory — 6 GB or more — for Postgres, the API, the
     worker and the front-end build.
   - **Docker Desktop.**
2. **Check the ports are free.** M365 X-Ray uses port 8005 for the dashboard and 5437 for its
   database. Windows sometimes reserves ranges of ports. To see them, open a terminal and run:

   ```
   netsh int ipv4 show excludedportrange protocol=tcp
   ```

   If 8005 or 5437 falls inside a listed range, pick other numbers and set `API_PORT` or `DB_PORT`
   in `.env` (next step).
3. **Create `.env`** from [.env.example](.env.example) if it does not already exist.
   Set `APP_ENV=production` and the loopback `API_PORT` above. Keep `.env` private.
4. **Generate a unique `FERNET_KEY`** for this installation. Save it separately from
   database backups. Run locally in a private terminal:

   ```
   docker run --rm python:3.12-slim python -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```
5. **Replace the remaining placeholders before starting.** Use a password manager to
   generate different random values for `SECRET_KEY` (at least 32 characters),
   `ADMIN_PASSWORD` and `POSTGRES_PASSWORD`. Use 48 random letters and digits for each
   to avoid URL and Compose interpolation problems. Choose an `ADMIN_USERNAME`.
6. **Start it.** In a terminal in the project folder, run:

   ```
   docker compose up -d --build
   ```

   The first run takes a few minutes while it builds.
7. **Check startup** with `docker compose ps`. Confirm the API is bound to `127.0.0.1`,
   open <http://127.0.0.1:8005/health>, then sign in at <http://127.0.0.1:8005>
   with your bootstrap administrator account. A healthy API does not mean collection has run.
8. **Stop** with `docker compose down`. The database volume is retained. Do not add
   `-v` unless you intend to remove the volumes and their data.

## First-run checklist

**Explore without connecting:** select **Load demo data** where offered. Check the demo
banner, then try the scenarios above. Before collecting real data, use **Settings → Clear
demo data**. Clearing the fictional rows is not a reset of your accounts or tenant data.

**Connect your organisation:**

1. Open **Setup guide** and select the reports you need. Check the corresponding
   [collector pages](docs/collectors/README.md) for dependencies, limits and skip reasons.
2. In **Create the app registration**, follow the manual Entra instructions or review
   the generated PowerShell script before running it. The script uses PowerShell 7
   and the Microsoft Graph SDK. It can reuse a registration, grant consent and create
   a secret. Confirm the tenant and application first.
3. Enter **Tenant ID**, **Client ID (application ID)** and the client secret **value**,
   not its ID. Select **Save and continue**, then **Test connection**. Review missing
   permissions even if the connection succeeds.
4. In **Settings**, review enabled collectors and schedules. Use **Run history → Run now**
   for an initial collection. Wait for the worker to finish and review each collector.
5. Check **Data freshness** and compare a known group and its owners with your directory.
   Resolve missing data before using a report to make an access or retention decision.

## Configuration

| Setting | When to change it |
|---|---|
| **Settings → Sign-in and access** | For optional Entra sign-in, register the exact Web redirect URI displayed by X-Ray on the configured app registration. Assign access groups and confirm the intended views with a non-admin account before wider rollout. |
| **Settings → schedules** | Enable only needed collectors. Turning off automatic scheduling does not prevent a manual run. A disabled collector is excluded from the general **Run now** action. |
| **Settings → concern thresholds** | Agree on inactivity thresholds with business owners. Check [how each measure is calculated](docs/calculations.md) before changing it. |
| **Settings → Ask** | Keep optional AI features off until your organisation approves the provider and data handling. Inventory lookup does not require AI. |
| `PUBLIC_BASE_URL`, `TRUSTED_PROXY_HOPS` | For a shared installation, use HTTPS and restrict direct access to the backend. Set the external base URL if it cannot be inferred and configure the actual number of trusted proxies. Leave hops at `0` for direct local access. |
| `POSTGRES_*`, `DATABASE_URL` | Use the bundled database or a separately managed one. An explicit database URL overrides the bundled connection settings. Changing the initial password in `.env` does not update an existing database. |

After editing `.env`, run `docker compose up -d` to apply configuration changes.
`ADMIN_USERNAME` and `ADMIN_PASSWORD` bootstrap an empty installation; changing them
does not reset an existing account.

## Operations and troubleshooting

| Symptom | First action |
|---|---|
| Dashboard unavailable | Check `docker compose ps`, the port mapping and `docker compose logs --tail=100 api db`. Check for missing configuration before retrying. |
| Connection succeeds but a report is blank | Check **Run history** for skipped collectors. Review consent, licence coverage, reporting delays and any workload-specific setup. Missing is not zero. |
| Runs remain queued | Check `docker compose logs --tail=100 worker` and database availability. Confirm a subsequent run finishes before relying on the figures. |
| Entra redirects to the wrong address | Compare the Web redirect URI in Entra with the one displayed in Settings when using the intended external URL. |

Before upgrades, record the current revision and back up PostgreSQL, configuration and
the matching encryption key. Test restoration in isolation. Read the [changelog](CHANGELOG.md),
update to the chosen revision and run `docker compose up -d --build`. Check health,
sign-in and the next collection. If the schema changed, recover the matching database
and application together rather than assuming an older image can use a newer schema.

## Data and privacy

The database contains organisational and personal information. Limit report access,
protect exports and agree on retention before collecting live data. See the
[security guide and private reporting instructions](SECURITY.rst).

For contributor setup and hot reload, see [Development](docs/development.md).

## License

[MIT](LICENSE)
