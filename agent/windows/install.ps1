<#
.SYNOPSIS
    Installs, updates or removes the Osmira agent as the Windows service
    "OsmiraAgent" (ADR 0025).

.DESCRIPTION
    Run as administrator, from an extracted copy of the repository (no git
    needed), with uv installed (https://docs.astral.sh/uv/).

    Program: C:\Program Files\Osmira  (a Python of its own, the agent and the
             module installed non-editable exactly from uv.lock, Shawl).
    Data:    C:\ProgramData\Osmira    (agent.toml, state\ with node_id, logs\):
             never touched by an update, kept by an uninstall.

    The service runs "python -m osmira_agent" through Shawl, as Network
    Service, started with Windows. Shawl sends Ctrl+C on stop (the agent
    leaves its instances safe) and restarts the agent 5 s after a crash.

.EXAMPLE
    .\install.ps1 install -CoreUrl http://10.7.1.211:8000 -Label "MV control 1"
.EXAMPLE
    .\install.ps1 install -ImportFrom C:\Users\me\osmira\agent
    Takes agent.toml and state\ (the node keeps its id) of an agent started by hand.
.EXAMPLE
    .\install.ps1 update
.EXAMPLE
    .\install.ps1 status
.EXAMPLE
    .\install.ps1 uninstall
#>
#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("install", "update", "uninstall", "status")]
    [string] $Action,
    # Address of OsmiraCore, for a first install without -ImportFrom.
    [string] $CoreUrl,
    # Name of the node in the Core (default: the computer name).
    [string] $Label,
    # Folder of an agent started by hand: its agent.toml and state\ are copied.
    [string] $ImportFrom,
    # Python package of the module to install with the agent.
    [string] $Package = "osmira-mediamtx",
    # Shawl zip already downloaded (machine without internet).
    [string] $ShawlZip,
    # uv.exe (default: found in the PATH or in %USERPROFILE%\.local\bin).
    [string] $Uv
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 3

$ServiceName = "OsmiraAgent"
$PythonVersion = "3.13"
$ShawlVersion = "1.9.0"
$ShawlSha256 = "f883c5d09c9beae2efaeabd8513e7d3f57cd1d0864cec3df4f4a7b6ee904351c"  # shawl-v1.9.0-win64.zip
$ShawlUrl = "https://github.com/mtkennerly/shawl/releases/download/v$ShawlVersion/shawl-v$ShawlVersion-win64.zip"
$StopTimeoutMs = 15000   # Ctrl+C, then killed: more than the agent needs to stop
$RestartDelayMs = 5000
$NetworkServiceSid = "S-1-5-20"   # not the name: it is translated on a French Windows

$ProgramDir = Join-Path $env:ProgramFiles "Osmira"
$DataDir = Join-Path $env:ProgramData "Osmira"
$Venv = Join-Path $ProgramDir "venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Shawl = Join-Path $ProgramDir "shawl.exe"
$Settings = Join-Path $DataDir "agent.toml"
$LogDir = Join-Path $DataDir "logs"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

function Step([string] $text) { Write-Host "== $text" }

# Runs a program; stops the script if it fails. Its messages on stderr are
# not errors (PowerShell 5.1 would take them for errors with "Stop").
function Run([string] $exe, [string[]] $arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $exe @arguments 2>&1 | ForEach-Object { Write-Host "   $_" } }
    finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') failed (exit code $LASTEXITCODE)" }
}

# Same, but returns what the program writes on stdout.
function RunOut([string] $exe, [string[]] $arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $out = & $exe @arguments 2>$null }
    finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') failed (exit code $LASTEXITCODE)" }
    return ($out | Out-String).Trim()
}

function Test-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return ([Security.Principal.WindowsPrincipal] $identity).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Find-Uv {
    if ($Uv) { return $Uv }
    $found = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    $local = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $local) { return $local }
    throw "uv not found: install it (https://docs.astral.sh/uv/) or give -Uv"
}

function Get-AgentService { Get-Service -Name $ServiceName -ErrorAction SilentlyContinue }

