param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Compiler,
    [Parameter(Mandatory=$true)][string]$Node,
    [Parameter(Mandatory=$true)][string]$Assets,
    [Parameter(Mandatory=$true)][string]$LicensePublicKey,
    [Parameter(Mandatory=$true)][string]$UpdatePublicKey,
    [string]$Channel = '',
    [string]$Activation = '',
    [switch]$WithoutActivation,
    [switch]$SetupArchX64,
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
$Assets = (Resolve-Path $Assets).Path
$work = Join-Path $root 'build\windows-installer'
$dist = Join-Path $work 'dist'
$spec = Join-Path $work 'spec'
$build = Join-Path $work 'cache'
$release = Join-Path $work 'release-config.json'
$embedded = Join-Path $root 'observer_assist\_release_keys.py'
$standaloneName = 'HUD-Player-Positions-and-Stats-r15.vpk'
$standalone = Join-Path $work $standaloneName
$sourceTv = Join-Path $root 'observer_assist\source_tv'
$parser = Join-Path $sourceTv 'node_modules\@deademx\deadlock'
$nodeLicense = Join-Path (Split-Path -Parent $Node) 'LICENSE'
$icon = Join-Path $root 'observer_assist\assets\dhm.ico'
$presets = @('amber-sapphire.zip', 'contour-esports.zip', 'deadlock-sideline.zip', 'battle-report.zip', 'battle-report-emd.zip')
$required = @(
  (Join-Path $parser 'package.json'),
  (Join-Path $Assets 'Panorama\normal.vpk'),
  (Join-Path $Assets 'Panorama\normal-fast-rift.vpk'),
  (Join-Path $Assets 'Panorama\minimap-logo-fast-pause-rift.vpk'),
  (Join-Path $Assets 'Panorama\normal-fast-rift-midboss.vpk'),
  (Join-Path $Assets 'Panorama\minimap-logo-fast-pause-rift-midboss.vpk'),
  (Join-Path $Assets 'GameIcons\catalog.json'),
  $nodeLicense,
  $icon
)
foreach ($profile in @('normal-fast-rift','minimap-logo-fast-pause-rift','normal-fast-rift-midboss','minimap-logo-fast-pause-rift-midboss')) {
    foreach ($mode in @('overlay','replace','local')) {
        $required += Join-Path $Assets ("Panorama\$profile-$mode.vpk")
    }
}
foreach ($preset in $presets) { $required += Join-Path $Assets ("HUDs\"+$preset) }
foreach ($item in $required) {
    if (!(Test-Path -LiteralPath $item -PathType Leaf)) { throw "Missing release asset: $item" }
}
New-Item -ItemType Directory -Force -Path $work,$OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
Push-Location $root
try {
    & $Python -m tools.build_standalone_stats_mod $standalone
    if ($LASTEXITCODE -ne 0) { throw 'Standalone Mod Manager VPK build failed' }
    $version = & $Python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
    if ($LASTEXITCODE -ne 0) { throw 'Could not read application version' }
    $config = @{version=$version;licenseKey=$LicensePublicKey;updateKey=$UpdatePublicKey;channel=$Channel;activation=$Activation}
    if ($WithoutActivation) { $config.activationRequired = $false }
    [IO.File]::WriteAllText($release, ($config | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
    & $Python -c "from observer_assist.release_ui import release_config; from pathlib import Path; import sys; release_config(Path(sys.argv[1]))" $release
    if ($LASTEXITCODE -ne 0) { throw 'Release configuration is invalid' }
    if (Test-Path -LiteralPath $embedded) { throw 'Use a clean build snapshot for embedded release keys' }
    $createdEmbedded = $true
    & $Python -c "from pathlib import Path; from sys import argv; from observer_assist.release_ui import release_config; Path(argv[2]).write_text('RELEASE = ' + repr(release_config(Path(argv[1]))) + chr(10), encoding='utf-8')" $release $embedded
    if ($LASTEXITCODE -ne 0) { throw 'Could not embed release trust configuration' }
    & $Python -m PyInstaller --clean --noconfirm --onedir --windowed --noupx --name DeadlockHUDManager `
        --icon $icon `
        --collect-data observer_assist `
        --distpath $dist --workpath $build --specpath $spec launcher.py
    if ($LASTEXITCODE -ne 0) { throw 'Windows application build failed' }
    $app = Join-Path $dist 'DeadlockHUDManager'
    $probe = Start-Process -FilePath (Join-Path $app 'DeadlockHUDManager.exe') -ArgumentList '--check-release-config' -Wait -PassThru
    if ($probe.ExitCode -ne 0) { throw 'The built application cannot load its release configuration' }
    $runtime = Join-Path $app '_internal\observer_assist\source_tv'
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    Copy-Item -LiteralPath $Node -Destination (Join-Path $runtime 'node.exe') -Force
    Copy-Item -LiteralPath $nodeLicense -Destination (Join-Path $runtime 'NODE-LICENSE.txt') -Force
    $modules = Join-Path $runtime 'node_modules'
    New-Item -ItemType Directory -Force -Path $modules | Out-Null
    Get-ChildItem (Join-Path $sourceTv 'node_modules') | Where-Object {$_.Name -ne '.bin'} |
        Copy-Item -Destination $modules -Recurse -Force
    $bundledNode = Join-Path $runtime 'node.exe'
    & $bundledNode (Join-Path $runtime 'reader.mjs') --check-runtime
    if ($LASTEXITCODE -ne 0) { throw 'Bundled SourceTV reader check failed' }
    Push-Location $runtime
    try {
        & $bundledNode --input-type=module -e "await import('@deademx/deadlock'); await import('./objectives.mjs')"
        if ($LASTEXITCODE -ne 0) { throw 'Bundled SourceTV parser check failed' }
    } finally { Pop-Location }
    $setupArchitecture = @()
    if ($SetupArchX64) { $setupArchitecture += "/DSetupArchX64=1" }
    & $Compiler @setupArchitecture "/DVersion=$version" "/DAppDir=$app" "/DAssetDir=$Assets" "/DStandaloneStatsMod=$standalone" "/DOutDir=$OutDir" "/DIconFile=$icon" (Join-Path $PSScriptRoot 'manager.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Windows installer compilation failed' }
    Copy-Item -LiteralPath $standalone -Destination (Join-Path $OutDir $standaloneName) -Force
    Get-Item -LiteralPath (Join-Path $OutDir "Deadlock-HUD-Manager-Setup-$version.exe")
} finally {
    if ($createdEmbedded -and (Test-Path -LiteralPath $embedded)) { Remove-Item -LiteralPath $embedded }
    Pop-Location
}
