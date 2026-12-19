# Starts the optional cloudflared quick tunnel and prints its URL.
# WARNING: this makes your converter reachable at a PUBLIC https://*.trycloudflare.com URL until you stop it.
# Works in Windows PowerShell 5.1: native stderr is never merged into the pipeline (compose writes the logs to stdout, so
# `docker compose logs tunnel 2>$null` still shows the URL); success is judged by $LASTEXITCODE. Only the URL is printed from the logs.
$ErrorActionPreference = 'Continue'
Set-Location (Join-Path $PSScriptRoot '..')

Write-Output 'WARNING: starting the tunnel makes your converter PUBLIC at a trycloudflare.com URL.'
Write-Output 'Stop it with: docker compose stop tunnel'

# Remove any old tunnel container first (fresh container => fresh logs => fresh URL; web/api/redis untouched).
docker compose --profile tunnel rm -sf tunnel *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Output 'Could not remove the old tunnel container, so the URL would be stale. Try: docker compose rm -sf tunnel. Stop it with: docker compose stop tunnel'
    exit 1
}
docker compose --profile tunnel up -d tunnel *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Output 'docker compose failed to start the tunnel (see: docker compose logs tunnel). Stop it with: docker compose stop tunnel'
    exit 1
}

$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    $logs = (docker compose logs tunnel 2>$null | Out-String)
    if ($logs -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $url = $Matches[0] } else { Start-Sleep -Seconds 2 }
}

if (-not $url) {
    Write-Output 'No tunnel URL after 60 s. Check: docker compose logs tunnel. Stop it with: docker compose stop tunnel'
    exit 1
}
Write-Output $url
Write-Output 'The converter is now PUBLIC at this URL. Stop it with: docker compose stop tunnel'
