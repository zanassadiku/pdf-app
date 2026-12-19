# Starts the optional cloudflared quick tunnel and prints its URL.
# WARNING: this makes the converter reachable at a PUBLIC https://*.trycloudflare.com URL until you stop it.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

$out = docker compose --profile tunnel up -d tunnel 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) { Write-Error $out; exit 1 }

$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    $logs = (docker compose logs tunnel 2>&1 | Out-String)
    if ($logs -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $url = $Matches[0] } else { Start-Sleep -Seconds 2 }
}

if (-not $url) {
    Write-Error 'No tunnel URL after 60 s. Check: docker compose logs tunnel'
    exit 1
}
Write-Output $url
Write-Output 'The converter is now PUBLIC at this URL. Stop it with: docker compose stop tunnel'
