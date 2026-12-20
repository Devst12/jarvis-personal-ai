from __future__ import annotations

import subprocess
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from app.config import PROJECT_ROOT

router = APIRouter()
TASK_NAME = "JARVIS"
_SCRIPTS = {"install": "install_autostart.ps1", "uninstall": "uninstall_autostart.ps1"}


class AutostartUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["install", "uninstall"]


def _run_script(script_name: str) -> str:
    script = PROJECT_ROOT / "scripts" / script_name
    if not script.exists():
        raise HTTPException(status_code=500, detail=f"Missing script: {script_name}")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not run the autostart script.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or script_name).strip()
        raise HTTPException(status_code=500, detail=detail)
    return (result.stdout or "").strip()


def _is_installed() -> bool:
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                f"if (Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue) {{ 'yes' }} else {{ 'no' }}",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return result.stdout.strip() == "yes"
    except Exception:
        return False


def get_status() -> dict[str, Any]:
    return {"installed": _is_installed(), "task_name": TASK_NAME}


@router.get("/autostart")
def read_autostart() -> dict[str, Any]:
    return get_status()


@router.post("/autostart")
def update_autostart(payload: AutostartUpdate) -> dict[str, Any]:
    message = _run_script(_SCRIPTS[payload.action])
    return {**get_status(), "message": message}