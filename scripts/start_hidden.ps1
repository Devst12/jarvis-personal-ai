$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$BackendRoot = Join-Path $ProjectRoot 'backend'
$Logs = Join-Path $ProjectRoot 'data\logs'

if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Project virtual environment not found. Create it with: py -3.12 -m venv .venv'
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

$StdoutLog = Join-Path $Logs 'launcher.out.log'
$StderrLog = Join-Path $Logs 'launcher.err.log'
Rotate-Log $StdoutLog
Rotate-Log $StderrLog

$Arguments = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
$Server = Start-Process -FilePath $Python -ArgumentList $Arguments `
    -WorkingDirectory $BackendRoot -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog
$Server.WaitForExit()
exit $Server.ExitCode
