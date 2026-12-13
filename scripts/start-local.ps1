<#
.SYNOPSIS
  Starts the local AEIP development environment on Windows: PostgreSQL, the API and the frontend.

.DESCRIPTION
  Each service is started only if it is not already running, so the script is safe to run twice.
  The API and the frontend run in their own minimised windows; logs go to the console of each window.
  Nothing here reads or prints secrets: the API reads .env itself.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\start-local.ps1
  powershell -ExecutionPolicy Bypass -File scripts\start-local.ps1 -SkipFrontend
#>
param(
    [string]$PgHome = $(if ($env:AEIP_PG_HOME) { $env:AEIP_PG_HOME } else { Join-Path $env:USERPROFILE ".aeip-tools" }),
    [int]$ApiPort = 8000,
    [int]$WebPort = 5173,
    [switch]$SkipFrontend
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$PgCtl = Join-Path $PgHome "pgsql\bin\pg_ctl.exe"
$PgIsReady = Join-Path $PgHome "pgsql\bin\pg_isready.exe"
$PgData = Join-Path $PgHome "pgdata"
$PgLog = Join-Path $PgHome "postgres.log"
$Python = Join-Path $Root ".venv\Scripts\python.exe"

function Test-Port([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

# 1. PostgreSQL
& $PgCtl status -D $PgData *> $null
if ($LASTEXITCODE -eq 0) {
    Write-Host "PostgreSQL is already running."
} else {
    Write-Host "Starting PostgreSQL ($PgData)..."
    Start-Process -FilePath $PgCtl -ArgumentList @("start", "-D", "`"$PgData`"", "-l", "`"$PgLog`"") -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        & $PgIsReady -h 127.0.0.1 -p 5432 *> $null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 1
    }
    & $PgIsReady -h 127.0.0.1 -p 5432
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL did not become ready; see $PgLog" }
}

# 2. API
if (Test-Port $ApiPort) {
    Write-Host "Port $ApiPort is already in use; assuming the API is running."
} else {
    Write-Host "Starting the API on http://127.0.0.1:$ApiPort ..."
    $cmd = "`$env:PYTHONUTF8='1'; `$env:PYTHONPATH='backend;.'; Set-Location '$Root'; " +
           "& '$Python' -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port $ApiPort"
    Start-Process powershell -ArgumentList @("-NoExit", "-Command", $cmd) -WindowStyle Minimized
}

# 3. Frontend
if (-not $SkipFrontend) {
    if (Test-Port $WebPort) {
        Write-Host "Port $WebPort is already in use; assuming the frontend is running."
    } else {
        Write-Host "Starting the frontend on http://127.0.0.1:$WebPort ..."
        $cmd = "Set-Location '$Root\frontend'; npm run dev -- --host 127.0.0.1 --port $WebPort --strictPort"
        Start-Process powershell -ArgumentList @("-NoExit", "-Command", $cmd) -WindowStyle Minimized
    }
}

# 4. Wait for the API health check (never calls the AI model)
for ($i = 0; $i -lt 60; $i++) {
    try {
        $h = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/v1/health" -TimeoutSec 3
        Write-Host ("API status: {0} (database {1}, warehouse ready {2}, AI configured {3})" -f `
            $h.status, $h.database, $h.warehouse_ready, $h.ai_analyst_configured)
        if ($h.reasons) { Write-Host ("Reasons: " + ($h.reasons -join ", ")) }
        break
    } catch { Start-Sleep -Seconds 1 }
}
Write-Host "Frontend: http://127.0.0.1:$WebPort    API docs: http://127.0.0.1:$ApiPort/docs"
