#Requires -Version 5.1
<#
.SYNOPSIS
    Stop the Genomics Cost Estimator web app running on port 7863.
.DESCRIPTION
    Finds the process listening on port 7863 and terminates it. Safe to run when
    nothing is listening.
#>
$ErrorActionPreference = "Stop"
$Port = 7863

$conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $conns) {
    Write-Host "No app is listening on port $Port."
    return
}

$processIds = $conns.OwningProcess | Sort-Object -Unique
foreach ($processId in $processIds) {
    try {
        $p = Get-Process -Id $processId -ErrorAction Stop
        Stop-Process -Id $processId -Force -ErrorAction Stop
        Write-Host "Stopped $($p.ProcessName) (PID $processId) on port $Port."
    } catch {
        Write-Warning "Could not stop PID ${processId}: $($_.Exception.Message)"
    }
}
