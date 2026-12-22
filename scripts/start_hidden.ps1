$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$BackendRoot = Join-Path $ProjectRoot 'backend'
$Model = Join-Path $ProjectRoot 'data\models\Ternary-Bonsai-2-9B-Q2_0.gguf'
$Logs = Join-Path $ProjectRoot 'data\logs'
$LlamaLog = Join-Path $Logs 'llama.log'
$LlamaStdoutLog = Join-Path $Logs 'llama-stdout.log'
$BackendStdoutLog = Join-Path $Logs 'launcher.out.log'
$BackendStderrLog = Join-Path $Logs 'launcher.err.log'
$HealthCheck = @'
import sys
import time

import httpx

for attempt in range(3):
    try:
        response = httpx.get(sys.argv[1], timeout=5)
        if response.status_code == 200:
            raise SystemExit(0)
    except httpx.HTTPError:
        pass
    if attempt < 2:
        time.sleep(0.5 * (2**attempt))
raise SystemExit(1)
'@

if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Project virtual environment not found. Create it with: py -3.12 -m venv .venv'
}
if (-not (Test-Path -LiteralPath $Model)) {
    throw 'Local Bonsai model not found. Download Ternary-Bonsai-2-9B-Q2_0.gguf before installing autostart.'
}
New-Item -ItemType Directory -Path $Logs -Force | Out-Null

function Rotate-Log([string]$Path) {
    if ((Test-Path -LiteralPath $Path) -and (Get-Item -LiteralPath $Path).Length -ge 1MB) {
        Remove-Item -LiteralPath "$Path.3" -Force -ErrorAction SilentlyContinue
        Move-Item -LiteralPath "$Path.2" -Destination "$Path.3" -Force -ErrorAction SilentlyContinue
        Move-Item -LiteralPath "$Path.1" -Destination "$Path.2" -Force -ErrorAction SilentlyContinue
        Move-Item -LiteralPath $Path -Destination "$Path.1" -Force
    }
}

function Test-LocalHealth([string]$Url) {
    & $Python -c $HealthCheck $Url | Out-Null
    return $LASTEXITCODE -eq 0
}

$ServerCandidates = @(Get-Command 'llama-server.exe' -ErrorAction SilentlyContinue)
$LlamaServer = if ($ServerCandidates.Count -gt 0) { $ServerCandidates[0].Source } else { $null }
if (-not $LlamaServer) {
    $WingetPackages = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    $LlamaServer = Get-ChildItem -LiteralPath $WingetPackages -Directory -Filter 'ggml.llamacpp*' -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName 'llama-server.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
}
if (-not $LlamaServer) {
    throw 'llama-server.exe is missing. Install it with: winget install --id ggml.llamacpp --exact --accept-package-agreements --accept-source-agreements --skip-dependencies --scope user'
}

$LlamaProcesses = @(Get-CimInstance Win32_Process -Filter "Name='llama-server.exe'" |
    Where-Object { $_.CommandLine -like "*$([IO.Path]::GetFileName($Model))*" -and $_.CommandLine -match '--port\s+8080' })
if ($LlamaProcesses.Count -gt 0) {
    if (-not (Test-LocalHealth 'http://127.0.0.1:8080/health')) {
        throw 'A Bonsai llama-server process is already running but its local health check failed.'
    }
} else {
    $PortOwner = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($PortOwner) {
        throw 'Port 8080 is already in use by a process other than the configured Bonsai server.'
    }

    Rotate-Log $LlamaLog
    Rotate-Log $LlamaStdoutLog
    $QuotedModel = '"' + $Model + '"'
    $LlamaArguments = @(
        '-m', $QuotedModel,
        '-c', '8192', '--no-mmproj', '--reasoning-budget', '0',
        '--host', '127.0.0.1', '--port', '8080',
        '--threads', '4', '-np', '1', '--alias', 'bonsai-9b'
    )
    $LlamaProcess = Start-Process -FilePath $LlamaServer -ArgumentList $LlamaArguments `
        -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $LlamaStdoutLog -RedirectStandardError $LlamaLog

    $Deadline = (Get-Date).AddSeconds(180)
    $ReadyInLog = $false
    while ((Get-Date) -lt $Deadline) {
        if ($LlamaProcess.HasExited) {
            throw "llama-server exited during startup with code $($LlamaProcess.ExitCode). See data/logs/llama.log."
        }
        if (Test-Path -LiteralPath $LlamaLog) {
            $ReadyInLog = [bool](Get-Content -LiteralPath $LlamaLog -Tail 30 | Select-String -Quiet 'listening on http://localhost:8080')
            if ($ReadyInLog) { break }
        }
        Start-Sleep -Seconds 1
    }
    if (-not $ReadyInLog -or -not (Test-LocalHealth 'http://127.0.0.1:8080/health')) {
        throw 'llama-server did not pass its local health check. See data/logs/llama.log.'
    }
}

$ExistingBackend = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'uvicorn\s+app\.main:app' }) | Select-Object -First 1
if ($ExistingBackend) {
    Wait-Process -Id $ExistingBackend.ProcessId
    exit 0
}
$BackendPortOwner = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($BackendPortOwner) {
    throw 'Port 8000 is already in use by a process other than the JARVIS backend.'
}

Rotate-Log $BackendStdoutLog
Rotate-Log $BackendStderrLog
$BackendArguments = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
$Backend = Start-Process -FilePath $Python -ArgumentList $BackendArguments `
    -WorkingDirectory $BackendRoot -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $BackendStdoutLog -RedirectStandardError $BackendStderrLog
$Backend.WaitForExit()
exit $Backend.ExitCode