function Stop-Agent {
    $service = Get-AgentService
    if ($service -and $service.Status -ne "Stopped") {
        Step "Stopping $ServiceName (Ctrl+C, instances left safe)"
        Stop-Service -Name $ServiceName
        $service.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(30))
    }
}

function Start-Agent {
    Step "Starting $ServiceName"
    Start-Service -Name $ServiceName
    (Get-AgentService).WaitForStatus("Running", [TimeSpan]::FromSeconds(30))
}

# Python of its own under Program Files (Network Service cannot read the one
# uv keeps in the user's profile), then the agent and the module copied in a
# virtual environment, exactly as uv.lock says.
function Install-Program {
    $uvExe = Find-Uv
    New-Item -ItemType Directory -Force -Path $ProgramDir | Out-Null
    # Copies, not links to uv's cache in the user's profile (other permissions).
    $env:UV_LINK_MODE = "copy"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $ProgramDir "python"
    $env:UV_PYTHON_PREFERENCE = "only-managed"   # never a Python found elsewhere

    Step "Python $PythonVersion in $env:UV_PYTHON_INSTALL_DIR"
    Run $uvExe @("python", "install", $PythonVersion)
    $base = RunOut $uvExe @("python", "find", $PythonVersion)
    if (-not $base.StartsWith($env:UV_PYTHON_INSTALL_DIR)) {
        throw "Python $PythonVersion not found in $env:UV_PYTHON_INSTALL_DIR"
    }

    Step "Agent and $Package (from uv.lock, not editable)"
    if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
    Run $uvExe @("venv", "--quiet", "--python", $base, $Venv)
    $requirements = Join-Path $env:TEMP "osmira-requirements.txt"
    Push-Location $Repo
    try {
        Run $uvExe @("export", "--quiet", "--frozen", "--no-dev", "--no-editable",
            "--package", $Package, "--output-file", $requirements)
        # --no-sources: the workspace would install the agent as editable,
        # pointing to this folder instead of a copy.
        Run $uvExe @("pip", "install", "--quiet", "--no-sources", "--python", $Python,
            "--requirement", $requirements)
    }
    finally { Pop-Location; Remove-Item -Force $requirements -ErrorAction SilentlyContinue }
    Run $Python @("-c", "import osmira_agent")
}

function Install-Shawl {
    Step "Shawl $ShawlVersion"
    $zip = $ShawlZip
    if (-not $zip) {
        $zip = Join-Path $env:TEMP "shawl-v$ShawlVersion-win64.zip"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $ShawlUrl -OutFile $zip -UseBasicParsing
    }
    $hash = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash.ToLowerInvariant()
    if ($hash -ne $ShawlSha256) { throw "$zip is not Shawl $ShawlVersion (SHA-256 $hash)" }
    $unpacked = Join-Path $env:TEMP "osmira-shawl"
    if (Test-Path $unpacked) { Remove-Item -Recurse -Force $unpacked }
    Expand-Archive -Path $zip -DestinationPath $unpacked
    Copy-Item -Force (Join-Path $unpacked "shawl.exe") $Shawl
    Remove-Item -Recurse -Force $unpacked
}

# Writes a text file as UTF-8 without BOM (TOML), whatever the PowerShell version.
function Write-Utf8([string] $path, [string] $text) {
    [IO.File]::WriteAllText($path, $text, (New-Object Text.UTF8Encoding $false))
}

