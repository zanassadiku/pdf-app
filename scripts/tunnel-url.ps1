# Starts the optional cloudflared quick tunnel and prints its URL.
# WARNING: this makes your converter reachable at a PUBLIC https://*.trycloudflare.com URL until you stop it.
# Works in Windows PowerShell 5.1: native stderr is never redirected, success is judged by $LASTEXITCODE.
$ErrorActionPreference = 'Continue'
Set-Location (Join-Path $PSScriptRoot '..')

Write-Output 'WARNING: starting the tunnel makes your converter PUBLIC at a trycloudflare.com URL.'
Write-Output 'Stop it with: docker compose stop tunnel'

docker compose --profile tunnel rm -sf tunnel *> $null   # fresh container => fresh logs/URL; leaves web/api/redis alone
docker compose --profile tunnel up -d tunnel *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Output 'docker compose failed to start the tunnel (see: docker compose logs tunnel). Stop it with: docker compose stop tunnel'
    exit 1
}

$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    $logs = (docker compose logs tunnel *>&1 | Out-String)
    if ($logs -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $url = $Matches[0] } else { Start-Sleep -Seconds 2 }
}

if (-not $url) {
    Write-Output 'No tunnel URL after 60 s. Check: docker compose logs tunnel. Stop it with: docker compose stop tunnel'
    exit 1
}
Write-Output $url
Write-Output 'The converter is now PUBLIC at this URL. Stop it with: docker compose stop tunnel'
