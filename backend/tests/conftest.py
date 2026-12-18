from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from tests.fakes import FakeEmbedder, make_local_cloner, make_sample_repo


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # _env_file=None keeps a developer's local backend/.env out of the tests.
    return Settings(_env_file=None, environment="test", data_dir=tmp_path / "data")


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    return make_sample_repo(tmp_path / "sample")


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def client(settings: Settings, sample_repo: Path, embedder: FakeEmbedder) -> Iterator[TestClient]:
    app = create_app(
        settings, embedder_factory=lambda: embedder, cloner=make_local_cloner(sample_repo)
    )
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as c:
        yield c
