import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import health, repos
from app.config import Settings, get_settings
from app.ingestion.pipeline import Cloner
from app.retrieval.embeddings import Embedder
from app.services import build_services

log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    embedder_factory: Callable[[], Embedder] | None = None,
    cloner: Cloner | None = None,
) -> FastAPI:
    """Build the app. Tests inject a fake embedder and cloner so nothing touches the network."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        services = build_services(settings, embedder_factory=embedder_factory, cloner=cloner)
        interrupted = services.db.fail_interrupted_jobs()
        if interrupted:
            log.warning("marked %d interrupted indexing job(s) as failed", interrupted)
        app.state.services = services
        try:
            yield
        finally:
            await services.indexer.shutdown()

    app = FastAPI(title="Code Documentation Agent", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(repos.router, prefix="/api")
    return app


app = create_app()
