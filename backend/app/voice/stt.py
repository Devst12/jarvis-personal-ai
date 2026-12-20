from __future__ import annotations

import os
import tempfile
import threading
from typing import Any

from app.config import settings

_MODEL_CACHE: dict[str, Any] = {}
_MODEL_LOCK = threading.Lock()


class SttUnavailableError(RuntimeError):
    """Raised when the optional faster-whisper dependency is not installed."""


def _load_model(model_size: str) -> Any:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SttUnavailableError(
            "Offline speech-to-text is not installed. Install backend/requirements-voice.txt "
            "and restart the backend."
        ) from exc
    with _MODEL_LOCK:
        model = _MODEL_CACHE.get(model_size)
        if model is None:
            model = WhisperModel(model_size, device="cpu", compute_type="int8")
            _MODEL_CACHE[model_size] = model
        return model


def transcribe(
    audio: bytes,
    language: str | None = None,
    model_size: str | None = None,
) -> str:
    """Transcribe audio bytes offline with faster-whisper (CPU, int8)."""
    size = model_size or settings.voice_stt_model
    model = _load_model(size)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        handle.write(audio)
        path = handle.name
    try:
        segments, _info = model.transcribe(path, language=language)
        return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass