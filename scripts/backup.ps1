$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Project virtual environment not found. Create it with: py -3.12 -m venv .venv'
}

Set-Location $ProjectRoot
& $Python (Join-Path $PSScriptRoot 'backup_database.py')
if ($LASTEXITCODE -ne 0) {
    throw "JARVIS database backup failed with exit code $LASTEXITCODE."
}
