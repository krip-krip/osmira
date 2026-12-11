<#
.SYNOPSIS
    Checks install.ps1 end to end on a Windows machine with no agent installed
    (CI: windows-latest). Run as administrator. Leaves C:\ProgramData\Osmira.

    install (Core unreachable on purpose) -> the agent runs as Network Service
    and writes its state -> stop = Ctrl+C, the agent stops cleanly -> killed,
    Shawl starts it again -> update keeps the node id -> uninstall keeps the data.
#>
#Requires -Version 5.1
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 3

$install = Join-Path $PSScriptRoot "install.ps1"
$data = Join-Path $env:ProgramData "Osmira"
$log = Join-Path $data "logs\agent.log"
$statusFile = Join-Path $data "state\status.json"
$nodeIdFile = Join-Path $data "state\node_id"

function Check([bool] $ok, [string] $what) {
    if (-not $ok) { throw "FAILED: $what" }
    Write-Host "ok: $what"
}

function WaitFor([scriptblock] $condition, [string] $what, [int] $seconds = 60) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while (-not (& $condition)) {
        if ((Get-Date) -gt $deadline) {
            if (Test-Path $log) { Get-Content $log -Tail 30 | Write-Host }
            Get-ChildItem (Join-Path $data "logs") -ErrorAction SilentlyContinue |
                Where-Object Name -like "shawl*" | ForEach-Object { Get-Content $_.FullName -Tail 20 | Write-Host }
            throw "FAILED: $what (after $seconds s)"
        }
        Start-Sleep -Milliseconds 500
    }
    Write-Host "ok: $what"
}

function AgentProcess {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -like "*-m osmira_agent*" }
}

# Get-Content reads a file the agent keeps open (ReadAllText refuses).
function LogText { if (Test-Path $log) { Get-Content -Raw -LiteralPath $log } else { "" } }

# Port 9 (discard): nothing answers, the agent runs on without the Core.
& $install install -CoreUrl "http://127.0.0.1:9" -Label "ci-runner"

$service = Get-Service OsmiraAgent
Check ($service.Status -eq "Running") "service running"
Check ((Get-CimInstance Win32_Service -Filter "Name='OsmiraAgent'").StartName -eq "NT AUTHORITY\NetworkService") "runs as Network Service"
Check ((Get-CimInstance Win32_Service -Filter "Name='OsmiraAgent'").StartMode -eq "Auto") "starts with Windows"
WaitFor { Test-Path $statusFile } "status.json written by Network Service"
$status = [IO.File]::ReadAllText($statusFile) | ConvertFrom-Json
Check ($status.core_reached -eq $false) "Core unreachable reported"
Check ($status.status.metrics.mem_total_mb -gt 0) "Windows figures in the status"
Check (Test-Path $nodeIdFile) "node id drawn"
$nodeId = [IO.File]::ReadAllText($nodeIdFile).Trim()
Check ((LogText) -match "osmira-agent") "log file written"

Stop-Service OsmiraAgent
Check ((LogText) -match "stopping") "stop = Ctrl+C, the agent stopped cleanly"

Start-Service OsmiraAgent
WaitFor { AgentProcess } "agent started again"
$first = (AgentProcess).ProcessId
Stop-Process -Id $first -Force
WaitFor { $p = AgentProcess; $p -and $p.ProcessId -ne $first } "agent killed, started again by Shawl" 30

& $install update
Check ((Get-Service OsmiraAgent).Status -eq "Running") "running after update"
Check ([IO.File]::ReadAllText($nodeIdFile).Trim() -eq $nodeId) "node id kept by update"

& $install uninstall
Check (-not (Get-Service OsmiraAgent -ErrorAction SilentlyContinue)) "service removed"
Check (-not (Test-Path (Join-Path $env:ProgramFiles "Osmira"))) "program removed"
Check ([IO.File]::ReadAllText($nodeIdFile).Trim() -eq $nodeId) "node id kept by uninstall"
Write-Host "All checks passed."
