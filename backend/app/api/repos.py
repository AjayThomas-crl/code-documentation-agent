"""Repository indexing endpoints."""

import asyncio
from collections.abc import AsyncIterable
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel

from app.db import RepoRecord, RepoStatus
from app.ingestion.filters import language_for
from app.ingestion.github import InvalidRepoUrlError, RepoRef, parse_github_url
from app.services import Services, get_services

router = APIRouter(prefix="/repos", tags=["repos"])

ServicesDep = Annotated[Services, Depends(get_services)]

KEEPALIVE_S = 15.0
MAX_SNIPPET_LINES = 500


class CreateRepoRequest(BaseModel):
    url: str


class RepoOut(BaseModel):
    id: str
    url: str
    owner: str
    name: str
    ref: str | None
    html_url: str
    commit_sha: str | None
    status: RepoStatus
    message: str
    processed: int
    total: int
    file_count: int
    chunk_count: int
    skipped: dict[str, int]
    error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, r: RepoRecord) -> "RepoOut":
        ref = RepoRef(owner=r.owner, name=r.name, ref=r.ref)
        return cls(html_url=ref.html_url, **r.model_dump(exclude={"embedder"}))


class FileSnippet(BaseModel):
    path: str
    language: str
    start_line: int
    end_line: int
    total_lines: int
    lines: list[str]
    github_url: str | None


def existing_repo(repo_id: str, services: ServicesDep) -> RepoRecord:
    """Dependency: the repo record, or 404. Runs before the handler, so it works for SSE too."""
    repo = services.db.get_repo(repo_id)
    if repo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found.")
    return repo


RepoDep = Annotated[RepoRecord, Depends(existing_repo)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_repo(
    body: CreateRepoRequest, services: ServicesDep, response: Response
) -> RepoOut:
    """Start indexing a public GitHub repository.

    If the same repository (and branch) is already indexed or being indexed, that record is
    returned with 200 instead of starting a new job. A previously failed job is retried.
    """
    try:
        ref = parse_github_url(body.url)
    except InvalidRepoUrlError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    existing = services.db.find_repo(ref.owner, ref.name, ref.ref)
    if existing is not None and existing.status != RepoStatus.FAILED:
        response.status_code = status.HTTP_200_OK
        return RepoOut.from_record(existing)

    if existing is not None:
        repo = services.db.update_repo(
            existing.id,
            status=RepoStatus.QUEUED,
            message="Waiting to start",
            error=None,
            processed=0,
            total=0,
        )
    else:
        repo = services.db.create_repo(
            url=ref.html_url, owner=ref.owner, name=ref.name, ref=ref.ref
        )
    services.indexer.start(repo)
    return RepoOut.from_record(repo)


@router.get("")
def list_repos(services: ServicesDep) -> list[RepoOut]:
    return [RepoOut.from_record(r) for r in services.db.list_repos()]


@router.get("/{repo_id}")
def get_repo(repo: RepoDep) -> RepoOut:
    return RepoOut.from_record(repo)


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repo(repo: RepoDep, services: ServicesDep) -> None:
    await services.indexer.delete(repo.id)


@router.get("/{repo_id}/events", response_class=EventSourceResponse)
async def repo_events(repo: RepoDep, services: ServicesDep) -> AsyncIterable[ServerSentEvent]:
    """Stream indexing progress as `progress` events until the job is ready or failed.

    The first event is the current state, so a client that connects late (or reconnects) is
    immediately up to date.
    """
    repo_id = repo.id
    queue = services.broker.subscribe(repo_id)
    try:
        # Read after subscribing so no update can slip between the snapshot and the stream.
        current = services.db.get_repo(repo_id)
        if current is None:
            return
        yield ServerSentEvent(data=RepoOut.from_record(current), event="progress")
        while not current.status.is_terminal:
            try:
                current = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_S)
            except TimeoutError:
                latest = services.db.get_repo(repo_id)
                if latest is None:
                    return
                if latest.status.is_terminal or not services.indexer.is_running(repo_id):
                    current = latest
                    yield ServerSentEvent(data=RepoOut.from_record(current), event="progress")
                else:
                    yield ServerSentEvent(comment="keepalive")
                continue
            yield ServerSentEvent(data=RepoOut.from_record(current), event="progress")
    finally:
        services.broker.unsubscribe(repo_id, queue)


def resolve_repo_path(root: Path, rel_path: str) -> Path:
    """Resolve a repo-relative path, refusing anything that escapes the repository root."""
    if not rel_path or "\x00" in rel_path or rel_path.startswith(("/", "\\")):
        raise ValueError("invalid path")
    root = root.resolve()
    candidate = (root / rel_path).resolve()
    if not candidate.is_relative_to(root) or candidate == root:
        raise ValueError("path escapes the repository")
    if any(part == ".git" for part in candidate.relative_to(root).parts):
        raise ValueError("invalid path")
    return candidate


@router.get("/{repo_id}/file")
def get_file(
    repo: RepoDep,
    services: ServicesDep,
    path: Annotated[str, Query(min_length=1, max_length=1000)],
    start: Annotated[int, Query(ge=1)] = 1,
    end: Annotated[int | None, Query(ge=1)] = None,
) -> FileSnippet:
    """Return lines `start`..`end` (1-based, inclusive) of a file from the indexed checkout."""
    root = services.indexer.repo_dir(repo.id)
    try:
        file_path = resolve_repo_path(root, path)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid file path.") from exc
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found in this repository.")

    lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    if start > max(total, 1):
        raise HTTPException(
            status.HTTP_416_RANGE_NOT_SATISFIABLE, "Start line is past the end of the file."
        )
    last = min(end or total, total, start + MAX_SNIPPET_LINES - 1)
    if last < start and total > 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "End line is before start line.")

    rel = file_path.relative_to(root.resolve()).as_posix()
    ref = RepoRef(owner=repo.owner, name=repo.name, ref=repo.ref)
    return FileSnippet(
        path=rel,
        language=language_for(rel),
        start_line=start,
        end_line=last,
        total_lines=total,
        lines=lines[start - 1 : last],
        github_url=ref.blob_url(repo.commit_sha, rel, start, last) if repo.commit_sha else None,
    )
