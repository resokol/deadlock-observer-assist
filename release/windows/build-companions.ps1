param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Compiler,
    [Parameter(Mandatory=$true)][string]$LicensePublicKey,
    [Parameter(Mandatory=$true)][string]$Activation,
    [switch]$WithoutActivation,
    [ValidateSet('all', 'dpm', 'dsm')][string]$Product = 'all',
    [string]$PovArchive,
    [string]$Node,
    [string]$PovUpdatePublicKey,
    [string]$StatUpdatePublicKey,
    [string]$PovChannel,
    [string]$StatChannel,
    [Parameter(Mandatory=$true)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
# Workstation storage policy: enforce on the configured build PC, not on CI.
if (Test-Path -LiteralPath 'D:\AGENTS.md') {
    $policyText = Get-Content -LiteralPath 'D:\AGENTS.md' -Raw
    if ($policyText -match 'Workstation project storage policy') {
        $projectRoots = @('D:\DeadlockHUD','D:\DeadlockSTAT','D:\DeadlockPOV')
        $projectRoot = $projectRoots | Where-Object { $root.StartsWith($_ + '\Work\', [StringComparison]::OrdinalIgnoreCase) } | Select-Object -First 1
        if (!$projectRoot) { throw 'Build source must be in a canonical Deadlock project Work directory on D:.' }
        $outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
        if (!($projectRoots | Where-Object { $outputPath.StartsWith($_ + '\', [StringComparison]::OrdinalIgnoreCase) -and $outputPath -notmatch '\\(History|build)\\' })) {
            throw 'Build output must be under a canonical Deadlock project root on D:.'
        }
        $projectTemp = Join-Path $projectRoot 'Temp'
        New-Item -ItemType Directory -Path $projectTemp -Force | Out-Null
        $env:TEMP = $projectTemp
        $env:TMP = $projectTemp
    }
}
if ($Product -ne 'dsm') {
    if (!$PovArchive) { throw 'The original POV Manager 2.8.5 archive is required.' }
    $PovArchive = (Resolve-Path $PovArchive).Path
}
if ($Product -ne 'dpm') {
    & $Python -c "from google.auth.transport.requests import AuthorizedSession; from google.oauth2.service_account import Credentials"
    if ($LASTEXITCODE -ne 0) { throw 'Install Google Sheets dependencies before freezing Stat Manager: google-auth[requests].' }
    if (!$Node) { throw 'A Windows Node.js 22+ executable is required for Stat Manager SourceTV.' }
    $Node = (Resolve-Path $Node).Path
    $nodeLicense = Join-Path (Split-Path -Parent $Node) 'LICENSE'
    $sourceTV = Join-Path $root 'observer_assist\source_tv'
    foreach ($path in @($nodeLicense, (Join-Path $sourceTV 'node_modules\@deademx\deadlock\package.json'))) {
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing Stat Manager SourceTV dependency: $path" }
    }
}
$work = Join-Path $root ('build\windows-companions-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $work,$OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
Push-Location $root
try {
    $products = @(
        @{Id='dsm'; Binary='DeadlockStatManager'; File='Deadlock-Stat-Manager'; Channel=$StatChannel; Key=$StatUpdatePublicKey; Icon='stat_manager\dsm.ico'},
        @{Id='dpm'; Binary='DeadlockPOVManager'; File='Deadlock-POV-Manager'; Channel=$PovChannel; Key=$PovUpdatePublicKey; Icon='observer_assist\assets\dpm.ico'}
    )
    foreach ($target in $products) {
        if ($Product -ne 'all' -and $Product -ne $target.Id) { continue }
        if (!$target.Key -or !$target.Channel) { throw "Update key and channel are required for $($target.Binary)." }
        $stage = Join-Path $work $target.Id
        $archiveArgs = @()
        if ($target.Id -eq 'dpm') { $archiveArgs = @('--pov-archive', $PovArchive) }
        if ($WithoutActivation) { $archiveArgs += '--without-activation' }
        & $Python -m release.windows.stage_companion $target.Id $stage --key $target.Key --channel $target.Channel `
            --license-key $LicensePublicKey --activation $Activation @archiveArgs
        if ($LASTEXITCODE -ne 0) { throw "Could not stage $($target.Binary)" }
        $icon = Join-Path $stage $target.Icon
        $dist = Join-Path $work 'dist'
        $app = Join-Path $dist $target.Binary
        $packaged = if ($target.Id -eq 'dpm') { 'observer_assist' } else { 'stat_manager' }
        Push-Location $stage
        try {
            $version = & $Python -c "from observer_assist._companion_release import RELEASE; print(RELEASE['version'])"
            if ($LASTEXITCODE -ne 0) { throw "Could not read $($target.Binary) version" }
            & $Python -m PyInstaller --clean --noconfirm --onedir --windowed --noupx --name $target.Binary `
                --icon $icon --collect-data $packaged --collect-data observer_assist --paths $stage `
                --distpath $dist --workpath (Join-Path $work 'cache') --specpath (Join-Path $work 'spec') launcher.py
            if ($LASTEXITCODE -ne 0) { throw "Windows build failed for $($target.Binary)" }
        } finally { Pop-Location }
        $probe = Start-Process -FilePath (Join-Path $app ($target.Binary + '.exe')) -ArgumentList '--check-release-config' -Wait -PassThru
        if ($probe.ExitCode -ne 0) { throw "Invalid release configuration for $($target.Binary)" }
        $runtime = Join-Path $app '_internal\observer_assist\source_tv'
        New-Item -ItemType Directory -Force -Path $runtime | Out-Null
        if ($target.Id -eq 'dpm') {
            Copy-Item -Path (Join-Path $stage 'observer_assist\source_tv\*') -Destination $runtime -Recurse -Force
        } else {
            Copy-Item -LiteralPath $Node -Destination "$runtime\node.exe"
            Copy-Item -LiteralPath $nodeLicense -Destination "$runtime\NODE-LICENSE.txt"
            Copy-Item -LiteralPath "$sourceTV\reader.mjs", "$sourceTV\match_events.mjs", "$sourceTV\player_upgrades.mjs", "$sourceTV\objectives.mjs", "$sourceTV\control_catalog.mjs", "$sourceTV\relay_retry.mjs" -Destination $runtime
            $modules = Join-Path $runtime 'node_modules'
            New-Item -ItemType Directory -Force -Path $modules | Out-Null
            Get-ChildItem (Join-Path $sourceTV 'node_modules') | Where-Object {$_.Name -ne '.bin'} |
                Copy-Item -Destination $modules -Recurse -Force
            Push-Location $runtime
            try {
                & (Join-Path $runtime 'node.exe') (Join-Path $runtime 'reader.mjs') --check-runtime
                if ($LASTEXITCODE -ne 0) { throw 'Bundled Stat Manager SourceTV parser check failed' }
            } finally { Pop-Location }
        }
        & (Join-Path $runtime 'node.exe') --check (Join-Path $runtime 'reader.mjs')
        if ($LASTEXITCODE -ne 0) { throw "Bundled SourceTV reader check failed for $($target.Binary)" }
        $assets = Join-Path $stage 'Resources'
        & $Compiler "/DProduct=$($target.Id)" "/DVersion=$version" "/DAppDir=$app" "/DAssetDir=$assets" "/DOutDir=$OutDir" "/DIconFile=$icon" (Join-Path $PSScriptRoot 'companion.iss')
        if ($LASTEXITCODE -ne 0) { throw "Installer compilation failed for $($target.Binary)" }
        Get-Item -LiteralPath (Join-Path $OutDir "$($target.File)-Setup-$version.exe")
    }
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
