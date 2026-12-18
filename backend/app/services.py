"""Long-lived objects shared by request handlers, created once per app in the lifespan hook."""

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.agent.llm import ChatModels, build_chat_models
from app.config import Settings
from app.db import Database
from app.ingestion.pipeline import Cloner, IndexingService
from app.ingestion.progress import ProgressBroker
from app.retrieval.embeddings import Embedder, create_embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.store import VectorStore
from app.speech.stt import Transcriber, create_transcriber


@dataclass
class Services:
    settings: Settings
    db: Database
    store: VectorStore
    retriever: HybridRetriever
    broker: ProgressBroker
    indexer: IndexingService
    embedder_factory: Callable[[], Embedder]
    chat_models_factory: Callable[[], ChatModels]
    checkpointer: BaseCheckpointSaver
    transcriber: Callable[[], Transcriber]


def build_services(
    settings: Settings,
    checkpointer: BaseCheckpointSaver,
    embedder_factory: Callable[[], Embedder] | None = None,
    cloner: Cloner | None = None,
    chat_models_factory: Callable[[], ChatModels] | None = None,
    transcriber: Transcriber | None = None,
) -> Services:
    db = Database(settings.data_dir / "app.db")
    store = VectorStore(settings.data_dir / "chroma")
    retriever = HybridRetriever(store)
    broker = ProgressBroker()
    embedder_factory = embedder_factory or (lambda: create_embedder(settings))
    extra = {"cloner": cloner} if cloner is not None else {}
    indexer = IndexingService(
        settings, db, store, retriever, broker, embedder_factory=embedder_factory, **extra
    )
    return Services(
        settings=settings,
        db=db,
        store=store,
        retriever=retriever,
        broker=broker,
        indexer=indexer,
        embedder_factory=embedder_factory,
        chat_models_factory=chat_models_factory or (lambda: build_chat_models(settings)),
        checkpointer=checkpointer,
        # One shared instance so the Whisper model loads once.
        transcriber=_once(lambda: transcriber or create_transcriber(settings)),
    )


def _once[T](factory: Callable[[], T]) -> Callable[[], T]:
    cache: list[T] = []

    def get() -> T:
        if not cache:
            cache.append(factory())
        return cache[0]

    return get


def get_services(request: Request) -> Services:
    return request.app.state.services
