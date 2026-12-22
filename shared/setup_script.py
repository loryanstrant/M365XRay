"""The Microsoft Graph PowerShell script that creates the app registration.

Built from :mod:`shared.permissions` and served by ``GET /admin/setup-script``,
so the wizard, the Setup guide and the catalogue can't drift apart: there is
exactly one place the permission list lives.

Microsoft Graph PowerShell only (``Microsoft.Graph`` module). The ``AzureAD``
module is deprecated and ``MSOnline`` was retired on 30 May 2025.

The script is meant to be pasted into a console, so it has no ``param()`` block:
the values an admin might change sit in variables at the top. It is safe to
re-run: an app registration with the same display name is reused, permissions
and consent are added only where missing, and a client secret is created only
when the app was created in this run, has no unexpired X-Ray secret, or the
admin sets ``$RotateSecret`` (#222). A rotation deletes nothing: it prints the
command to remove each older X-Ray secret, because the new one isn't in
M365 X-Ray yet.
"""
from __future__ import annotations

from shared.permissions import GRAPH_APP_ID, required

APP_DISPLAY_NAME = "M365 X-Ray"


def _ps_single_quoted(value: str) -> str:
    """A PowerShell single-quoted literal (no variable expansion)."""
    return "'" + value.replace("'", "''") + "'"


#: Power Platform access (issues #49, #50), emitted only when asked for. Both calls were
#: verified live; see DECISIONS.md ("Power Platform access"). A plain string, not an f-string.
POWER_PLATFORM_SECTION = r"""
# --- Power Platform ------------------------------------------------------------------------
# Two calls, once. Sign in below as a Power Platform administrator or a Global Administrator.
# They register the app as a Power Platform management app (tenant-wide, so new environments
# are covered) and give its service principal the Power Platform Reader role at tenant scope.
# No application permission is added. Without them the Power Platform collectors are skipped.
Install-Module Az.Accounts -Scope CurrentUser -Force  # first time only
$tenantId = (Get-MgContext).TenantId
Connect-AzAccount -Tenant $tenantId -UseDeviceAuthentication | Out-Null

function Invoke-PowerPlatformCall([string]$Method, [string]$Uri, [string]$ResourceUrl, $Body) {
  $token = (Get-AzAccessToken -ResourceUrl $ResourceUrl -TenantId $tenantId).Token
  if ($token -is [System.Security.SecureString]) { $token = [System.Net.NetworkCredential]::new('', $token).Password }
  $request = @{ Method = $Method; Uri = $Uri; Headers = @{ Authorization = "Bearer $token" };
             SkipHttpErrorCheck = $true; StatusCodeVariable = 'status' }
  if ($Body) { $request.Body = ($Body | ConvertTo-Json); $request.ContentType = 'application/json' }
  $null = Invoke-RestMethod @request
  return $status
}

# 1. Management-app registration (empty body).
$status = Invoke-PowerPlatformCall 'PUT' "https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/adminApplications/$($app.AppId)?api-version=2020-10-01" 'https://service.powerapps.com/' $null
if ($status -lt 200 -or $status -ge 300) { Write-Warning "Power Platform management-app registration returned HTTP $status." }

# 2. Power Platform RBAC Reader at tenant scope. 409 means it is already assigned.
$status = Invoke-PowerPlatformCall 'POST' 'https://api.powerplatform.com/authorization/roleAssignments?api-version=2024-10-01' 'https://api.powerplatform.com' @{
  roleDefinitionId  = 'c886ad2e-27f7-4874-8381-5849b8d8a090'
  principalObjectId = $sp.Id
  principalType     = 'ApplicationUser'
  scope             = "/tenants/$tenantId"
}
if (($status -lt 200 -or $status -ge 300) -and $status -ne 409) { Write-Warning "Power Platform Reader role assignment returned HTTP $status." }
"""


