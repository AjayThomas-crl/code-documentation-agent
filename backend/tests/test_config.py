import pytest

from app.config import Settings


def test_cors_origins_are_split_and_trimmed() -> None:
    s = Settings(_env_file=None, cors_origins=" http://a:3000 , http://b:3000,, ")

    assert s.cors_origin_list == ["http://a:3000", "http://b:3000"]


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-env")
    monkeypatch.setenv("WHISPER_DEVICE", "cuda")

    s = Settings(_env_file=None)

    assert s.deepseek_api_key is not None
    assert s.deepseek_api_key.get_secret_value() == "sk-from-env"
    assert s.whisper_device == "cuda"


def test_secret_keys_are_not_leaked_in_repr() -> None:
    s = Settings(_env_file=None, gemini_api_key="super-secret")

    assert "super-secret" not in repr(s)
