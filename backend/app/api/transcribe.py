"""Turn a short voice recording into text for the chat box."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.services import Services, get_services
from app.speech.stt import TranscriptionError

router = APIRouter(tags=["speech"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # ~10 minutes of Opus; the UI stops recording at 60 s


class TranscriptOut(BaseModel):
    text: str


@router.post("/transcribe")
async def transcribe(
    audio: UploadFile, services: Annotated[Services, Depends(get_services)]
) -> TranscriptOut:
    content_type = (audio.content_type or "").split(";")[0]
    if content_type and not content_type.startswith(("audio/", "video/webm")):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload an audio recording.")
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The recording is too long.")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The recording is empty.")
    try:
        text = await asyncio.to_thread(services.transcriber().transcribe, data)
    except TranscriptionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return TranscriptOut(text=text)
