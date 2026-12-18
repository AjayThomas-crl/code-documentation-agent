import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app import __version__
from app.agent.llm import ChatModels
from app.api import chat, health, repos, transcribe
from app.config import Settings, get_settings
from app.ingestion.pipeline import Cloner
from app.retrieval.embeddings import Embedder
from app.services import build_services
from app.speech.stt import Transcriber

log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    embedder_factory: Callable[[], Embedder] | None = None,
    cloner: Cloner | None = None,
    chat_models_factory: Callable[[], ChatModels] | None = None,
    transcriber: Transcriber | None = None,
) -> FastAPI:
    """Build the app. Tests inject fake embedder, cloner and chat models: no network calls."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        async with AsyncSqliteSaver.from_conn_string(
            str(settings.data_dir / "conversations.db")
        ) as checkpointer:
            services = build_services(
                settings,
                checkpointer,
                embedder_factory=embedder_factory,
                cloner=cloner,
                chat_models_factory=chat_models_factory,
                transcriber=transcriber,
            )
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
    app.include_router(chat.router, prefix="/api")
    app.include_router(transcribe.router, prefix="/api")
    return app


app = create_app()
