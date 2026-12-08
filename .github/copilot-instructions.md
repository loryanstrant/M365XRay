# Copilot instructions — M365 X-Ray

The standing rules for this repository are in [`AGENTS.md`](../AGENTS.md); the build plan, data
model, collector catalogue and insight catalogue are in [`docs/plan/`](../docs/plan/README.md).
Follow them. In short:

- Python 3.12 / FastAPI / SQLAlchemy async / Alembic / PostgreSQL 16 worker and API; React + Vite
  + TypeScript + Tailwind front end; Docker; Bicep → Azure Container Apps.
- App-only Microsoft Graph, Power BI and Power Platform access; page, batch, back off on 429,
  design for 330,000 users; optional sources are skipped with a reason, not failed.
- One identity key (Entra object ID); soft-delete; history as per-run metrics plus a change log;
  derived data rebuilt wholesale; pure, tested transforms; no real tenant data in the repo.
- Four roles (person, manager, adoption, admin) enforced on the server.
- Build and test in stages: verify each endpoint against current Microsoft docs before coding it,
  and make every collector runnable on its own.
- Suite UI standard, British/Australian spelling, buttons say "Run".
- Branch + Gitea PR; never merge; update CHANGELOG, DECISIONS and docs in the same change.
