$ErrorActionPreference = 'Stop'
$root = Get-Location
$previous = Join-Path $env:RUNNER_TEMP 'released-hud.exe'
$url = 'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.87/Deadlock-HUD-Manager-Setup-0.4.87.exe'
Invoke-WebRequest -Uri $url -OutFile $previous
if ((Get-FileHash $previous).Hash -ne '53dcc98491e311a2ae6b4a7031619c7d173a4feeef22426dc2003d1fef8bbe23') { throw 'Previous installer checksum mismatch' }
$installDir = Join-Path $env:RUNNER_TEMP 'released-hud'
$setup = Start-Process -FilePath $previous -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$installDir`"" -Wait -PassThru
if ($setup.ExitCode) { throw "Previous installer exited with $($setup.ExitCode)" }
$assets = Join-Path $env:RUNNER_TEMP 'studio-assets-current'
New-Item $assets -ItemType Directory | Out-Null
Copy-Item "$installDir/Panorama/0.4.87" "$assets/Panorama" -Recurse
Copy-Item "$env:LOCALAPPDATA/DeadlockHUDManager/HUDs" "$assets/HUDs" -Recurse
Copy-Item "$env:LOCALAPPDATA/DeadlockHUDManager/GameIcons" "$assets/GameIcons" -Recurse
# Managed Panorama templates are upgraded when a session is configured.
$python = (Get-Command python).Source
$node = (Get-Command node).Source
$nodeDir = Join-Path $env:RUNNER_TEMP 'studio-node'
New-Item $nodeDir -ItemType Directory | Out-Null
Copy-Item $node "$nodeDir/node.exe"
$nodeLicense = Join-Path (Split-Path $node) 'LICENSE'
if (Test-Path $nodeLicense) {
    Copy-Item $nodeLicense "$nodeDir/LICENSE"
} else {
    $nodeVersion = & $node -p 'process.version'
    Invoke-WebRequest "https://raw.githubusercontent.com/nodejs/node/$nodeVersion/LICENSE" -OutFile "$nodeDir/LICENSE"
}
$compilerRoot = Join-Path $env:RUNNER_TEMP 'inno7'
$compilerSetup = Join-Path $env:RUNNER_TEMP 'innosetup-7.0.2-x64.exe'
Invoke-WebRequest 'https://github.com/jrsoftware/issrc/releases/download/is-7_0_2/innosetup-7.0.2-x64.exe' -OutFile $compilerSetup
if ((Get-FileHash $compilerSetup).Hash -ne '5ad54ca3def786f8f4212552e54cc6d8d61329e2d24a1cfee0571d42c2684ff1') { throw 'Inno Setup checksum mismatch' }
$inno = Start-Process $compilerSetup -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /DIR=`"$compilerRoot`"" -Wait -PassThru
if ($inno.ExitCode) { throw "Inno Setup installer exited with $($inno.ExitCode)" }
$compiler = Join-Path $compilerRoot 'ISCC.exe'
$out = Join-Path $root 'build/studio-packages'
$hud = Get-Content "$PSScriptRoot/dhm-client-config.json" -Raw | ConvertFrom-Json
& ./release/windows/build.ps1 -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -Assets $assets -LicensePublicKey $hud.licenseKey -UpdatePublicKey $hud.updateKey -Channel $hud.channel -Activation $hud.activation -WithoutActivation -SetupArchX64 -OutDir $out
Compress-Archive -LiteralPath "$out/HUD-Player-Positions-and-Stats-r15.vpk" -DestinationPath "$out/HUD-Player-Positions-and-Stats-r15.zip"
$products = @(
    @{ Setup='Deadlock-HUD-Manager-Setup-0.4.103.exe'; App='DeadlockHUDManager.exe'; Dir='check-hud' }
)
foreach ($product in $products) {
    $dest = Join-Path $env:RUNNER_TEMP $product.Dir
    $setup = Start-Process (Join-Path $out $product.Setup) -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dest`"" -Wait -PassThru
    if ($setup.ExitCode) { throw "$($product.Setup) installation failed: $($setup.ExitCode)" }
    $smoke = Start-Process (Join-Path $dest $product.App) -ArgumentList '--check-release-config' -Wait -PassThru
    if ($smoke.ExitCode) { throw "$($product.App) startup check failed: $($smoke.ExitCode)" }
    Write-Host "STUDIO_INSTALLED $($product.Setup) $($product.App)"
}
$fullPackages = Join-Path $env:RUNNER_TEMP 'check-hud/Panorama/0.4.103'
foreach ($resource in @('assets/hud-preview-battle-report-stock-8701.png', 'assets/hud-preview-battle-report-stock-8703.png', 'panorama/hero_state.js', 'panorama/health_sampler.js', 'panorama/match_id.js', 'panorama/postgame_awards.js', 'panorama/minimap_numbers.js', 'source_tv/player_upgrades.mjs', 'panorama/native_objectives.js', 'panorama/roster_loadout.js', 'panorama/spectator_slots.js', 'hud_web/layout.js', 'hud_web/default/overlay.js', 'hud_web/editor/render.js', 'hud_web/match-extras.js', 'hud_web/match-extras.css', 'hud_web/tournament-analytics.js', 'hud_web/overview.js', 'source_tv/control_catalog.mjs')) {
    $relative = "observer_assist/$resource"
    $installedResource = Join-Path $env:RUNNER_TEMP "check-hud/_internal/$relative"
    if (!(Test-Path -LiteralPath $installedResource) -or
        (Get-FileHash $installedResource).Hash -ne (Get-FileHash (Join-Path $root $relative)).Hash) {
        throw "Installed HUD resource is missing or differs from the source: $resource"
    }
}
$variants = @(Get-ChildItem (Join-Path $assets 'Panorama') -Filter '*.vpk')
foreach ($variant in $variants) {
    $installed = Join-Path $fullPackages $variant.Name
    if ((Get-FileHash $installed).Hash -ne (Get-FileHash $variant.FullName).Hash) { throw "Installed package differs: $($variant.Name)" }
}
$installedR15 = Join-Path $env:RUNNER_TEMP 'check-hud/ModManager/HUD-Player-Positions-and-Stats-r15.vpk'
if ((Get-FileHash $installedR15).Hash -ne '1ae860c9a9184540426159d8096531cc158985696172c964dc15142a2b503682') { throw 'Installed r15 differs from the independently built reference' }
Write-Host "STUDIO_VERIFIED $($variants.Count) native HUD packages and standalone Mod Manager r15"
foreach ($asset in (Get-ChildItem $out -File)) {
    $hash = (Get-FileHash $asset.FullName).Hash.ToLowerInvariant()
    Write-Host "STUDIO_SHA256 $($asset.Name) $hash $($asset.Length)"
}
