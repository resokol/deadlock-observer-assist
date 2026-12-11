$ErrorActionPreference = 'Stop'
$root = Get-Location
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
$stat = Get-Content "$PSScriptRoot/dsm-client-config.json" -Raw | ConvertFrom-Json
& ./release/windows/build-companions.ps1 -Product dsm -Python $python -Node "$nodeDir/node.exe" -Compiler $compiler -LicensePublicKey $stat.licenseKey -StatUpdatePublicKey $stat.updateKey -StatChannel $stat.channel -Activation $stat.activation -WithoutActivation -OutDir $out
$setupName = 'Deadlock-Stat-Manager-Setup-1.0.84.exe'
$dest = Join-Path $env:RUNNER_TEMP 'check-stat'
$setup = Start-Process (Join-Path $out $setupName) -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dest`"" -Wait -PassThru
if ($setup.ExitCode) { throw "$setupName installation failed: $($setup.ExitCode)" }
$smoke = Start-Process (Join-Path $dest 'DeadlockStatManager.exe') -ArgumentList '--check-release-config' -Wait -PassThru
if ($smoke.ExitCode) { throw "Stat Manager startup check failed: $($smoke.ExitCode)" }
Write-Host "STUDIO_INSTALLED $setupName DeadlockStatManager.exe"
foreach ($asset in (Get-ChildItem $out -File)) {
    $hash = (Get-FileHash $asset.FullName).Hash.ToLowerInvariant()
    Write-Host "STUDIO_SHA256 $($asset.Name) $hash $($asset.Length)"
}
