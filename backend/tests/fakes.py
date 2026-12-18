"""Test doubles: a deterministic embedder, a local 'cloner' and a small sample repository."""

import asyncio
import hashlib
import math
import shutil
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agent.llm import ChatModels
from app.ingestion.github import RepoRef
from app.retrieval.keyword import tokenize

DIM = 64
FAKE_SHA = "0123456789abcdef0123456789abcdef01234567"


class FakeEmbedder:
    """Hashed bag-of-words vectors: texts sharing identifiers end up close together."""

    name = "fake:bow:64"
    limits = None  # no quota: no pacing

    def __init__(self) -> None:
        self.document_calls = 0

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        for tok in tokenize(text):
            vec[int(hashlib.md5(tok.encode()).hexdigest(), 16) % DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_calls += 1
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


AUTH_PY = '''"""Authentication helpers."""

import hashlib


class TokenStore:
    """Keeps issued session tokens in memory."""

    def __init__(self):
        self._tokens = {}

    def issue_token(self, user_id):
        token = hashlib.sha256(str(user_id).encode()).hexdigest()
        self._tokens[token] = user_id
        return token

    def revoke_token(self, token):
        self._tokens.pop(token, None)


def verify_password(password, password_hash):
    return hashlib.sha256(password.encode()).hexdigest() == password_hash
'''

CLIENT_TS = """export interface HttpClientOptions {
  baseUrl: string;
  timeoutMs?: number;
}

export class HttpClient {
  constructor(private readonly options: HttpClientOptions) {}

  async getJson<T>(path: string): Promise<T> {
    const res = await fetch(`${this.options.baseUrl}${path}`);
    if (!res.ok) throw new Error(`Request failed: ${res.status}`);
    return (await res.json()) as T;
  }
}
"""

README_MD = """# Sample project

This project issues session tokens and verifies passwords.

## Usage

Call `issue_token` with a user id.
"""


def make_sample_repo(root: Path) -> Path:
    """Write a small repo with code, docs and files the scanner must skip."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "auth.py").write_text(AUTH_PY)
    (root / "src" / "client.ts").write_text(CLIENT_TS)
    (root / "README.md").write_text(README_MD)
    (root / "Makefile").write_text("test:\n\tpytest\n")
    # Things that must be skipped:
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("module.exports = 1;\n")
    (root / "package-lock.json").write_text("{}\n")
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (root / "blob.raw").write_bytes(b"abc\x00def")  # null byte, unknown extension
    (root / "bundle.js").write_text("var a=1;" * 400 + "\n")  # one 3200-char line: minified
    (root / "empty.py").write_text("")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    return root


def make_local_cloner(source: Path, sha: str = FAKE_SHA):
    """A cloner with the same signature as shallow_clone that copies `source` instead."""

    def copy(dest: Path) -> None:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest)

    async def clone(repo: RepoRef, dest: Path, timeout_s: float) -> str:
        await asyncio.to_thread(copy, dest)
        return sha

    return clone


class ScriptedChatModel(BaseChatModel):
    """Plays back scripted replies and records every call (whether tools were bound, messages).

    Each script step is an AIMessage, a callable taking the messages and returning one, or an
    exception to raise. `bind_tools` returns a copy that shares the script and the call log.
    """

    script: list[Any]
    calls: list[dict[str, Any]]
    tools_bound: bool = False

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):  # type: ignore[override]
        return self.model_copy(update={"tools_bound": True})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.calls.append({"tools": self.tools_bound, "messages": list(messages)})
        if not self.script:
            raise AssertionError("scripted model ran out of replies")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        reply = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy())])


def scripted_models(*steps: Any) -> tuple[ChatModels, ScriptedChatModel]:
    model = ScriptedChatModel(script=list(steps), calls=[])
    return ChatModels(primary=model), model


def tool_call(name: str, call_id: str = "call_1", **args: Any) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])
