<#
.SYNOPSIS
  Stops the local AEIP development environment: the frontend and API processes listening on their
  ports, then PostgreSQL with a fast (clean) shutdown.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\stop-local.ps1
  powershell -ExecutionPolicy Bypass -File scripts\stop-local.ps1 -KeepDatabase
#>
param(
    [string]$PgHome = $(if ($env:AEIP_PG_HOME) { $env:AEIP_PG_HOME } else { Join-Path $env:USERPROFILE ".aeip-tools" }),
    [int]$ApiPort = 8000,
    [int]$WebPort = 5173,
    [switch]$KeepDatabase
)
$PgCtl = Join-Path $PgHome "pgsql\bin\pg_ctl.exe"
$PgData = Join-Path $PgHome "pgdata"

foreach ($port in @($WebPort, $ApiPort)) {
    $owners = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($procId in $owners) {
        $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -match "^(python|node|uvicorn)") {
            Write-Host "Stopping $($p.ProcessName) (PID $procId) on port $port"
            Stop-Process -Id $procId -Confirm:$false
        } elseif ($p) {
            Write-Host "Port $port is held by $($p.ProcessName) (PID $procId); not stopping an unrelated process."
        }
    }
}

if (-not $KeepDatabase) {
    & $PgCtl status -D $PgData *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Stopping PostgreSQL (fast, clean shutdown)..."
        & $PgCtl stop -D $PgData -m fast
    } else {
        Write-Host "PostgreSQL is not running."
    }
}
