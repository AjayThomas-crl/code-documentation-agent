"""Chat with the agent about an indexed repository, streamed over server-sent events."""

import logging
import uuid
from collections.abc import AsyncIterable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field

from app.agent.context import RepoContext
from app.agent.graph import build_agent_graph
from app.agent.llm import ChatModels, LLMUnavailableError
from app.agent.tools import build_tools
from app.api.repos import RepoDep
from app.db import RepoRecord, RepoStatus
from app.retrieval.embeddings import Embedder, EmbeddingError
from app.services import Services, get_services

log = logging.getLogger(__name__)

router = APIRouter(prefix="/repos/{repo_id}", tags=["chat"])
ServicesDep = Annotated[Services, Depends(get_services)]

THREAD_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, pattern=THREAD_ID_PATTERN)


class ThreadMessage(BaseModel):
    role: str
    content: str
    citations: list[dict[str, Any]] = []
    rejected_citations: list[dict[str, Any]] = []


class ThreadOut(BaseModel):
    thread_id: str
    messages: list[ThreadMessage]


def _graph_config(repo_id: str, thread_id: str, max_rounds: int) -> dict:
    # Threads are namespaced by repo so one repo's thread id can't read another's history.
    return {
        "configurable": {"thread_id": f"{repo_id}:{thread_id}"},
        # Each round is agent + tools; leave room for the final answer and finalize.
        "recursion_limit": max_rounds * 2 + 6,
    }


def _query_embedder(services: Services, repo: RepoRecord) -> Embedder | None:
    """The embedder for search queries, if it matches the one the repo was indexed with."""
    try:
        embedder = services.embedder_factory()
    except EmbeddingError:
        return None
    return embedder if embedder.name == repo.embedder else None


async def _previously_verified(services: Services, config: dict) -> list[tuple[str, int, int]]:
    saved = await services.checkpointer.aget_tuple(config)
    if saved is None:
        return []
    ranges = []
    for m in saved.checkpoint["channel_values"].get("messages", []):
        if isinstance(m, AIMessage):
            for c in m.additional_kwargs.get("citations", []):
                ranges.append((c["path"], c["start_line"], c["end_line"]))
    return ranges


def ready_repo(repo: RepoDep) -> RepoRecord:
    if repo.status != RepoStatus.READY:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This repository isn't ready yet. Wait for indexing to finish.",
        )
    return repo


def chat_models(services: ServicesDep) -> ChatModels:
    try:
        return services.chat_models_factory()
    except LLMUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def _summarize_tool_result(message: ToolMessage) -> str:
    text = message.text
    first = text.splitlines()[0] if text else ""
    if message.name == "search_code":
        return f"{text.count('### ')} code sections" if "### " in text else first[:120]
    if message.name == "grep":
        n = sum(1 for line in text.splitlines() if ":" in line and not line.startswith("("))
        return f"{n} matching lines" if not text.startswith("No lines") else first[:120]
    return first[:120]


@router.post("/chat", response_class=EventSourceResponse)
async def chat(
    body: ChatRequest,
    repo: Annotated[RepoRecord, Depends(ready_repo)],
    models: Annotated[ChatModels, Depends(chat_models)],
    services: ServicesDep,
) -> AsyncIterable[ServerSentEvent]:
    """Ask a question. Streams these events:

    - `thread` {thread_id}: first event; send thread_id back to continue the conversation
    - `tool_start` {id, name, args}: the agent called a tool
    - `tool_end` {id, name, summary}: the tool finished
    - `token` {text}: a piece of the model's text as it is generated
    - `answer` {content, citations, rejected_citations}: the final answer with verified citations
    - `error` {message}: something went wrong; the stream ends
    """
    settings = services.settings
    thread_id = body.thread_id or uuid.uuid4().hex
    ctx = RepoContext(
        repo=repo,
        root=services.indexer.repo_dir(repo.id),
        retriever=services.retriever,
        embedder=_query_embedder(services, repo),
    )
    config = _graph_config(repo.id, thread_id, settings.agent_max_tool_rounds)
    # Lines cited and verified earlier in this thread stay citable in follow-ups.
    for path, start, end in await _previously_verified(services, config):
        ctx.seen.add(path, start, end)
    tools = build_tools(ctx)
    graph = build_agent_graph(
        ctx,
        tools,
        llm_with_tools=models.with_tools(tools),
        llm_plain=models.plain(),
        max_rounds=settings.agent_max_tool_rounds,
        checkpointer=services.checkpointer,
    )

    yield ServerSentEvent(data={"thread_id": thread_id}, event="thread")
    try:
        async for mode, chunk in graph.astream(
            {"messages": [HumanMessage(content=body.message)]},
            config,
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                message, meta = chunk
                if (
                    meta.get("langgraph_node") == "agent"
                    # Streaming models send AIMessageChunks; others send one whole AIMessage.
                    and isinstance(message, AIMessage)
                    and message.text
                ):
                    yield ServerSentEvent(data={"text": message.text}, event="token")
                continue

            for node, update in chunk.items():
                messages = (update or {}).get("messages", [])
                if node == "agent":
                    last = messages[-1] if messages else None
                    if isinstance(last, AIMessage):
                        for call in last.tool_calls:
                            yield ServerSentEvent(
                                data={"id": call["id"], "name": call["name"], "args": call["args"]},
                                event="tool_start",
                            )
                elif node == "tools":
                    for m in messages:
                        if isinstance(m, ToolMessage):
                            yield ServerSentEvent(
                                data={
                                    "id": m.tool_call_id,
                                    "name": m.name,
                                    "summary": _summarize_tool_result(m),
                                },
                                event="tool_end",
                            )
                elif node == "finalize" and messages:
                    final = messages[-1]
                    yield ServerSentEvent(
                        data={
                            "content": final.text,
                            "citations": final.additional_kwargs.get("citations", []),
                            "rejected_citations": final.additional_kwargs.get(
                                "rejected_citations", []
                            ),
                        },
                        event="answer",
                    )
    except Exception:
        log.exception("chat failed for repo %s thread %s", repo.id, thread_id)
        yield ServerSentEvent(
            data={"message": "The assistant failed to answer. Please try again."}, event="error"
        )


@router.get("/threads/{thread_id}")
async def get_thread(
    repo: RepoDep,
    services: ServicesDep,
    thread_id: Annotated[str, Path(pattern=THREAD_ID_PATTERN)],
) -> ThreadOut:
    """The conversation so far: questions and final answers (tool steps are omitted)."""
    saved = await services.checkpointer.aget_tuple(
        {"configurable": {"thread_id": f"{repo.id}:{thread_id}"}}
    )
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    out: list[ThreadMessage] = []
    for m in saved.checkpoint["channel_values"].get("messages", []):
        if isinstance(m, HumanMessage):
            out.append(ThreadMessage(role="user", content=m.text))
        elif isinstance(m, AIMessage) and not m.tool_calls:
            out.append(
                ThreadMessage(
                    role="assistant",
                    content=m.text,
                    citations=m.additional_kwargs.get("citations", []),
                    rejected_citations=m.additional_kwargs.get("rejected_citations", []),
                )
            )
    return ThreadOut(thread_id=thread_id, messages=out)
