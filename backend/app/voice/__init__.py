"""Optional offline speech-to-text (Phase 9.3)."""

from app.voice.stt import SttUnavailableError, transcribe

__all__ = ["SttUnavailableError", "transcribe"]