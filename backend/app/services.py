"""Long-lived objects shared by request handlers, created once per app in the lifespan hook."""

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request

from app.config import Settings
from app.db import Database
from app.ingestion.pipeline import Cloner, IndexingService
from app.ingestion.progress import ProgressBroker
from app.retrieval.embeddings import Embedder, create_embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.store import VectorStore


@dataclass
class Services:
    settings: Settings
    db: Database
    store: VectorStore
    retriever: HybridRetriever
    broker: ProgressBroker
    indexer: IndexingService


def build_services(
    settings: Settings,
    embedder_factory: Callable[[], Embedder] | None = None,
    cloner: Cloner | None = None,
) -> Services:
    db = Database(settings.data_dir / "app.db")
    store = VectorStore(settings.data_dir / "chroma")
    retriever = HybridRetriever(store)
    broker = ProgressBroker()
    extra = {"cloner": cloner} if cloner is not None else {}
    indexer = IndexingService(
        settings,
        db,
        store,
        retriever,
        broker,
        embedder_factory=embedder_factory or (lambda: create_embedder(settings)),
        **extra,
    )
    return Services(settings, db, store, retriever, broker, indexer)


def get_services(request: Request) -> Services:
    return request.app.state.services
