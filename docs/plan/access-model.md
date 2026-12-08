# Access model

Four roles, each granted by membership of an Entra group configured in Settings (as in the
sibling Cowork Insights). Membership is re-checked on every request; a role baked into a token is
never trusted. Groups only add access. A blank role group admits nobody. A local admin account
remains as a break-glass path.

| Role | Granted by | Sees |
|---|---|---|
| **Person** | Any signed-in user in the tenant (optionally limited to a report-access group) | **My footprint**: their own groups and Teams owned or joined, sites, devices, licences, Power Platform and Power BI items, Bookings, storage, activity, guests they sponsor, apps they own |
| **Manager** | Derived: the signed-in user has direct reports in Entra (`manager` attribute) | **My team**: everything in *Person* for every member of their **whole reporting line**, with a "direct reports only" toggle; team totals and comparisons; named individuals |
| **Adoption** | Member of the *adoption* group | **Organisation views**: adoption and activity across the tenant, inventory overviews, trends, by department / company / country / office; individuals named where the page is about adoption (top creators, inactive users) |
| **Admin** | Member of the *admin* group, or the local admin | **Everything**, including Concerns, security pages (app credentials, service-principal permissions, admin roles, external sharing), Settings, Run history, `Run now`, demo data |

## Rules

- Person and manager routes derive the user from the session — never accept a user ID for "me".
  An object outside the caller's scope returns 404, exactly like one that does not exist.
- Manager scope is computed from the collected manager chain (`users.manager_id`), refreshed every
  run, cycle-safe. A manager with no collected data yet sees an empty state that says so.
- Security-sensitive pages (Concerns, app registrations, service principals, admin roles,
  cross-tenant access, sharing exposure) are **admin only** unless a later decision says
  otherwise.
- Adoption users do not see Settings, Run history detail or credentials.
- The front end hides navigation the user cannot use **and** never fetches data it cannot see.
- Exact page-by-page access is listed in [insights.md](insights.md).

## Open decisions (settle in phase 6)

- Whether adoption users see security pages read-only.
- Minimum group size for department breakdowns in adoption views (the sibling uses a
  `MIN_TEAM_PEERS`-style fold).
- Whether a person can see guests they invited even when they are not the sponsor.
