$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ActivateScript = Join-Path $ProjectRoot '.venv\Scripts\Activate.ps1'

if (-not (Test-Path -LiteralPath $ActivateScript)) {
    throw 'Project virtual environment not found. Create it with: py -3.12 -m venv .venv'
}

. $ActivateScript
Set-Location (Join-Path $ProjectRoot 'backend')
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
