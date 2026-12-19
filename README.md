# Project JARVIS

A personal assistant built phase by phase. The backend uses Python 3.12, FastAPI and SQLite and is designed to run locally on Windows.

## Setup (PowerShell)

From the project root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and replace `API_TOKEN` with a long random local token. Keep `.env` private; Git ignores it.

## Tests

```powershell
.\.venv\Scripts\Activate.ps1
Set-Location backend
pytest
Set-Location ..
```

The backend API and database setup instructions will be added in their respective build steps.
