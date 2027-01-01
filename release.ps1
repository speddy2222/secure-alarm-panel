param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,

    [string]$Message = "Release",
    [switch]$SkipVmSync,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = "C:\EntwicklungGithub\secure-alarm-panel"
Set-Location $RepoRoot

$ComponentDir = Join-Path $RepoRoot "custom_components\secure_alarm_panel"
$JsPath       = Join-Path $ComponentDir "www\secure-alarm-panel.js"
$ConstPath    = Join-Path $ComponentDir "const.py"
$ManifestPath = Join-Path $ComponentDir "manifest.json"
$ReadmePath   = Join-Path $RepoRoot "README.md"

function Update-TopActionButtonsDarkTheme {
    param(
        [string]$Path,
        [switch]$IsDryRun
    )

    if (-not (Test-Path $Path)) {
        Write-Warning "JS-Datei nicht gefunden: $Path"
        return
    }

    $raw = Get-Content -Path $Path -Raw -Encoding UTF8
    $updated = $raw

    $replacements = @(
        @{
            Pattern = '(button\.hdr-tile\s*\{[^}]*?)background\s*:\s*#f8fafc\s*;'
            Value   = '$1background:#2c2c2c; color:#f1f1f1;'
        },
        @{
            Pattern = '(button\.hdr-tile:hover:not\(:disabled\)\s*\{[^}]*?)background\s*:\s*#f0fdf4\s*;'
            Value   = '$1background:#343a35;'
        },
        @{
            Pattern = '(button\.hdr-tile-loading\s*\{[^}]*?)background\s*:\s*#e5e7eb\s*;'
            Value   = '$1background:#242629;'
        },
        @{
            Pattern = '(button\.hdr-tile-done\s*\{[^}]*?)background\s*:\s*#f0fdf4\s*;'
            Value   = '$1background:#1f3324;'
        },
        @{
            Pattern = '(button\.hdr-tile-alarm\s*\{[^}]*?)background\s*:\s*#fff\s*;'
            Value   = '$1background:#3a1d20;'
        }
    )

    foreach ($r in $replacements) {
        $updated = [regex]::Replace($updated, $r.Pattern, $r.Value)
    }

    if ($raw -eq $updated) {
        Write-Warning "Keine hdr-tile-Hintergruende zum Patchen gefunden (evtl. bereits umgestellt)."
        return
    }

    if ($IsDryRun) {
        Write-Host "[DryRun] Wuerde button.hdr-tile-Styling in $Path auf Dunkelgrau umstellen."
        return
    }

    [System.IO.File]::WriteAllText($Path, $updated, [System.Text.UTF8Encoding]::new($false))
    Write-Host "button.hdr-tile-Styling aktualisiert: $Path"
}

function Update-ExclusionLabels {
    param(
        [string]$RootDir,
        [switch]$IsDryRun
    )

    $files = Get-ChildItem -Path $RootDir -Recurse -File |
        Where-Object { $_.Extension -in ".js", ".py", ".json" }

    $count = 0
    foreach ($file in $files) {
        $raw = [System.IO.File]::ReadAllText($file.FullName, [System.Text.UTF8Encoding]::new($false))
        $updated = $raw `
            -replace 'Ausschlussliste:(?!\s*Schalter:)\s*Nie abschalten', 'Ausschlussliste Schalter: Nie abschalten' `
            -replace 'Ausschlussliste:(?!\s*Leuchten:)\s*Nie einschalten', 'Ausschlussliste Leuchten: Nie einschalten'

        if ($raw -ne $updated) {
            $count++
            if ($IsDryRun) {
                Write-Host "[DryRun] Wuerde Ausschlusslisten-Labels aktualisieren: $($file.FullName)"
            } else {
                [System.IO.File]::WriteAllText($file.FullName, $updated, [System.Text.UTF8Encoding]::new($false))
                Write-Host "Ausschlusslisten-Labels aktualisiert: $($file.FullName)"
            }
        }
    }

    if ($count -eq 0) {
        Write-Host "Ausschlusslisten-Labels bereits aktuell (keine Aenderungen noetig)."
    }
}

git pull --rebase origin main

if (-not (Test-Path $ManifestPath)) {
    throw "manifest.json nicht gefunden: $ManifestPath"
}
$manifest = [System.IO.File]::ReadAllText($ManifestPath, [System.Text.UTF8Encoding]::new($false))
$oldVersion = [regex]::Match($manifest, '"version"\s*:\s*"([^"]+)"').Groups[1].Value
if ([string]::IsNullOrWhiteSpace($oldVersion)) {
    throw "Konnte aktuelle Version in manifest.json nicht ermitteln."
}
Write-Host "Bump: $oldVersion -> $Version"

$versionFiles = @($ConstPath, $ManifestPath, $JsPath, $ReadmePath)
foreach ($f in $versionFiles) {
    if (Test-Path $f) {
        $content = [System.IO.File]::ReadAllText($f, [System.Text.UTF8Encoding]::new($false))
        $replaced = $content -replace [regex]::Escape($oldVersion), $Version
        if ($content -ne $replaced) {
            if ($DryRun) {
                Write-Host "[DryRun] Wuerde Version in $f auf $Version setzen."
            } else {
                [System.IO.File]::WriteAllText($f, $replaced, [System.Text.UTF8Encoding]::new($false))
                Write-Host "Version aktualisiert: $f"
            }
        }
    }
}

Update-TopActionButtonsDarkTheme -Path $JsPath -IsDryRun:$DryRun
Update-ExclusionLabels -RootDir $ComponentDir -IsDryRun:$DryRun

if ($DryRun) {
    Write-Host "[DryRun] VM-Sync, Commit, Tag und Push uebersprungen."
    exit 0
}

if (-not $SkipVmSync) {
    robocopy $ComponentDir "\\192.168.178.179\config\custom_components\secure_alarm_panel" const.py manifest.json /R:1 /W:1
    robocopy (Join-Path $ComponentDir "www") "\\192.168.178.179\config\custom_components\secure_alarm_panel\www" secure-alarm-panel.js /R:1 /W:1
}

git add -A
git commit -m "Release v${Version}: $Message"
git tag -f "v$Version"
git push origin main
git push origin "v$Version" --force

Write-Host "Fertig: Release v$Version veroeffentlicht."
