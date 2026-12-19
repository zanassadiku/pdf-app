# Build the Convertly Android debug APK -> mobile/dist/convertly-debug.apk
# Windows PowerShell 5.1 compatible. Needs JDK 17+ and the Android SDK (platform 34, build-tools 34).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$mobile = Join-Path $root 'mobile'

function Invoke-Step([string]$what, [scriptblock]$cmd) {
    Write-Host "==> $what"
    & $cmd
    if ($LASTEXITCODE -ne 0) { Write-Error "$what failed (exit $LASTEXITCODE)"; exit 1 }
}

$localProps = Join-Path $mobile 'android\local.properties'
if (-not (Test-Path $localProps)) {
    $sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
    if (-not (Test-Path $sdk)) { Write-Error "Android SDK not found at $sdk (set ANDROID_HOME)"; exit 1 }
    # local.properties is git-ignored; Gradle wants forward slashes (or escaped backslashes).
    Set-Content -Path $localProps -Encoding ASCII -Value ("sdk.dir=" + ($sdk -replace '\\', '/'))
}

Push-Location $mobile
try {
    Invoke-Step 'npm ci' { npm ci }
    Invoke-Step 'npm run build' { npm run build }
    Invoke-Step 'cap sync android' { npx cap sync android }
    Push-Location 'android'
    try {
        Invoke-Step 'gradlew assembleDebug' { .\gradlew.bat assembleDebug }
    } finally { Pop-Location }

    $apk = Join-Path $mobile 'android\app\build\outputs\apk\debug\app-debug.apk'
    $dist = Join-Path $mobile 'dist'
    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    $out = Join-Path $dist 'convertly-debug.apk'
    Copy-Item -Force $apk $out
    $size = (Get-Item $out).Length
    $hash = (Get-FileHash -Algorithm SHA256 $out).Hash.ToLower()
    Write-Host "APK:    $out"
    Write-Host "Size:   $size bytes ($([math]::Round($size / 1MB, 2)) MB)"
    Write-Host "SHA256: $hash"
} finally { Pop-Location }
