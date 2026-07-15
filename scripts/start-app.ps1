#Requires -Version 5.1
<#
.SYNOPSIS
    Start the Genomics Cost Estimator web app in the background on port 7863.
.DESCRIPTION
    Launches `uv run python -m genomics_cost_estimator.web` detached, writing output
    to logs/app.log, then waits for the port to accept connections. Run stop-app.ps1
    to stop it.
#>
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Port = 7863
$Url = "http://127.0.0.1:$Port"

$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    $existingPid = $existing.OwningProcess | Select-Object -First 1
    Write-Host "App is already listening on port $Port (PID $existingPid)."
    Write-Host "Open $Url  -  run scripts\stop-app.ps1 to stop it."
    return
}

$LogDir = Join-Path $RepoRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$OutLog = Join-Path $LogDir "app.log"
$ErrLog = Join-Path $LogDir "app.err.log"

Write-Host "Starting Genomics Cost Estimator on $Url ..."
$proc = Start-Process -FilePath "uv" `
    -ArgumentList "run", "python", "-m", "genomics_cost_estimator.web" `
    -WorkingDirectory $RepoRoot `
    -RedirectStandardOutput $OutLog `
    -RedirectStandardError $ErrLog `
    -PassThru

# Startup imports pandas + weasyprint (~10s), so poll the port before reporting ready.
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Ready. Open $Url"
        Write-Host "Logs: $OutLog  |  Stop: scripts\stop-app.ps1"
        return
    }
    if ($proc.HasExited) {
        Write-Warning "App process exited during startup (exit code $($proc.ExitCode)). See $ErrLog"
        return
    }
}
Write-Warning "App did not start listening on port $Port within 30s. See $OutLog / $ErrLog"
