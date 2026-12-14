# Lineage — what M365 X-Ray replaces

M365 X-Ray rebuilds two earlier attempts at the same idea. Their full documentation (flow and
Logic App catalogues, Dataverse schema, every Power BI page, measure and business rule) is in the
maintainer's private archive repository; this page keeps what the build needs.

## Power Platform and Power BI (2023–2024)

- **Collection:** about 50 Power Automate cloud flows calling Microsoft Graph, the Power BI admin
  API and the Power Platform admin connector with an app registration (client credentials).
- **Storage:** about 50 Dataverse tables in a dedicated Power Platform environment, one per
  collection, flattened with delimited or JSON text columns for owners, permissions and the like.
- **Orchestration:** every flow had an HTTP trigger and was called on a schedule from a central
  management solution in another tenant. **Dropped:** each M365 X-Ray deployment schedules itself.
- **Layering:** foundation flows (users, groups, Power Platform environments, SharePoint sites)
  wrote lists that dependent flows read back (group → Planner/OneNote/mailbox/Teams apps/channels;
  user → photo/To Do/calendar sharing/OneNote; environment → apps/flows; site → lists). **Kept**
  as collector dependencies.
- **Refresh:** every flow emptied its table and reloaded it, so there was no history apart from
  run telemetry. **Replaced** by metrics and a change log.
- **Reporting:** a 59-page Power BI report (six overview pages plus hidden detail pages) with a
  *Concerns* page, a *Users by Manager* page, and thin reports for people managers and individuals
  ("My M365"). No row-level security; manager and personal views relied on filters.
- Ran weekly in a tenant of about 330,000 users.

## M365 Reporter (2024, abandoned)

- 45 Azure Logic Apps on weekly recurrences, writing raw Graph JSON into Azure Table Storage, with
  all shaping in Power Query. No layering; inventory tables wiped each run, usage reports
  appended.
- Added useful data the first build lacked — keep these: site sharing-link counts, sensitivity
  label and unmanaged-device policy; guest sponsors; active vs eligible admin role assignments
  (including group and service-principal principals); per-credential app registration detail;
  OAuth2 permission grants with consent type; Power Platform environment metadata; Teams user
  and team activity detail; Bookings staff roles.
- The reports never got past placeholders.

## What to keep

- The **insight catalogue** — the concerns, derived states and thresholds in
  [insights.md](insights.md).
- The **object 360 pages** — user, group/team, site, app, workspace — and the cross-links.
- The **manager view** — a manager's reporting line and each person's footprint.
- **Layered collection**, `$batch` for per-object detail, Microsoft Search for Loop, Whiteboard,
  Lists and media files, the "All sites" approach where Graph has nothing better.
- Run telemetry (item counts, duration, status) per collector.

## What to design out

| Then | Now |
|---|---|
| Three different user keys (object ID, UPN, email) | One key: Entra object ID, resolved at ingest |
| Wipe and reload, no history | Soft-delete, per-run metrics and change log, retention setting |
| Many-to-many, both-direction relationships; joins on display names | Normalised tables with foreign keys and link tables |
| Delimited owner/permission strings | Link tables (`group_owners`, `app_permissions` …) |
| Thresholds scattered and inconsistent (90/180/365/730 days) | One constants module, editable in Settings |
| Hard-coded home tenant ID, organisation name, 100 GB mailbox quota | Read from the tenant (`organization`, mailbox quota from the usage report) |
| Manager and personal views enforced by report filters | Server-side role checks on every request |
| Visuals bound to tables that no longer exist; duplicate pages | One page per purpose; tests for each API route |
| Legacy `AzureAD` PowerShell module in setup scripts | Microsoft Graph PowerShell setup script in the wizard |
| Central management tenant | Self-scheduling deployment |
