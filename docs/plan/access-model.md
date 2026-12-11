# Access model

Four roles, each granted by membership of an Entra group configured in Settings (as in the
sibling Cowork Insights). Membership is re-checked on every request; a role baked into a token is
never trusted. Groups only add access. A blank role group admits nobody. A local admin account
remains as a break-glass path.

| Role | Granted by | Sees |
|---|---|---|
| **Person** | Any Entra sign-in in the tenant (optionally limited to the report-access group). Never a local password account, which has no directory identity | **My footprint**: their own groups and Teams owned or joined, sites, devices, licences, Power Platform and Power BI items, Bookings, storage, activity, guests they sponsor, apps they own |
| **Manager** | Derived: the signed-in user has at least one direct report in the collected manager chain (`users.manager_id`). No group | **My team**: everything in *Person* for every member of their **whole reporting line**, with a "direct reports only" toggle; team totals and comparisons; named individuals |
| **Adoption** | Member of the *adoption* group (`adoption_group_id`), or an admin | **Organisation views**: adoption and activity across the tenant, inventory overviews, trends, by department / company / country / office; individuals named where the page is about adoption (top creators, inactive users) |
| **Admin** | Member of the *admin* group (`admin_group_id`), or the local admin | **Everything**, including Concerns, security pages (app credentials, service-principal permissions, admin roles, external sharing), Settings, Run history, `Run now`, demo data |

## Settings

Three group fields in Settings → Sign-in and access groups (`app_config`):

| Field | Effect when blank |
|---|---|
| `report_access_group_id` — report access (optional front door) | Anyone in the tenant may sign in with Entra |
| `adoption_group_id` — adoption | Nobody is adoption (admins still see everything) |
| `admin_group_id` — admin | Nobody is admin except the local admin account |

Membership is checked through Graph `checkMemberGroups` with a five-minute cache; a failed check
denies.

## Implementation

- `api/auth.py`: `require_person`, `require_manager` (manager, adoption or admin),
  `require_adoption` (admin implies), `require_admin`; `get_roles` resolves all four once per
  request. Object scope: `person_in_scope` / `require_person_in_scope` (404 when out of scope) and
  `team_members` (own line; another manager's line for adoption and admin only).
- `api/scope.py`: `reporting_line(session, manager_id, *, direct_only=False)` — a level-by-level,
  cycle-safe walk of `users.manager_id`, one query per level. Empty until the `users` table
  exists (phase 1), so nobody is a manager yet.
- `api/routers/audience.py`: `person_router` (`/me/...`), `manager_router` (`/team/...`) and
  `adoption_router`, each gated at the router. Admin pages stay on `api/routers/admin.py`.
- `api/routers/managers.py` (issue #21): `GET /inventory/managers` lists managers (adoption);
  `GET /inventory/managers/{id|me}/team` is a reporting line for `require_manager` callers, own
  line and lines below it for managers, any line for adoption, 404 otherwise.
- `GET /auth/me` returns `is_admin`, `is_adoption`, `is_manager`, `has_person_view`; the front
  end gates nav, routes and fetches on them.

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

## Decisions settled in phase 6 (default chosen 11 Dec 2026, change if wanted)

- **Security pages:** adoption users do **not** see them, not even read-only. Concerns, app registrations, service
  principals, admin roles, cross-tenant access and sharing exposure stay admin only, as now.
- **Small groups in department breakdowns:** in adoption views that break people down by department, a department with
  fewer than **5** people is folded into "Other" (constant `MIN_GROUP_SIZE = 5`). No adoption view builds such a
  breakdown yet (the Users page lists department values only as filter choices), so nothing is folded today; the first
  breakdown chart must apply this rule.
- **Guests a person sees:** only the guests they **sponsor**. A guest they merely invited, without being the sponsor,
  is not shown to them (My footprint "Guests sponsored" lists sponsored guests only).

## Team views (issue #58)

My team (`/my-team`) and Users by manager (`/managers`) are one server-sorted, server-filtered table over a reporting
line, read from the stored footprint table. A manager's line is always their own (`me`, or a person below them); another
manager's line returns 404 for a manager and is open to adoption and admin roles. A person with no reports gets 403.
Counts drill to the matching list filtered to that person where the viewer's role may open that list (Groups owned, for
adoption and admin roles) and otherwise to the person's User 360; names open User 360.
