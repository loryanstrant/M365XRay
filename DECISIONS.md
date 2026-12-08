# Decisions

Dated entries, newest first. Each records the decision, why, and a one-line reusable lesson.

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