function Set-TomlKey([string] $text, [string] $key, [string] $value) {
    $line = "$key = `"$($value.Replace('\', '\\').Replace('"', '\"'))`""
    $pattern = "(?m)^\s*#?\s*$key\s*=.*$"
    if ($text -match $pattern) { return [regex]::new($pattern).Replace($text, $line, 1) }
    return $text.TrimEnd() + "`r`n$line`r`n"
}

# agent.toml and state\ are only written at the first install.
function Install-Data {
    New-Item -ItemType Directory -Force -Path $DataDir, $LogDir | Out-Null
    if (-not (Test-Path $Settings)) {
        if ($ImportFrom) {
            Step "Settings and state taken from $ImportFrom"
            Copy-Item (Join-Path $ImportFrom "agent.toml") $Settings
            $state = Join-Path $ImportFrom "state"
            if (Test-Path $state) { Copy-Item -Recurse $state (Join-Path $DataDir "state") }
        }
        else {
            if (-not $CoreUrl) { throw "first install: give -CoreUrl (or -ImportFrom)" }
            Step "New settings in $Settings"
            Copy-Item (Join-Path $Repo "agent\agent.toml.example") $Settings
        }
        $text = [IO.File]::ReadAllText($Settings)
        if ($CoreUrl) { $text = Set-TomlKey $text "core_url" $CoreUrl }
        if ($Label) { $text = Set-TomlKey $text "label" $Label }
        # Relative to agent.toml: C:\ProgramData\Osmira\state and \logs.
        $text = Set-TomlKey $text "state_dir" "state"
        $text = Set-TomlKey $text "log_dir" "logs"
        Write-Utf8 $Settings $text
    }
    elseif ($CoreUrl -or $Label -or $ImportFrom) {
        Write-Warning "$Settings exists: -CoreUrl, -Label and -ImportFrom are ignored (edit it, then restart the service)"
    }
    # Network Service writes here only.
    Run icacls.exe @($DataDir, "/grant", "*${NetworkServiceSid}:(OI)(CI)M", "/T", "/Q")
}

function Register-Agent {
    if (-not (Get-AgentService)) {
        Step "Service $ServiceName"
        Run $Shawl @("add", "--name", $ServiceName,
            "--cwd", $DataDir,
            "--stop-timeout", "$StopTimeoutMs",
            "--restart-delay", "$RestartDelayMs",
            "--log-dir", $LogDir,
            "--env", "PYTHONUTF8=1",
            "--", $Python, "-m", "osmira_agent", "-c", $Settings)
    }
    # No "password=": Network Service has none (and PowerShell 5.1 drops "").
    Run sc.exe @("config", $ServiceName, "start=", "auto", "obj=", "NT AUTHORITY\NetworkService",
        "DisplayName=", "Osmira agent")
    Run sc.exe @("description", $ServiceName,
        "Links this node to OsmiraCore and runs its module instances (Osmira).")
    # Shawl restarts the agent; Windows only restarts Shawl if it fails itself.
    Run sc.exe @("failure", $ServiceName, "reset=", "86400", "actions=", "restart/5000/restart/5000/restart/30000")
}

function Show-Status {
    $service = Get-AgentService
    if (-not $service) { Write-Host "$ServiceName is not installed."; return }
    Write-Host "$ServiceName : $($service.Status)"
    $status = Join-Path $DataDir "state\status.json"
    if (Test-Path $status) {
        $data = [IO.File]::ReadAllText($status) | ConvertFrom-Json
        Write-Host "Core reached: $($data.core_reached) (last contact $($data.last_contact), written $($data.written_at))"
    }
    $log = Join-Path $LogDir "agent.log"
    if (Test-Path $log) { Write-Host "--- $log"; Get-Content $log -Tail 10 }
}

if ($Action -eq "status") { Show-Status; exit 0 }
if (-not (Test-Administrator)) { throw "run this script as administrator" }

switch ($Action) {
    "install" {
        if (Get-AgentService) { throw "$ServiceName is already installed: use update" }
        Install-Program
        Install-Shawl
        Install-Data
        Register-Agent
        Start-Agent
    }
    "update" {
        if (-not (Get-AgentService)) { throw "$ServiceName is not installed: use install" }
        Stop-Agent
        Install-Program
        Install-Shawl
        Install-Data
        Register-Agent
        Start-Agent
    }
    "uninstall" {
        Stop-Agent
        if (Get-AgentService) { Step "Removing $ServiceName"; Run sc.exe @("delete", $ServiceName) }
        if (Test-Path $ProgramDir) { Remove-Item -Recurse -Force $ProgramDir }
        Write-Host "$DataDir is kept (settings, node id, logs)."
    }
}
Show-Status
