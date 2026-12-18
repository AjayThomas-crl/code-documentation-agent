from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.main import create_app


def test_health_reports_ok_without_keys(client: TestClient) -> None:
    res = client.get("/api/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["providers"] == {"deepseek": False, "gemini": False}


def test_health_reports_configured_providers(settings: Settings) -> None:
    configured = settings.model_copy(update={"deepseek_api_key": SecretStr("sk-test")})
    app = create_app(configured)
    app.dependency_overrides[get_settings] = lambda: configured

    with TestClient(app) as c:
        body = c.get("/api/health").json()

    assert body["providers"] == {"deepseek": True, "gemini": False}


def test_startup_creates_data_dir(client: TestClient, settings: Settings) -> None:
    assert settings.data_dir.is_dir()


def test_cors_allows_frontend_origin(client: TestClient) -> None:
    res = client.get("/api/health", headers={"Origin": "http://localhost:3000"})

    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    res = client.get("/api/health", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in res.headers
