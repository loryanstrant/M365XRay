# Decisions

Dated entries, newest first. Each records the decision, why, and a one-line reusable lesson.

## 2026-12-08 — Four-role access model (issue #4)

**The organisation-view group becomes the adoption group; the executive-view group goes.**
Migration 0002 renames `org_view_group_id` to `adoption_group_id` (both grant organisation views
with people named, so a configured value keeps its meaning) and drops `exec_view_group_id`
(totals-only has no M365 X-Ray role). *Lesson: rename a column when its meaning carries over,
drop it when it doesn't.*

**Admins see everything, reporting data included** — the reverse of Cowork Insights, where
administering granted no reporting data. Admin implies adoption, so one flag gates organisation
views. *Lesson: say which way a sibling's rule is flipped, or the copied code flips it back.*

**Manager routes admit managers, adoption and admin; another manager's line is adoption and
admin only.** That follows the page-access table in `insights.md` ("My team: adoption — any
manager"). A manager asking for a line outside their own gets 404. *Lesson: scope by object, not
only by route.*

**The manager chain is walked level by level with a visited set.** One query per level of the
reporting line, so a 330,000-user tenant costs a handful of queries, and a cycle in directory
data ends the walk. The default provider reads `users` from model metadata and returns nothing
until phase 1 defines it, so the dependency is wired before the data exists. *Lesson: wire the
dependency against an interface that fails closed while its data is missing.*

**Local accounts are never person or manager, and an Entra token's role claim is ignored.** Only
the Entra object ID counts as a directory identity; an Entra sign-in is always treated as a
viewer and everything above that comes from groups per request. *Lesson: the token says who you
are, never what you may see.*

## 2026-12-08 — Phase 0 scaffold (issue #1)

**`job_runs` is carried over as `collection_runs`.** The scaffold's run table takes the planned
name but keeps its existing columns; issue #6 reshapes it and adds `collector_runs`. *Lesson:
rename to the target early so later migrations change shape, not names.*

**The initial migration holds only the tables the scaffold uses:** `app_config`, `app_users`,
`collection_runs` and `branding_asset`. The other platform tables in `docs/plan/data-model.md`
arrive with issues #5–#7. *Lesson: create a table in the change that first uses it.*

**The four-role model waits for issue #4.** The scaffold's report-access, organisation-view,
executive-view and admin groups stay for now; the demo-persona and local evaluation accounts were
removed. *Lesson: strip what is unsafe now, replace what works later in its own change.*

**Customer branding is kept as scaffold for now.** The organisation logo and accent colour
feature still works; whether a community edition keeps it, given the suite standard's single blue
palette, is an open question for issue #2. *Lesson: removing a working feature is cheap later;
re-adding it is not.*

**Host ports 8005 / 5437 / 5178** continue the suite's per-solution blocks so the tools run side
by side. Checked clear of Windows reserved port ranges on the maintainer's laptop. *Lesson: check
`netsh int ipv4 show excludedportrange` before picking a port on Windows.*

**`.env.example` defaults to `APP_ENV=development`** with the suite placeholders
(`dev-insecure-change-me`, `admin` / `change-me`) so `docker compose up` works first time;
production refuses them. *Lesson: make the first run easy and the unsafe run impossible.*

**`requirements.lock` was regenerated with the existing pins kept.** Only `openai` and the five
packages only it needed were dropped. *Lesson: a scaffold copy should change dependencies by
subtraction, not by upgrade.*

## 2026-12-08 — Initial plan

**Rebuild on the sibling scaffold, starting from Cowork Insights.** It already has the four-role
access model, Entra sign-in, setup wizard, installer and Run history. It is a customer edition,
so the community-edition parts (MIT wording, suite block, GitHub link, Deploy to Azure, public
images) are restored. *Lesson: start from the sibling with the hardest parts already solved, then
diff against the UI standard.*

**No central management tenant.** Each deployment schedules its own collection: weekly by
default, overridable per collector, with `Run now` and single-collector runs. *Lesson: a remote
orchestrator was the biggest operational burden of the original.*

**Keep layered collection as a dependency graph.** Foundation collectors (users, groups, sites,
environments, workspaces, licences) run first; dependants read their results. *Lesson: re-listing
the tenant in every collector is what makes large tenants slow.*

**History as run metrics plus a change log, not full snapshots.** At 330,000 users, weekly full
snapshots of every object would grow quickly; aggregates per run give trend charts and a change
log gives "what changed" and per-object history. Current-state rows carry first-seen, last-seen
and soft-delete markers. Retention is an admin setting (default 26 weeks). Re-assess with the
scale simulator in phase 2. *Lesson: store what the charts need, not everything the API returned.*

**One identity key.** Everything that refers to a person resolves to the Entra object ID at
ingest. *Lesson: the original's mix of object ID, UPN and email keys caused most of its modelling
problems.*

**Four roles: person, manager, adoption, admin.** Manager scope is the whole reporting line with a
direct-reports toggle; admins see everything. *Lesson: report filters are not security; enforce
scope on the server.*

**Copilot usage is out of scope** (the sibling Usage Reporter covers it). **Power BI and Power
Platform stay in, as optional sources** with their own setup. *Lesson: optional sources must skip
with a reason, never fail the run.*

**Build and test in stages.** The original was last run in mid-2024; every endpoint is verified
against current documentation before it is coded, and every collector is run on its own before
the next is built. *Lesson: assume nothing from a two-year-old integration still works.*

**Phase order:** scaffold; foundations (organisation, licences, users, groups, devices, guests,
Bookings); security and concerns; groups and Teams; SharePoint and OneDrive; Power Platform and
Power BI; activity and personal views (1.0.0); later features.

**Suite heading renamed** to "Part of a suite of Microsoft 365 reporting tools" so a non-Copilot
tool belongs; sibling repos follow in their own issues.
