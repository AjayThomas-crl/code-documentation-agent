"""The question-answering agent as a LangGraph graph.

    START -> agent -> (tool calls?) -> tools -> agent -> ... -> finalize -> END

- agent: the LLM with the read-only tools bound. After `max_rounds` rounds of tool calls it is
  called without tools and told to answer with what it has.
- tools: runs the requested tools (they record which lines they showed).
- finalize: verifies the answer's citations and stores them on the answer message.

The graph is built per request because the tools close over that request's RepoContext. The
checkpointer is shared, so a thread's history survives across requests and restarts.
"""

from typing import Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from app.agent.citations import normalize_citations, verify_citations
from app.agent.context import RepoContext
from app.agent.prompts import system_prompt


def current_turn_start(messages: list[AnyMessage]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return i
    return 0


def tool_rounds(messages: list[AnyMessage]) -> int:
    """Tool-calling rounds so far in the current turn."""
    turn = messages[current_turn_start(messages) :]
    return sum(1 for m in turn if isinstance(m, AIMessage) and m.tool_calls)


def llm_history(messages: list[AnyMessage]) -> list[AnyMessage]:
    """What the LLM sees: earlier turns as plain question/answer pairs, the current turn in full.

    Earlier turns' tool calls and results are dropped. They are large, and citations can only
    point at code read in the current turn anyway.
    """
    start = current_turn_start(messages)
    history: list[AnyMessage] = []
    for m in messages[:start]:
        if isinstance(m, HumanMessage):
            history.append(HumanMessage(content=m.content))
        elif isinstance(m, AIMessage) and not m.tool_calls and m.content:
            history.append(AIMessage(content=m.content))
    return history + list(messages[start:])


def build_agent_graph(
    ctx: RepoContext,
    tools: list[BaseTool],
    llm_with_tools: Runnable,
    llm_plain: Runnable,
    max_rounds: int,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    slug = ctx.ref.slug
    commit = ctx.repo.commit_sha

    async def agent(state: MessagesState) -> dict:
        messages = state["messages"]
        final = tool_rounds(messages) >= max_rounds
        system = SystemMessage(content=system_prompt(slug, commit, max_rounds, final=final))
        model = llm_plain if final else llm_with_tools
        response = await model.ainvoke([system, *llm_history(messages)])
        return {"messages": [response]}

    def route(state: MessagesState) -> Literal["tools", "finalize"]:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else "finalize"

    def finalize(state: MessagesState) -> dict:
        answer = state["messages"][-1]
        text = normalize_citations(
            answer.text if isinstance(answer, AIMessage) else str(answer.content)
        )
        citations, rejected = verify_citations(text, ctx)
        return {
            "messages": [
                AIMessage(
                    id=answer.id,  # replaces the answer in state (add_messages merges by id)
                    content=text,
                    additional_kwargs={
                        "citations": [c.model_dump() for c in citations],
                        "rejected_citations": [r.model_dump() for r in rejected],
                    },
                    response_metadata=getattr(answer, "response_metadata", {}),
                )
            ]
        }

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(tools))
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route, ["tools", "finalize"])
    builder.add_edge("tools", "agent")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)
