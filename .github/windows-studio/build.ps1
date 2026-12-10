$ErrorActionPreference = 'Stop'
$root = Get-Location
$previous = Join-Path $env:RUNNER_TEMP 'released-hud.exe'
$url = 'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.78/Deadlock-HUD-Manager-Setup-0.4.78.exe'
Invoke-WebRequest -Uri $url -OutFile $previous
if ((Get-FileHash $previous).Hash -ne '3f8373bdbeeb4ca752b4aeb2c2f16427ef160423daa5b631a99a0265829cda98') { throw 'Previous installer checksum mismatch' }
$installDir = Join-Path $env:RUNNER_TEMP 'released-hud'
$setup = Start-Process -FilePath $previous -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$installDir`"" -Wait -PassThru
if ($setup.ExitCode) { throw "Previous installer exited with $($setup.ExitCode)" }
$old = Join-Path $env:RUNNER_TEMP 'studio-assets-base'
$assets = Join-Path $env:RUNNER_TEMP 'studio-assets-current'
New-Item $old -ItemType Directory | Out-Null
Copy-Item "$installDir/Panorama/0.4.78" "$old/Panorama" -Recurse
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
$compiler = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (!$compiler) { $compiler = "${env:ProgramFiles(x86)}/Inno Setup 6/ISCC.exe" }
$out = Join-Path $root 'build/studio-packages'
$hud = Get-Content "$PSScriptRoot/dhm-client-config.json" -Raw | ConvertFrom-Json
$stat = Get-Content "$PSScriptRoot/dsm-client-config.json" -Raw | ConvertFrom-Json
& ./release/windows/build.ps1 -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -Assets $assets -LicensePublicKey $hud.licenseKey -UpdatePublicKey $hud.updateKey -Channel $hud.channel -Activation $hud.activation -WithoutActivation -SetupArchX64 -OutDir $out
& ./release/windows/build-companions.ps1 -Product dsm -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -LicensePublicKey $stat.licenseKey -StatUpdatePublicKey $stat.updateKey -StatChannel $stat.channel -Activation $stat.activation -WithoutActivation -OutDir $out
Compress-Archive -LiteralPath "$out/HUD-Player-Positions-and-Stats-r6.vpk" -DestinationPath "$out/HUD-Player-Positions-and-Stats-r6.zip"
Get-ChildItem $out -File | Get-FileHash -Algorithm SHA256 | Format-Table
