/** Shared first-run setup content — imported by both SetupWizard (Settings) and
 *  SetupGuidePage (/help) so the two can never drift apart. */

export const APP_DISPLAY_NAME = "M365 X-Ray";

/** Microsoft Graph application permissions this solution needs.
 *
 *  TODO(issue #3): write the phase 0–1 permission list here, each confirmed
 *  against current Microsoft Learn docs. Until then the app registration is
 *  created without Graph permissions, which is enough to acquire a token. */
export const REQUIRED_PERMISSIONS: { value: string; why: string }[] = [];

const NEEDED = REQUIRED_PERMISSIONS.map((p) => `"${p.value}"`).join(",");

/** A ready-to-run script that creates the app registration, adds the application
 *  permissions, grants admin consent, and prints the values to paste into the
 *  wizard. Permission GUIDs are resolved by name at runtime so nothing is
 *  hard-coded or can drift. */
export const SETUP_SCRIPT = `# Run in PowerShell 7 with the Microsoft Graph SDK.
# Requires a Global Administrator (or Privileged Role + Application admin).
Install-Module Microsoft.Graph -Scope CurrentUser -Force  # first time only
Connect-MgGraph -Scopes "Application.ReadWrite.All","AppRoleAssignment.ReadWrite.All"

$graphSp = Get-MgServicePrincipal -Filter "appId eq '00000003-0000-0000-c000-000000000000'"
$needed  = @(${NEEDED})
$roles   = @($graphSp.AppRoles | Where-Object { $needed -contains $_.Value })

$app = New-MgApplication -DisplayName "${APP_DISPLAY_NAME}" -RequiredResourceAccess @{
  ResourceAppId  = "00000003-0000-0000-c000-000000000000"
  ResourceAccess = @($roles | ForEach-Object { @{ Id = $_.Id; Type = "Role" } })
}
$sp = New-MgServicePrincipal -AppId $app.AppId

# Grant admin consent for the application permissions
foreach ($r in $roles) {
  New-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $sp.Id \`
    -PrincipalId $sp.Id -ResourceId $graphSp.Id -AppRoleId $r.Id | Out-Null
}

$secret = Add-MgApplicationPassword -ApplicationId $app.Id \`
  -PasswordCredential @{ DisplayName = "m365-xray"; EndDateTime = (Get-Date).AddYears(1) }

Write-Host "Tenant ID:     $((Get-MgContext).TenantId)"
Write-Host "Client ID:     $($app.AppId)"
Write-Host "Client secret: $($secret.SecretText)"`;
