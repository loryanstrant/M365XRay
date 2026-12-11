# Collector: `entra.cross_tenant` (Cross-tenant access)

The default cross-tenant access policy and every partner configuration, with partner tenant names.

| | |
|---|---|
| Endpoints | `GET /v1.0/policies/crossTenantAccessPolicy/default`; `GET /v1.0/policies/crossTenantAccessPolicy/partners` (paged); `POST /v1.0/$batch` of `GET /tenantRelationships/findTenantInformationByTenantId(tenantId='...')`, 20 per batch |
| Version | v1.0 |
| Application permissions | **`Policy.Read.All`** (least privileged; `Policy.ReadWrite.CrossTenantAccess` is higher) and **`CrossTenantInformation.ReadBasic.All`** for names |
| Licence | None for reading the policy |
| Default schedule | Weekly |
| Tables | `cross_tenant_default` (one row), `cross_tenant_partners` |
| Page | Cross-tenant (admin only). API `GET /inventory/cross-tenant` |

Checked against Microsoft Learn on 9 December 2026:
[List partners](https://learn.microsoft.com/en-us/graph/api/crosstenantaccesspolicy-list-partners?view=graph-rest-1.0),
[partner resource](https://learn.microsoft.com/en-us/graph/api/resources/crosstenantaccesspolicyconfigurationpartner?view=graph-rest-1.0),
[findTenantInformationByTenantId](https://learn.microsoft.com/en-us/graph/api/tenantrelationship-findtenantinformationbytenantid?view=graph-rest-1.0).

## What is stored

Nine comparable settings per row: B2B collaboration inbound and outbound, B2B direct connect inbound
and outbound (each as users/groups and applications: access type plus targets), inbound trust
(`isMfaAccepted`, `isCompliantDeviceAccepted`, `isHybridAzureADJoinedDeviceAccepted`) and automatic
user consent (`inboundAllowed`, `outboundAllowed`, "automatic redemption"). For a partner, `NULL`
means the setting inherits the default. Tenant restrictions, identity synchronisation and Microsoft
365 collaboration settings are not read yet.

## Names

Cached in `cross_tenant_partners`; a partner is looked up again only if never resolved, last
errored, or older than 30 days. A 404 is stored as `not_found` (with its lookup time, so it is retried after 30 days). On the
Cross-tenant page such a partner shows "Tenant not found in Microsoft's directory", or "Unknown
tenant (domain)" when people from it were seen in shared channels; see
[teams.external_tenants](teams-external-tenants.md). The API adds `name`, `name_label`,
`name_source`, `not_found` and `inferred_domains` to each partner; "Unnamed tenants" counts partners
no source names.

## Live check

Not yet confirmed: the test tenant's app registration lacked both permissions when this was built
(the probe received 403 on every call). Grant them (re-run the setup script) and run
`python -m worker.run entra.cross_tenant`.
