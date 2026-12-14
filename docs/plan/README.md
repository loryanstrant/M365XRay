# M365 X-Ray — build plan

This folder is the plan for building M365 X-Ray. It was written on 8 December 2026 from an
analysis of the solution it replaces. Keep it current: when the build departs from the plan,
change the plan in the same pull request and add a dated entry to `DECISIONS.md`.

| Document | What it covers |
|---|---|
| [lineage.md](lineage.md) | What the original solution did, how it was built, and what to keep and drop |
| [architecture.md](architecture.md) | Components, the collector framework, scheduling, history, derive step, deployment |
| [data-model.md](data-model.md) | Core tables, keys and relationships |
| [collectors.md](collectors.md) | Every collector by phase: source endpoint, permission, dependencies, notes |
| [api-notes.md](api-notes.md) | What changed in Microsoft's APIs since the original was built, and the preferred approach now |
| [insights.md](insights.md) | Pages, concerns (governance checks), derived states, thresholds, cross-links |
| [access-model.md](access-model.md) | The four roles and what each can see |
| [phases.md](phases.md) | Phases 0–7, the definition of done, and how each phase is tested |
| [../calculations.md](../calculations.md) | Every derived value and concern: exact rules, thresholds, Settings keys, source files |
| [../collectors/](../collectors/) | One reference page per collector: endpoints, change detection, caps, identity resolution, skip reasons |

## The goal in one paragraph

Show everything that exists in a Microsoft 365 tenant, connected: every person, guest, group,
team, site, device, licence, app, admin role, Bookings calendar, plan, notebook, Power Platform
item and Power BI item — who owns it, how active it is, what it is linked to, how it is changing
over time and what needs attention. Admins see everything; adoption teams see the organisation;
managers see their reporting line; everyone can see their own footprint.

## Principles

1. **Connected, not siloed.** Every object page links to its related objects. The joins that the
   original Power BI models struggled with (user ↔ group ↔ team ↔ site ↔ app) are first-class
   relationships in Postgres.
2. **Layered collection.** Foundation collectors (users, groups, sites, environments, workspaces,
   licences) run first; dependent collectors read their results instead of re-listing the tenant.
3. **History, not snapshots.** Nothing is wiped and reloaded. Each run records metrics and a
   change log so trends and "what changed" are real.
4. **Built and tested in stages.** Every collector is verified against current Microsoft
   documentation, built, run on its own and checked against a real tenant before the next.
5. **Scale first.** Designed for 330,000 users; weekly by default, adjustable per collector.
6. **Same family.** Same scaffold, UI standard, setup experience, demo-data model and deployment
   as the sibling Microsoft 365 reporting tools.

## Out of scope

- Microsoft 365 Copilot usage reporting (covered by Microsoft Copilot Insights).
- Central multi-tenant management. Each deployment serves one tenant.
- Writing to the tenant. M365 X-Ray is read-only.

- [ask.md](ask.md): Ask, questions about the tenant in plain language (#67).
