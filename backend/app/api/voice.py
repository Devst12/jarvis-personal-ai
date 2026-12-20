import base64
import binascii
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.voice import stt

router = APIRouter()


class TranscribeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audio_base64: str = Field(min_length=1)
    language: str | None = Field(default=None, max_length=16)


@router.post("/voice/transcribe")
def transcribe_audio(payload: TranscribeRequest) -> dict[str, Any]:
    if not settings.voice_offline:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Offline speech-to-text is disabled. Set VOICE_OFFLINE=true, install "
                "backend/requirements-voice.txt, and restart the backend to transcribe locally."
            ),
        )
    try:
        audio = base64.b64decode(payload.audio_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="audio_base64 is not valid base64.",
        ) from exc
    if not audio:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty audio.")
    try:
        transcript = stt.transcribe(audio, language=payload.language)
    except stt.SttUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not transcribe the audio file.",
        ) from exc
    return {
        "transcript": transcript,
        "engine": "offline",
        "language": payload.language,
    }