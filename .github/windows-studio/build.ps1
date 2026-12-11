$ErrorActionPreference = 'Stop'
$root = Get-Location
$previous = Join-Path $env:RUNNER_TEMP 'released-hud.exe'
$url = 'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.79/Deadlock-HUD-Manager-Setup-0.4.79.exe'
Invoke-WebRequest -Uri $url -OutFile $previous
if ((Get-FileHash $previous).Hash -ne '22d63f38334b8b1b754d971bc021fb0e12fe5b266346362b0fa07bdd2defa12b') { throw 'Previous installer checksum mismatch' }
$installDir = Join-Path $env:RUNNER_TEMP 'released-hud'
$setup = Start-Process -FilePath $previous -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$installDir`"" -Wait -PassThru
if ($setup.ExitCode) { throw "Previous installer exited with $($setup.ExitCode)" }
$old = Join-Path $env:RUNNER_TEMP 'studio-assets-base'
$assets = Join-Path $env:RUNNER_TEMP 'studio-assets-current'
New-Item $old -ItemType Directory | Out-Null
Copy-Item "$installDir/Panorama/0.4.79" "$old/Panorama" -Recurse
Copy-Item "$env:LOCALAPPDATA/DeadlockHUDManager/HUDs" "$old/HUDs" -Recurse
Copy-Item "$env:LOCALAPPDATA/DeadlockHUDManager/GameIcons" "$old/GameIcons" -Recurse
python -m tools.refresh_live_assets $old $assets
if ($LASTEXITCODE) { throw 'Could not refresh game assets' }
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
$stat = Get-Content "$PSScriptRoot/dsm-client-config.json" -Raw | ConvertFrom-Json
& ./release/windows/build.ps1 -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -Assets $assets -LicensePublicKey $hud.licenseKey -UpdatePublicKey $hud.updateKey -Channel $hud.channel -Activation $hud.activation -WithoutActivation -SetupArchX64 -OutDir $out
& ./release/windows/build-companions.ps1 -Product dsm -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -LicensePublicKey $stat.licenseKey -StatUpdatePublicKey $stat.updateKey -StatChannel $stat.channel -Activation $stat.activation -WithoutActivation -OutDir $out
Compress-Archive -LiteralPath "$out/HUD-Player-Positions-and-Stats-r7.vpk" -DestinationPath "$out/HUD-Player-Positions-and-Stats-r7.zip"
$products = @(
    @{ Setup='Deadlock-HUD-Manager-Setup-0.4.84.exe'; App='DeadlockHUDManager.exe'; Dir='check-hud' },
    @{ Setup='Deadlock-Stat-Manager-Setup-1.0.79.exe'; App='DeadlockStatManager.exe'; Dir='check-stat' }
)
foreach ($product in $products) {
    $dest = Join-Path $env:RUNNER_TEMP $product.Dir
    $setup = Start-Process (Join-Path $out $product.Setup) -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dest`"" -Wait -PassThru
    if ($setup.ExitCode) { throw "$($product.Setup) installation failed: $($setup.ExitCode)" }
    $smoke = Start-Process (Join-Path $dest $product.App) -ArgumentList '--check-release-config' -Wait -PassThru
    if ($smoke.ExitCode) { throw "$($product.App) startup check failed: $($smoke.ExitCode)" }
    Write-Host "STUDIO_INSTALLED $($product.Setup) $($product.App)"
}
$fullPackages = Join-Path $env:RUNNER_TEMP 'check-hud/Panorama/0.4.84'
$variants = @(Get-ChildItem (Join-Path $assets 'Panorama') -Filter '*.vpk')
foreach ($variant in $variants) {
    $installed = Join-Path $fullPackages $variant.Name
    if ((Get-FileHash $installed).Hash -ne (Get-FileHash $variant.FullName).Hash) { throw "Installed package differs: $($variant.Name)" }
}
$installedR7 = Join-Path $env:RUNNER_TEMP 'check-hud/ModManager/HUD-Player-Positions-and-Stats-r7.vpk'
if ((Get-FileHash $installedR7).Hash -ne 'a2c8a429dbf14123444cfa850b811927250d4398fb74485fead897b3ce4c5556') { throw 'Installed r7 differs from the independently built reference' }
Write-Host "STUDIO_VERIFIED $($variants.Count) native HUD packages and standalone Mod Manager r7"
foreach ($asset in (Get-ChildItem $out -File)) {
    $hash = (Get-FileHash $asset.FullName).Hash.ToLowerInvariant()
    Write-Host "STUDIO_SHA256 $($asset.Name) $hash $($asset.Length)"
}
