# Collector: `entra.role_assignments` (Admin roles)

Entra ID admin roles and who holds them. Checked against Microsoft Learn on 9 December 2026 and
probed read-only against the live test tenant (status codes and counts only).

| | |
|---|---|
| Endpoints | `GET beta/roleManagement/directory/roleDefinitions?$select=…,isPrivileged` (v1.0 if beta fails); `GET v1.0/roleManagement/directory/roleAssignmentSchedules?$expand=principal` (active); `…/roleEligibilitySchedules?$expand=principal` (eligible); fallback `GET v1.0/roleManagement/directory/roleAssignments?$expand=principal` |
| Application permissions | **`RoleManagement.Read.Directory`** (definitions and assignments; `Directory.Read.All` also works). **Optional:** `RoleAssignmentSchedule.Read.Directory`, `RoleEligibilitySchedule.Read.Directory` for the PIM schedules (`RoleManagement.Read.Directory` also grants them; `Directory.Read.All` does not) |
| Licence | PIM schedules and eligible assignments need Entra ID P2 or Governance. Not needed for the fallback |
| Depends on | `entra.users`, `entra.groups` (principal types when Graph doesn't expand them) |
| Default schedule | Daily |
| Tables | `role_definitions`, `role_assignments` (kind `active` / `eligible`, source `pim` / `directory`) |
| Page | Admin roles (admin only). API under `/admin/roles`; the page is `/admin-roles` |

## What differs from the plan

- `isPrivileged` is only on the **beta** `unifiedRoleDefinition`; v1.0 omits it. Live: v1.0 returned
  no flag, beta returned it for every definition.
- The schedules have their own least-privileged permissions. On the live app (only
  `Directory.Read.All`) all four PIM endpoints returned 403; definitions and `roleAssignments`
  worked.

## Outcomes

- Without the PIM permissions, or when Graph refuses or the tenant lacks P2: active assignments come
  from `roleAssignments` (permanent, no dates), eligible is skipped, and the reason shows on the
  page and in the run detail (`eligible_skipped_reason`). The run still succeeds.
- Active and eligible rows are swept separately, so a skipped eligible read keeps stored rows.
- Principal types: `$expand=principal` names each one (`user`, `group`, `servicePrincipal`). If
  Graph refuses the expand (400) the schedules are read without it, and only the principals that
  came back without a type are looked up in Users and Groups, in one shared lookup (chunks of 500
  IDs, `_known_principals`); a principal in neither is `unknown`. The collector never loads every
  user and group ID, and the per-assignment check is a set lookup, so the rows are the same as
  before at a fraction of the cost (at 330,000 users the old per-assignment set copies came to
  about 1.3 billion element copies). The run detail counts the lookups
  (`principals_looked_up`, 0 when Graph expanded every principal).
- Time-bound: `scheduleInfo.expiration` `afterDateTime` / `afterDuration`; permanent: `noExpiration`.
- Inactive admins: users holding a role with no successful sign-in for more than 90 days, or never
  (needs sign-in activity from `entra.users`; shown as not available otherwise).
