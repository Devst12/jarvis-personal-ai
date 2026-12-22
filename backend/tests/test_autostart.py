import pytest
from pathlib import Path
from fastapi.testclient import TestClient

from app.api import autostart
from app.config import settings
from app.main import app


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.api_token}"}


def test_autostart_status_reports_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autostart, "_is_installed", lambda: True)
    client = TestClient(app)
    response = client.get("/api/autostart", headers=_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["installed"] is True
    assert body["task_name"] == "JARVIS"


def test_autostart_install_runs_the_install_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_run(script_name: str) -> str:
        calls.append(script_name)
        return "installed"

    monkeypatch.setattr(autostart, "_run_script", fake_run)
    monkeypatch.setattr(autostart, "_is_installed", lambda: True)
    client = TestClient(app)
    response = client.post(
        "/api/autostart", headers=_headers(), json={"action": "install"}
    )
    assert response.status_code == 200
    assert calls == ["install_autostart.ps1"]
    assert response.json()["installed"] is True
    assert response.json()["message"] == "installed"


def test_autostart_uninstall_runs_the_uninstall_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_run(script_name: str) -> str:
        calls.append(script_name)
        return "removed"

    monkeypatch.setattr(autostart, "_run_script", fake_run)
    monkeypatch.setattr(autostart, "_is_installed", lambda: False)
    client = TestClient(app)
    response = client.post(
        "/api/autostart", headers=_headers(), json={"action": "uninstall"}
    )
    assert response.status_code == 200
    assert calls == ["uninstall_autostart.ps1"]
    assert response.json()["installed"] is False


def test_autostart_rejects_unknown_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(script_name: str) -> str:
        raise AssertionError("script should not run for an invalid action")

    monkeypatch.setattr(autostart, "_run_script", boom)
    client = TestClient(app)
    response = client.post(
        "/api/autostart", headers=_headers(), json={"action": "toggle"}
    )
    assert response.status_code == 422


def test_hidden_launcher_starts_local_bonsai_with_four_threads() -> None:
    project_root = Path(__file__).resolve().parents[2]
    script = (project_root / "scripts" / "start_hidden.ps1").read_text(
        encoding="utf-8"
    )

    assert "Ternary-Bonsai-2-9B-Q2_0.gguf" in script
    assert "--no-mmproj" in script
    assert "--reasoning-budget', '0'" in script
    assert "--threads', '4'" in script
    assert "--alias', 'bonsai-9b'" in script
    assert "-hf" not in script


def test_hidden_launcher_waits_for_local_model_and_avoids_duplicates() -> None:
    project_root = Path(__file__).resolve().parents[2]
    script = (project_root / "scripts" / "start_hidden.ps1").read_text(
        encoding="utf-8"
    )
    install_script = (project_root / "scripts" / "install_autostart.ps1").read_text(
        encoding="utf-8"
    )

    assert "http://127.0.0.1:8080/health" in script
    assert "llama.log" in script
    assert "Get-CimInstance Win32_Process" in script
    assert "uvicorn\\s+app\\.main:app" in script
    assert "-MultipleInstances IgnoreNew" in install_script
    assert "New-ScheduledTaskTrigger -AtLogOn" in install_script