def build_setup_script(redirect_uri: str | None = None, *, power_platform: bool = False) -> str:
    """The setup script granting every catalogued Graph permission, A-Z.

    ``power_platform`` adds the Power Platform section. It needs a second sign-in
    with the Az module, so it is added only when the admin asks for it.
    """
    perms = required(resource="graph")
    width = max((len(p.name) for p in perms), default=0) + 2

    def users(p) -> list[str]:
        return sorted(p.collectors)

    needed = "\n".join(
        f"  {_ps_single_quoted(p.name).ljust(width + 2)}# {', '.join(users(p)[:3])}"
        + (", ..." if len(users(p)) > 3 else "")
        for p in perms
    )
    redirect = _ps_single_quoted((redirect_uri or "").strip())
    power_platform_section = POWER_PLATFORM_SECTION if power_platform else ""

    return f"""# M365 X-Ray: create the app registration.
# Prerequisites: PowerShell 7 and the Microsoft Graph PowerShell SDK. Sign in as a
# Global Administrator, or a Privileged Role Administrator, so admin consent can be granted.
Install-Module Microsoft.Graph -Scope CurrentUser -Force  # first time only
Connect-MgGraph -Scopes "Application.ReadWrite.All","AppRoleAssignment.ReadWrite.All"

$DisplayName = {_ps_single_quoted(APP_DISPLAY_NAME)}
# Optional: the Entra sign-in redirect URI from Settings, so colleagues can sign in
# with their work account. Leave empty to skip.
$RedirectUri = {redirect}
# Set to $true to create a new client secret even though the app has a current one
# (for example if it was lost). Older secrets are listed for you to remove, not removed.
$RotateSecret = $false
$GraphAppId  = '{GRAPH_APP_ID}'

# Microsoft Graph application permissions (least privilege, read only) and what uses them.
$Needed = @(
{needed}
)

$ErrorActionPreference = 'Stop'
$graphSp = Get-MgServicePrincipal -Filter "appId eq '$GraphAppId'"
# A name Microsoft Graph doesn't offer as an application permission is reported and
# skipped, so one bad entry can't stop the rest being granted.
$roles = foreach ($name in $Needed) {{
  $role = $graphSp.AppRoles | Where-Object {{ $_.Value -eq $name -and $_.AllowedMemberTypes -contains 'Application' }}
  if ($role) {{ $role }} else {{ Write-Warning "Skipped $($name): Microsoft Graph has no application permission by that name." }}
}}

# Reuse an app registration with the same name, so the script is safe to re-run.
$app = Get-MgApplication -Filter "displayName eq '$DisplayName'" -All | Select-Object -First 1
$created = -not $app
if ($app) {{
  Write-Host "Updating the existing app registration $($app.AppId)."
  $others  = @($app.RequiredResourceAccess | Where-Object {{ $_.ResourceAppId -ne $GraphAppId }})
  $current = @($app.RequiredResourceAccess | Where-Object {{ $_.ResourceAppId -eq $GraphAppId }} | ForEach-Object {{ $_.ResourceAccess }})
  $access  = @($current | ForEach-Object {{ @{{ Id = $_.Id; Type = $_.Type }} }})
  foreach ($r in $roles) {{
    if (-not ($current | Where-Object {{ $_.Id -eq $r.Id }})) {{ $access += @{{ Id = $r.Id; Type = 'Role' }} }}
  }}
  Update-MgApplication -ApplicationId $app.Id -RequiredResourceAccess (@($others) + @(@{{ ResourceAppId = $GraphAppId; ResourceAccess = $access }}))
}} else {{
  $app = New-MgApplication -DisplayName $DisplayName -SignInAudience 'AzureADMyOrg' -RequiredResourceAccess @(@{{
    ResourceAppId  = $GraphAppId
    ResourceAccess = @($roles | ForEach-Object {{ @{{ Id = $_.Id; Type = 'Role' }} }})
  }})
}}

if ($RedirectUri) {{
  $uris = @(@($app.Web.RedirectUris) + $RedirectUri | Where-Object {{ $_ }} | Select-Object -Unique)
  Update-MgApplication -ApplicationId $app.Id -Web @{{ RedirectUris = $uris }}
}}

$sp = Get-MgServicePrincipal -Filter "appId eq '$($app.AppId)'"
if (-not $sp) {{ $sp = New-MgServicePrincipal -AppId $app.AppId }}

# Grant admin consent for each application permission not already granted.
$granted = @(Get-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $sp.Id -All |
  Where-Object {{ $_.ResourceId -eq $graphSp.Id }} | ForEach-Object {{ $_.AppRoleId }})
foreach ($r in $roles) {{
  if ($granted -notcontains $r.Id) {{
    New-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $sp.Id `
      -PrincipalId $sp.Id -ResourceId $graphSp.Id -AppRoleId $r.Id | Out-Null
  }}
}}

{power_platform_section}
# A client secret only when there is no current one, so re-running the script doesn't
# leave another valid 12-month secret on the app each time.
$oldSecrets = @($app.PasswordCredentials | Where-Object {{ $_.DisplayName -like 'M365 X-Ray *' -or $_.DisplayName -like 'm365-xray *' }})
$liveSecrets = @($oldSecrets | Where-Object {{ $_.EndDateTime -gt [DateTime]::UtcNow }} | Sort-Object EndDateTime -Descending)

Write-Host ""
if ($created -or $RotateSecret -or $liveSecrets.Count -eq 0) {{
  $secret = Add-MgApplicationPassword -ApplicationId $app.Id `
    -PasswordCredential @{{ DisplayName = "M365 X-Ray $(Get-Date -Format 'yyyy-MM-dd')"; EndDateTime = (Get-Date).AddMonths(12) }}
  Write-Host "Paste these into M365 X-Ray (Settings > Microsoft 365 connection). The secret is shown only once and expires $($secret.EndDateTime.ToString('d MMM yyyy'))."
  Write-Host "Tenant ID:     $((Get-MgContext).TenantId)"
  Write-Host "Client ID:     $($app.AppId)"
  Write-Host "Client secret: $($secret.SecretText)"
  if ($oldSecrets.Count -gt 0) {{
    Write-Host ""
    Write-Host "Once M365 X-Ray works with the new secret, remove the older ones (nothing was removed):"
    foreach ($old in $oldSecrets) {{
      Write-Host "  Remove-MgApplicationPassword -ApplicationId '$($app.Id)' -KeyId '$($old.KeyId)'  # $($old.DisplayName)"
    }}
  }}
}} else {{
  Write-Host "No new client secret was created: the existing one ($($liveSecrets[0].DisplayName)) expires $($liveSecrets[0].EndDateTime.ToString('d MMM yyyy'))."
  Write-Host "To replace it, including if it was lost, set `$RotateSecret = `$true at the top and run the script again."
  Write-Host "Tenant ID:     $((Get-MgContext).TenantId)"
  Write-Host "Client ID:     $($app.AppId)"
}}
"""
