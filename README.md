# Project JARVIS

A personal assistant built phase by phase. The backend uses Python 3.12, FastAPI and SQLite and is designed to run locally on Windows.

## Development workflow

Work phase by phase using the approved JARVIS build guide. When asked to continue, do the next step, or do the next phase, complete all unfinished steps in the current phase and verify its acceptance criteria before stopping. Do not stop after the first step or begin the following phase until requested. Complete only one numbered step when explicitly asked to limit the work to that step. At the end of each requested phase, run the backend tests and record the result, usage instructions and known gaps in `docs/PROGRESS.md`.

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

## Web crawler

The background web crawler reads enabled RSS sources from `sources.yaml` every three hours. Add a source by adding a unique `name`, its RSS `feed_url`, and `enabled: true`. Run one crawl or search saved pages from the project root:

```powershell
.\.venv\Scripts\python.exe scripts\crawl.py now
.\.venv\Scripts\python.exe scripts\crawl.py search "solar telescope"
```

Questions about current news or recent events use a matching crawler page from the last seven days when available. Otherwise JARVIS runs a web search and reads up to three public pages. Regular replies include source links and fetch dates; spoken replies keep citations out of the audio.

## Idle page summaries

When `IDLE_SUMMARIES=true`, JARVIS checks once a minute for an eligible idle window. It summarizes one newest unsummarized crawler page only while Windows reports AC power, both chat and keyboard/mouse input have been idle for at least 10 minutes, and available RAM is at least `IDLE_SUMMARIES_MIN_FREE_RAM_MB` (default 1024). It saves each summary once and no more than 20 per local day. A new chat cancels the active model request. The daily briefing includes saved summaries and source links. Set `IDLE_SUMMARIES=false` in `.env` and restart JARVIS to disable the feature.

## Start JARVIS

Run `scripts\start.ps1` to start the backend in the current PowerShell window. The API listens only on `127.0.0.1:8000`.

To start JARVIS hidden at each Windows logon, run `scripts\install_autostart.ps1` from PowerShell. Task Scheduler starts the backend with the project virtual environment and retries a failed start three times, one minute apart. Use `scripts\uninstall_autostart.ps1` to remove the logon task; this does not stop a running backend. Logs are written to `data\logs\jarvis.log` and rotated launcher output files. The dashboard's **Settings > Autostart** panel shows the current state and turns the logon task on or off (it calls the same scripts).

## Dashboard

Install the current Node.js LTS release, then start the FastAPI backend and run `npm install`, `npm run build`, and `npm start` from `dashboard/`. The dashboard listens only on `127.0.0.1:3000`; sign in with the local `API_TOKEN` from `.env`. It keeps that token in an httpOnly cookie and proxies requests to the API from the Next.js server.

JARVIS can run scheduled jobs only while the laptop is awake and connected. In **Settings > System > Power & battery > Screen and sleep**, set the plugged-in sleep timeout to **Never**. The display can still turn off; the laptop itself must stay awake.

## Database backups

Run `scripts\backup.ps1` to create a consistent SQLite backup in `data\backups`. It uses SQLite's online backup API, checks the backup integrity, and keeps the newest 14 copies. Backups remain on this laptop, so copy them elsewhere periodically if you need protection from disk loss.
