from fastapi.testclient import TestClient

from app.main import create_app
from app.speech.stt import TranscriptionError


class FakeTranscriber:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.received: list[bytes] = []

    def transcribe(self, audio: bytes) -> str:
        self.received.append(audio)
        if self.fail:
            raise TranscriptionError("Couldn't read that recording. Try again.")
        return "how are passwords checked"


def client_with(settings, transcriber) -> TestClient:
    return TestClient(create_app(settings, transcriber=transcriber))


def test_transcribes_audio(settings) -> None:
    fake = FakeTranscriber()
    with client_with(settings, fake) as c:
        res = c.post("/api/transcribe", files={"audio": ("q.webm", b"opus-bytes", "audio/webm")})

    assert res.status_code == 200
    assert res.json() == {"text": "how are passwords checked"}
    assert fake.received == [b"opus-bytes"]


def test_rejects_bad_uploads(settings) -> None:
    with client_with(settings, FakeTranscriber()) as c:
        empty = c.post("/api/transcribe", files={"audio": ("q.webm", b"", "audio/webm")})
        wrong = c.post("/api/transcribe", files={"audio": ("q.txt", b"hi", "text/plain")})
        missing = c.post("/api/transcribe")

    assert empty.status_code == 400
    assert wrong.status_code == 415
    assert missing.status_code == 422


def test_rejects_oversized_audio(settings, monkeypatch) -> None:
    monkeypatch.setattr("app.api.transcribe.MAX_AUDIO_BYTES", 10)
    with client_with(settings, FakeTranscriber()) as c:
        res = c.post("/api/transcribe", files={"audio": ("q.webm", b"x" * 11, "audio/webm")})

    assert res.status_code == 413


def test_undecodable_audio_is_422(settings) -> None:
    with client_with(settings, FakeTranscriber(fail=True)) as c:
        res = c.post("/api/transcribe", files={"audio": ("q.webm", b"junk", "audio/webm")})

    assert res.status_code == 422
    assert "Try again" in res.json()["detail"]
