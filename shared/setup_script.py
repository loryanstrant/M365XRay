"""The Microsoft Graph PowerShell script that creates the app registration.

Built from :mod:`shared.permissions` and served by ``GET /admin/setup-script``,
so the wizard, the Setup guide and the catalogue can't drift apart: there is
exactly one place the permission list lives.

Microsoft Graph PowerShell only (``Microsoft.Graph`` module). The ``AzureAD``
module is deprecated and ``MSOnline`` was retired on 30 May 2025.

The script is meant to be pasted into a console, so it has no ``param()`` block:
the two values an admin might change sit in variables at the top. It is safe to
re-run: an app registration with the same display name is reused, permissions
and consent are added only where missing, and a new secret is created each time.
"""
from __future__ import annotations

from shared.permissions import GRAPH_APP_ID, MAX_PHASE, collector, required_up_to

APP_DISPLAY_NAME = "M365 X-Ray"


def _ps_single_quoted(value: str) -> str:
    """A PowerShell single-quoted literal (no variable expansion)."""
    return "'" + value.replace("'", "''") + "'"


def build_setup_script(phase: int = 1, redirect_uri: str | None = None) -> str:
    """The setup script granting every Graph permission up to ``phase``."""
    if not 0 <= phase <= MAX_PHASE:
        raise ValueError(f"phase must be between 0 and {MAX_PHASE}")
    perms = required_up_to(phase, resource="graph")
    width = max((len(p.name) for p in perms), default=0) + 2

    def users(p) -> list[str]:
        # Only the collectors this phase can run, so the comment isn't a roadmap.
        return [c for c in p.collectors if (col := collector(c)) and col.phase <= phase]

    needed = "\n".join(
        f"  {_ps_single_quoted(p.name).ljust(width + 2)}# {', '.join(users(p)[:3])}"
        + (", ..." if len(users(p)) > 3 else "")
        for p in perms
    )
    phase_label = "phase 0" if phase == 0 else f"phases 0-{phase}"
    redirect = _ps_single_quoted((redirect_uri or "").strip())

    return f"""# M365 X-Ray: create the app registration ({phase_label} permissions).
# Prerequisites: PowerShell 7 and the Microsoft Graph PowerShell SDK. Sign in as a
# Global Administrator, or a Privileged Role Administrator, so admin consent can be granted.
Install-Module Microsoft.Graph -Scope CurrentUser -Force  # first time only
Connect-MgGraph -Scopes "Application.ReadWrite.All","AppRoleAssignment.ReadWrite.All"

$DisplayName = {_ps_single_quoted(APP_DISPLAY_NAME)}
# Optional: the Entra sign-in redirect URI from Settings, so colleagues can sign in
# with their work account. Leave empty to skip.
$RedirectUri = {redirect}
$GraphAppId  = '{GRAPH_APP_ID}'

# Microsoft Graph application permissions (least privilege) and what uses them.
$Needed = @(
{needed}
)

$ErrorActionPreference = 'Stop'
$graphSp = Get-MgServicePrincipal -Filter "appId eq '$GraphAppId'"
$roles = foreach ($name in $Needed) {{
  $role = $graphSp.AppRoles | Where-Object {{ $_.Value -eq $name -and $_.AllowedMemberTypes -contains 'Application' }}
  if (-not $role) {{ throw "Microsoft Graph has no application permission called $name." }}
  $role
}}

# Reuse an app registration with the same name, so the script is safe to re-run.
$app = Get-MgApplication -Filter "displayName eq '$DisplayName'" -All | Select-Object -First 1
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

$secret = Add-MgApplicationPassword -ApplicationId $app.Id `
  -PasswordCredential @{{ DisplayName = "M365 X-Ray $(Get-Date -Format 'yyyy-MM-dd')"; EndDateTime = (Get-Date).AddMonths(12) }}

Write-Host ""
Write-Host "Paste these into M365 X-Ray (Settings > Microsoft 365 connection). The secret is shown only once and expires $($secret.EndDateTime.ToString('d MMM yyyy'))."
Write-Host "Tenant ID:     $((Get-MgContext).TenantId)"
Write-Host "Client ID:     $($app.AppId)"
Write-Host "Client secret: $($secret.SecretText)"
"""
