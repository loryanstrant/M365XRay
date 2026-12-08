#Requires -Version 7
<#
.SYNOPSIS
  Builds the release package: one zip with the source, the container images,
  the installers and security evidence.

.DESCRIPTION
  Run from a clean checkout of the commit to release (normally a tag):

    pwsh release/build-package.ps1

  Produces dist/M365XRay-<version>/ and M365XRay-<version>.zip in -OutputDir
  (dist/ by default). Needs Docker (to build, save and scan the images) and
  internet access (base images, crane, the vulnerability database).

  Package layout:
    M365XRay.cmd              Windows setup menu (Docker or Azure, connect Microsoft 365)
    install.sh                Linux installer (Docker)
    README-FIRST.txt          Where to start
    release.json              Version, commit and image references
    SHA256SUMS.txt            Checksum of every file in the package
    install/                  Installer scripts, Docker bundle, Azure template, crane
    images/                   The four container images (docker save)
    security/                 SBOMs (CycloneDX) and vulnerability reports
    source/                   The complete source code of this release
#>
param(
    [string]$OutputDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'dist'),
    [switch]$AllowDirty,
    [switch]$SkipScan
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$version = [regex]::Match((Get-Content shared/version.py -Raw), 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
$name = "M365XRay-$version"
$stage = Join-Path $repo "dist/$name"
$craneVersion = 'v0.22.1'
# Upstream images, pinned by digest: the build pulls exactly these and tags them
# with the friendly names the installers use (a digest reference doesn't survive
# docker save/load). Refresh deliberately; see the developer guide.
$postgresImage = 'postgres:16-alpine'
$postgresDigest = 'sha256:0cefaabd882e42bcb2a2f3dc56d3ce4770560ba62fd7f197f1a2e008fd5731ab'
$caddyImage = 'caddy:2-alpine'
$caddyDigest = 'sha256:e70b164da81ef698b3ad19af799ea6086ce6d9e48ed4079eb9fe26f6fbf14ee5'

function Step([string]$t) { Write-Host "`n== $t" -ForegroundColor Cyan }

if (-not $AllowDirty -and (git status --porcelain)) { throw 'The working tree has uncommitted changes. Commit them (or pass -AllowDirty for a test build).' }
$commit = (git rev-parse HEAD).Trim()

Step "Staging $name from $($commit.Substring(0, 8))"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force "$stage/source", "$stage/install/azure", "$stage/install/docker", "$stage/install/tools", "$stage/images", "$stage/security" | Out-Null

# Source exactly as committed (git applies the line-ending rules), and the
# installers copied from it so the package matches the reviewed source.
$tar = Join-Path $env:TEMP "$name-source.tar"
if ($AllowDirty) {
    # Test build: the working tree as it is (tracked and new files, nothing ignored).
    foreach ($rel in (git ls-files -co --exclude-standard)) {
        if (-not (Test-Path $rel -PathType Leaf)) { continue }
        $dest = Join-Path "$stage/source" $rel
        New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
        Copy-Item $rel $dest
    }
} else {
    git archive --format=tar -o $tar HEAD
    tar -xf $tar -C "$stage/source"
    Remove-Item $tar
}
$src = "$stage/source"
Copy-Item "$src/install/M365XRay.cmd" "$stage/M365XRay.cmd"
Copy-Item "$src/install/M365XRay.settings.example.json" "$stage/M365XRay.settings.example.json"
Copy-Item "$src/install/install.sh" "$stage/install.sh"
Copy-Item "$src/install/M365XRay.ps1" "$stage/install/M365XRay.ps1"
Copy-Item "$src/install/docker/*" "$stage/install/docker/"
Copy-Item "$src/infra/azuredeploy.json" "$stage/install/azure/azuredeploy.json"
Copy-Item "$src/CHANGELOG.md" "$stage/RELEASE-NOTES.md"
# LF endings for the Linux installer whatever the checkout settings were.
foreach ($f in "$stage/install.sh") { [IO.File]::WriteAllText($f, [IO.File]::ReadAllText($f).Replace("`r`n", "`n")) }

Step "Fetching crane $craneVersion (pushes images to Azure Container Registry without Docker)"
$craneTgz = Join-Path $env:TEMP "crane-$craneVersion.tar.gz"
Invoke-WebRequest "https://github.com/google/go-containerregistry/releases/download/$craneVersion/go-containerregistry_Windows_x86_64.tar.gz" -OutFile $craneTgz
$sums = (Invoke-WebRequest "https://github.com/google/go-containerregistry/releases/download/$craneVersion/checksums.txt").Content
if ($sums -is [byte[]]) { $sums = [Text.Encoding]::UTF8.GetString($sums) }
$expected = (($sums -split "`n" | Where-Object { $_ -match '\s+go-containerregistry_Windows_x86_64\.tar\.gz\s*$' }) -replace '\s.*$', '') | Select-Object -First 1
if ((Get-FileHash $craneTgz -Algorithm SHA256).Hash.ToLower() -ne "$expected".Trim()) { throw 'crane download does not match its published checksum.' }
tar -xzf $craneTgz -C "$stage/install/tools" crane.exe LICENSE
Rename-Item "$stage/install/tools/LICENSE" 'crane-LICENSE.txt'
Remove-Item $craneTgz

Step 'Building and saving the container images'
$buildDate = Get-Date -Format 'yyyy-MM-dd'
$buildTime = Get-Date -Format 'HH:mm'
foreach ($target in 'api', 'worker') {
    docker build --target $target -t "m365-xray-${target}:$version" --build-arg "BUILD_DATE=$buildDate" --build-arg "BUILD_TIME=$buildTime" $src
}
foreach ($pin in @(@($postgresImage, $postgresDigest), @($caddyImage, $caddyDigest))) {
    $byDigest = ($pin[0] -replace ':[^:/]+$', '') + '@' + $pin[1]
    docker pull $byDigest
    docker tag $byDigest $pin[0]
}
$images = [ordered]@{
    api = @{ ref = "m365-xray-api:$version"; file = 'images/api.tar' }
    worker = @{ ref = "m365-xray-worker:$version"; file = 'images/worker.tar' }
    postgres = @{ ref = $postgresImage; file = 'images/postgres.tar' }
    caddy = @{ ref = $caddyImage; file = 'images/caddy.tar' }
}
foreach ($k in $images.Keys) {
    $img = $images[$k]
    docker save -o "$stage/$($img.file)" $img.ref
    $img['id'] = (docker image inspect $img.ref --format '{{.Id}}').Trim()
    $digests = (docker image inspect $img.ref --format '{{join .RepoDigests ","}}').Trim()
    if ($digests) { $img['digest'] = $digests }
    Write-Host "   saved $($img.ref)"
}

if (-not $SkipScan) {
    Step 'Software bill of materials and vulnerability scan (Trivy)'
    $trivy = @('run', '--rm', '-v', '/var/run/docker.sock:/var/run/docker.sock', '-v', 'm365xray-trivy-cache:/root/.cache', '-v', "${stage}/security:/out", 'aquasec/trivy:latest')
    foreach ($k in $images.Keys) {
        $ref = $images[$k].ref
        docker @trivy image --quiet --format cyclonedx --output "/out/sbom-$k.cdx.json" $ref
        docker @trivy image --quiet --scanners vuln --severity CRITICAL,HIGH,MEDIUM --format table --output "/out/vulnerabilities-$k.txt" $ref
    }
    @(
        'Security evidence for M365 X-Ray ' + $version,
        '',
        'sbom-<image>.cdx.json       Software bill of materials (CycloneDX) of each container image.',
        'vulnerabilities-<image>.txt Known vulnerabilities (critical, high and medium) found by Trivy',
        '                            on ' + (Get-Date -Format 'd MMMM yyyy') + '. New ones are published every day:',
        '                            scan the images again before go-live and on each update.',
        '',
        'The M365 X-Ray images are built with every Debian security update available at build',
        'time, without curl or pip. Findings left in their reports are ones the maintainers have not',
        'published a fix for yet (Status "affected" or "fix_deferred"); the next release picks fixes up.',
        'postgres and caddy are the official upstream images, unmodified.',
        '',
        'The source code of this release is in ../source (commit ' + $commit + ').'
    ) | Set-Content "$stage/security/README.txt"
}

Step 'Writing the manifest, read-me and checksums'
[ordered]@{ product = 'M365 X-Ray'; version = $version; commit = $commit; built = (Get-Date -Format 's'); images = $images } |
    ConvertTo-Json -Depth 5 | Set-Content "$stage/release.json"
@"
M365 X-Ray $version
==========$('=' * $version.Length)

Start with source\README.md.

  Windows (Docker or Azure):  double-click M365XRay.cmd
  Linux server (Docker):      sudo ./install.sh

The source code of this release is in the source folder; security evidence is in security.
"@ | Set-Content "$stage/README-FIRST.txt"
$lines = Get-ChildItem $stage -Recurse -File | Where-Object { $_.Name -ne 'SHA256SUMS.txt' } | Sort-Object FullName | ForEach-Object {
    $rel = $_.FullName.Substring($stage.Length + 1).Replace('\', '/')
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $rel"
}
[IO.File]::WriteAllText("$stage/SHA256SUMS.txt", ($lines -join "`n") + "`n")

Step "Zipping to $OutputDir"
New-Item -ItemType Directory -Force $OutputDir | Out-Null
$zip = Join-Path $OutputDir "$name.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
$size = [math]::Round((Get-Item $zip).Length / 1MB)
Write-Host "`nPackage: $zip ($size MB)" -ForegroundColor Green
Write-Host "SHA-256: $((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower())"
