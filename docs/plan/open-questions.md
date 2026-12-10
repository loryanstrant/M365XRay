# Open questions

## Decision needed: Power Platform admin endpoints for DLP and custom connectors (#65, #151)

The `powerplatform.dlp` and `powerplatform.custom_connectors` collectors use the admin endpoints the Power Apps admin
tooling uses (`api.bap.microsoft.com .../scopes/admin/v2/apiPolicies` and `api.powerapps.com .../environments/{env}/apis`
filtered to custom APIs). Neither is documented as a REST reference on Learn, and neither was probed live. Check them on
the live tenant with the management-app registration: expect 200 and the shapes in the collector docs. If either answers
403 or 404 the collector skips with a reason. If DLP needs another route, the alternative is the Power Platform API.

## Decision needed: Power BI workbook identity (#159)

The scanner documents a workbook as a name and data source usages, with no ID. X-Ray derives a stable ID from the
workspace and name. If a live scan returns an ID, it is used as is. Confirm on a tenant that has workbooks.
