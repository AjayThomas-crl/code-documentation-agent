"""The agent end to end through the API, with a scripted chat model (no LLM calls)."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.config import Settings
from app.ingestion.github import CloneError
from app.main import create_app
from tests.fakes import FakeEmbedder, make_local_cloner, scripted_models, tool_call
from tests.test_repos_api import URL, wait_for_terminal

ANSWER = (
    "Passwords are checked by hashing them with SHA-256 and comparing the digests "
    "[src/auth.py:L21-L22]. Tokens come from issue_token [src/auth.py:L12-L15]. "
    "See also [nope.py:L1]."
)


@contextmanager
def chat_client(settings: Settings, sample_repo: Path, models) -> Iterator[TestClient]:
    app = create_app(
        settings,
        embedder_factory=FakeEmbedder,
        cloner=make_local_cloner(sample_repo),
        chat_models_factory=lambda: models,
    )
    with TestClient(app) as client:
        yield client


def index(client: TestClient) -> str:
    repo = client.post("/api/repos", json={"url": URL}).json()
    assert wait_for_terminal(client, repo["id"])["status"] == "ready"
    return repo["id"]


def ask(client: TestClient, repo_id: str, message: str, thread_id: str | None = None):
    body = {"message": message} | ({"thread_id": thread_id} if thread_id else {})
    events: list[tuple[str, dict]] = []
    with client.stream("POST", f"/api/repos/{repo_id}/chat", json=body) as res:
        assert res.status_code == 200, res.read()
        name = None
        for line in res.iter_lines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and name:
                events.append((name, json.loads(line.split(":", 1)[1])))
    return events


def test_answer_streams_tools_and_verified_citations(settings, sample_repo) -> None:
    models, model = scripted_models(
        tool_call("read_file", path="src/auth.py", start_line=21, end_line=22),
        AIMessage(content=ANSWER),
    )
    with chat_client(settings, sample_repo, models) as client:
        repo_id = index(client)
        events = ask(client, repo_id, "How are passwords checked?")

    names = [n for n, _ in events]
    assert names[0] == "thread"
    assert names.index("tool_start") < names.index("tool_end") < names.index("answer")
    assert names[-1] == "answer"
    assert "token" in names

    tool_start = dict(events)["tool_start"]
    assert tool_start["name"] == "read_file"
    assert tool_start["args"] == {"path": "src/auth.py", "start_line": 21, "end_line": 22}
    assert dict(events)["tool_end"]["summary"].startswith("### src/auth.py (lines 21-22")

    answer = dict(events)["answer"]
    assert answer["content"] == ANSWER
    assert [c["marker"] for c in answer["citations"]] == ["[src/auth.py:L21-L22]"]
    assert answer["citations"][0]["status"] == "verified"
    assert {r["marker"] for r in answer["rejected_citations"]} == {
        "[src/auth.py:L12-L15]",  # exists, but the agent never read it this turn
        "[nope.py:L1]",
    }

    first_call = model.calls[0]
    assert first_call["tools"] is True
    assert isinstance(first_call["messages"][0], SystemMessage)
    assert "acme/sample" in first_call["messages"][0].content


def test_tool_budget_forces_a_final_answer(settings, sample_repo) -> None:
    settings = settings.model_copy(update={"agent_max_tool_rounds": 2})
    models, model = scripted_models(
        tool_call("list_files", "c1"),
        tool_call("grep", "c2", pattern="token"),
        AIMessage(content="Tokens are issued in [src/auth.py:L12]."),
    )
    with chat_client(settings, sample_repo, models) as client:
        events = ask(client, index(client), "Where are tokens issued?")

    assert [c["tools"] for c in model.calls] == [True, True, False]
    assert "used all your tool calls" in model.calls[-1]["messages"][0].content
    answer = dict(events)["answer"]
    assert answer["citations"][0]["marker"] == "[src/auth.py:L12]"  # grep showed line 12


def test_follow_up_keeps_history_but_not_old_tool_output(settings, sample_repo) -> None:
    models, model = scripted_models(
        tool_call("read_file", path="src/auth.py", start_line=21, end_line=22),
        AIMessage(content=ANSWER),
        AIMessage(content="It uses SHA-256, as described above."),
    )
    with chat_client(settings, sample_repo, models) as client:
        repo_id = index(client)
        first = ask(client, repo_id, "How are passwords checked?")
        thread_id = dict(first)["thread"]["thread_id"]
        second = ask(client, repo_id, "Which hash function?", thread_id=thread_id)

        history = client.get(f"/api/repos/{repo_id}/threads/{thread_id}").json()

    assert dict(second)["thread"]["thread_id"] == thread_id
    sent = model.calls[-1]["messages"]
    assert [type(m) for m in sent] == [SystemMessage, HumanMessage, AIMessage, HumanMessage]
    assert not any(isinstance(m, ToolMessage) for m in sent)
    assert sent[2].content == ANSWER

    assert [(m["role"], m["content"]) for m in history["messages"]] == [
        ("user", "How are passwords checked?"),
        ("assistant", ANSWER),
        ("user", "Which hash function?"),
        ("assistant", "It uses SHA-256, as described above."),
    ]
    assert history["messages"][1]["citations"][0]["marker"] == "[src/auth.py:L21-L22]"


def test_threads_are_scoped_to_their_repo(settings, sample_repo) -> None:
    models, _ = scripted_models(AIMessage(content="Hello."))
    with chat_client(settings, sample_repo, models) as client:
        repo_id = index(client)
        thread_id = dict(ask(client, repo_id, "hi"))["thread"]["thread_id"]
        other = client.post("/api/repos", json={"url": URL + "/tree/dev"}).json()
        wait_for_terminal(client, other["id"])

        assert client.get(f"/api/repos/{repo_id}/threads/{thread_id}").status_code == 200
        assert client.get(f"/api/repos/{other['id']}/threads/{thread_id}").status_code == 404
        assert client.get(f"/api/repos/{repo_id}/threads/bad!id").status_code == 422


def test_model_failure_becomes_an_error_event(settings, sample_repo) -> None:
    models, _ = scripted_models(RuntimeError("provider exploded"))
    with chat_client(settings, sample_repo, models) as client:
        events = ask(client, index(client), "anything")

    assert [n for n, _ in events] == ["thread", "error"]
    assert "provider exploded" not in json.dumps(events)  # internals aren't leaked


def test_chat_requires_a_ready_repo(settings, sample_repo) -> None:
    async def failing(repo, dest, timeout_s):
        raise CloneError("Repository not found.")

    models, _ = scripted_models()
    app = create_app(
        settings,
        embedder_factory=FakeEmbedder,
        cloner=failing,
        chat_models_factory=lambda: models,
    )
    with TestClient(app) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        wait_for_terminal(client, repo["id"])

        res = client.post(f"/api/repos/{repo['id']}/chat", json={"message": "hi"})
        assert res.status_code == 409
        assert client.post("/api/repos/nope/chat", json={"message": "hi"}).status_code == 404


def test_chat_without_llm_keys_is_503(settings, sample_repo) -> None:
    app = create_app(settings, embedder_factory=FakeEmbedder, cloner=make_local_cloner(sample_repo))
    with TestClient(app) as client:
        repo_id = index(client)
        res = client.post(f"/api/repos/{repo_id}/chat", json={"message": "hi"})

    assert res.status_code == 503
    assert "DEEPSEEK_API_KEY" in res.json()["detail"]


def test_chat_validates_input(settings, sample_repo) -> None:
    models, _ = scripted_models()
    with chat_client(settings, sample_repo, models) as client:
        repo_id = index(client)
        assert client.post(f"/api/repos/{repo_id}/chat", json={"message": ""}).status_code == 422
        res = client.post(
            f"/api/repos/{repo_id}/chat", json={"message": "hi", "thread_id": "../../x"}
        )
        assert res.status_code == 422


def test_follow_up_can_recite_previously_verified_lines(settings, sample_repo) -> None:
    models, _ = scripted_models(
        tool_call("read_file", path="src/auth.py", start_line=21, end_line=22),
        AIMessage(content=ANSWER),
        # No tool calls this turn: re-cites what was verified before, plus something never read.
        AIMessage(content="As shown [src/auth.py:L21-L22]; tokens [src/auth.py:L12-L15]."),
    )
    with chat_client(settings, sample_repo, models) as client:
        repo_id = index(client)
        thread_id = dict(ask(client, repo_id, "How are passwords checked?"))["thread"]["thread_id"]
        answer = dict(ask(client, repo_id, "Remind me?", thread_id=thread_id))["answer"]

    assert [c["marker"] for c in answer["citations"]] == ["[src/auth.py:L21-L22]"]
    assert [r["marker"] for r in answer["rejected_citations"]] == ["[src/auth.py:L12-L15]"]
