from pathlib import Path

import pytest

from app.db import Database, RepoStatus


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "app.db")


def test_create_get_update(db: Database) -> None:
    repo = db.create_repo(url="https://github.com/o/r", owner="o", name="r", ref=None)

    assert repo.status == RepoStatus.QUEUED
    updated = db.update_repo(repo.id, status=RepoStatus.SCANNING, skipped={"binary": 2})

    assert updated.status == RepoStatus.SCANNING
    assert updated.skipped == {"binary": 2}
    assert updated.updated_at >= repo.updated_at
    assert db.get_repo("missing") is None


def test_update_rejects_unknown_fields(db: Database) -> None:
    repo = db.create_repo(url="u", owner="o", name="r", ref=None)

    with pytest.raises(ValueError):
        db.update_repo(repo.id, owner="someone-else")


def test_find_is_case_insensitive_and_ref_aware(db: Database) -> None:
    main = db.create_repo(url="u", owner="Owner", name="Repo", ref=None)
    dev = db.create_repo(url="u", owner="owner", name="repo", ref="dev")

    assert db.find_repo("owner", "repo", None).id == main.id
    assert db.find_repo("OWNER", "REPO", "dev").id == dev.id
    assert db.find_repo("owner", "repo", "other") is None


def test_interrupted_jobs_are_failed_on_startup(db: Database) -> None:
    running = db.create_repo(url="u", owner="o", name="a", ref=None)
    db.update_repo(running.id, status=RepoStatus.EMBEDDING)
    done = db.create_repo(url="u", owner="o", name="b", ref=None)
    db.update_repo(done.id, status=RepoStatus.READY)

    assert db.fail_interrupted_jobs() == 1
    assert db.get_repo(running.id).status == RepoStatus.FAILED
    assert "restart" in db.get_repo(running.id).error
    assert db.get_repo(done.id).status == RepoStatus.READY


def test_embedding_cache_round_trip(db: Database) -> None:
    db.cache_vectors("emb-a", {"h1": [0.5, -0.25], "h2": [1.0, 0.0]})

    found = db.cached_vectors("emb-a", ["h1", "h2", "h3"])

    assert found == {"h1": [0.5, -0.25], "h2": [1.0, 0.0]}
    assert db.cached_vectors("emb-b", ["h1"]) == {}
