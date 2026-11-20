param([string]$Destination = (Join-Path $env:LOCALAPPDATA 'DeadlockObserverAssist\hero-minimap-assets'))

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$null = New-Item -ItemType Directory -Force -Path $Destination
$catalog = @{}
foreach ($language in 'english', 'russian') {
    $url = 'https://api.deadlock-api.com/v1/assets/heroes?language=' + $language
    foreach ($row in (Invoke-RestMethod -Uri $url -TimeoutSec 20)) {
        $hero = [string]$row.class_name
        $icon = [string]$row.images.minimap_image
        if ($hero -cnotmatch '^hero_[a-z0-9_]+$' -or
            $icon -cnotmatch '^https://assets-bucket\.deadlock-api\.com/assets-api-res/images/heroes/[a-z0-9_]+\.png$') {
            continue
        }
        if (!$catalog.ContainsKey($hero)) { $catalog[$hero] = @{ names = @(); url = $icon } }
        $catalog[$hero].names += [string]$row.name
    }
}

$cached = 0
foreach ($hero in $catalog.Keys) {
    $entry = $catalog[$hero]
    $target = Join-Path $Destination ($hero + '.png')
    if (!(Test-Path -LiteralPath $target)) {
        $temporary = $target + '.download'
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $entry.url -TimeoutSec 15 -OutFile $temporary
            Move-Item -LiteralPath $temporary -Destination $target
        } catch {
            Write-Warning "Не удалось загрузить значок $hero."
        } finally {
            if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
        }
    }
    if (Test-Path -LiteralPath $target) { $cached++ }
}
if (!$cached) { throw 'Значки героев недоступны.' }
$catalog | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $Destination 'catalog.json')
Write-Output "Значков в кэше: $cached"
