"""Speech-to-text with faster-whisper, running locally (no API key, audio never leaves the host)."""

import io
import threading
from typing import Protocol

from app.config import Settings


class TranscriptionError(RuntimeError):
    """The audio couldn't be transcribed. The message is safe to show users."""


class Transcriber(Protocol):
    def transcribe(self, audio: bytes) -> str: ...


class WhisperTranscriber:
    """Loads the model on first use (it downloads once, ~145 MB for base.en) and reuses it."""

    def __init__(self, model: str, device: str, compute_type: str) -> None:
        self._args = (model, device, compute_type)
        self._model = None
        self._load_lock = threading.Lock()
        # One transcription at a time keeps CPU use predictable on a laptop.
        self._run_lock = threading.Lock()

    def _load(self):
        with self._load_lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                model, device, compute_type = self._args
                self._model = WhisperModel(model, device=device, compute_type=compute_type)
        return self._model

    def transcribe(self, audio: bytes) -> str:
        model = self._load()
        with self._run_lock:
            try:
                # PyAV decodes the browser's WebM/Opus (or WAV, MP3...) from memory.
                segments, _info = model.transcribe(io.BytesIO(audio), beam_size=1, vad_filter=True)
                return " ".join(s.text.strip() for s in segments).strip()
            except Exception as exc:  # decoding errors from PyAV, etc.
                raise TranscriptionError("Couldn't read that recording. Try again.") from exc


def create_transcriber(settings: Settings) -> Transcriber:
    return WhisperTranscriber(
        settings.whisper_model, settings.whisper_device, settings.whisper_compute_type
    )
