import base64
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import voice as voice_api
from app.config import settings
from app.main import app
from app.voice import stt


class _Segment:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeModel:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, path: str, language: str | None = None):
        self.calls.append({"path": path, "language": language})
        assert Path(path).exists()
        return ([_Segment(" नमस्ते "), _Segment("जार्विस")], None)


def _audio_body() -> dict[str, str]:
    return {"audio_base64": base64.b64encode(b"audio-bytes").decode()}


def test_transcribe_joins_segments_and_passes_language(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeModel()
    monkeypatch.setattr(stt, "_load_model", lambda size: fake)
    result = stt.transcribe(b"audio-bytes", language="ne")
    assert result == "नमस्ते जार्विस"
    assert fake.calls[0]["language"] == "ne"
    assert not Path(fake.calls[0]["path"]).exists()


def test_transcribe_raises_when_dependency_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(stt.SttUnavailableError):
        stt._load_model("base")


def test_transcribe_endpoint_requires_offline_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "voice_offline", False)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post(
        "/api/voice/transcribe",
        headers=headers,
        json=_audio_body(),
    )
    assert response.status_code == 409
    assert "VOICE_OFFLINE" in response.json()["detail"]


def test_transcribe_endpoint_returns_transcript_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "voice_offline", True)
    monkeypatch.setattr(
        voice_api.stt,
        "transcribe",
        lambda audio, language=None: "नमस्ते जार्विस",
    )
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post(
        "/api/voice/transcribe",
        headers=headers,
        json={**_audio_body(), "language": "ne"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["transcript"] == "नमस्ते जार्विस"
    assert body["engine"] == "offline"
    assert body["language"] == "ne"


def test_transcribe_endpoint_returns_503_when_model_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "voice_offline", True)

    def boom(*args: Any, **kwargs: Any) -> str:
        raise stt.SttUnavailableError("faster-whisper is not installed")

    monkeypatch.setattr(voice_api.stt, "transcribe", boom)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post(
        "/api/voice/transcribe",
        headers=headers,
        json=_audio_body(),
    )
    assert response.status_code == 503
    assert "not installed" in response.json()["detail"]


def test_transcribe_endpoint_rejects_invalid_base64(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "voice_offline", True)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post(
        "/api/voice/transcribe",
        headers=headers,
        json={"audio_base64": "!!!not-base64!!!"},
    )
    assert response.status_code == 400
    assert "base64" in response.json()["detail"]