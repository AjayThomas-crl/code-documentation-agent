# Code Documentation Agent

Paste a public GitHub repository URL, then ask questions about its code in a chat, typed or by voice. Answers come from the repository's code and cite the file and line numbers they used. The app is read-only: it never changes code.

> **Status:** Phase 4 (chat UI). Index a repository and ask questions about it in the web app, with streamed answers and clickable citations that open the cited lines. Voice input arrives in Phase 5. The full README (design choices, trade-offs, what I'd improve) comes in Phase 6.

## Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, managed with `uv` |
| Agent | LangChain + LangGraph |
| Chat LLM | DeepSeek `deepseek-flash`, with Gemini Flash as fallback |
| Embeddings | Gemini `gemini-embedding-001` (free tier), with local fastembed as fallback |
| Vector store | Chroma (embedded) + BM25 hybrid search |
| Speech-to-text | faster-whisper, running locally |
| Frontend | Next.js 16 (App Router), TypeScript, Tailwind CSS 4, shadcn/ui |

## Layout

```
backend/    FastAPI app (app/), tests (tests/)
frontend/   Next.js app (src/)
```

## Running locally

Requirements: [uv](https://docs.astral.sh/uv/) and Node.js 24 (`mise install` sets this up from `mise.toml`).

```bash
make install
cp backend/.env.example backend/.env           # add DEEPSEEK_API_KEY and GEMINI_API_KEY
cp frontend/.env.example frontend/.env.local
```

Then, in two terminals:

```bash
make dev-backend    # http://localhost:8000  (API docs at /docs)
make dev-frontend   # http://localhost:3000
```

## API (so far)

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/repos` `{"url": "https://github.com/owner/repo"}` | Start indexing. `202` for a new job; `200` with the existing record if that repo/branch is already indexed or indexing. |
| `GET` | `/api/repos` | All indexed repositories, newest first. |
| `GET` | `/api/repos/{id}` | Status, commit, file and chunk counts, skipped-file reasons, error. |
| `GET` | `/api/repos/{id}/events` | Server-sent `progress` events: `queued → cloning → scanning → chunking → embedding → ready / failed`. |
| `GET` | `/api/repos/{id}/file?path=&start=&end=` | Lines from a file in the indexed checkout, with a GitHub permalink. |
| `DELETE` | `/api/repos/{id}` | Remove the checkout, vectors and record. |
| `POST` | `/api/repos/{id}/chat` `{"message": "...", "thread_id": "optional"}` | Ask a question. Server-sent events: `thread`, `tool_start`, `tool_end`, `token`, `answer` (with verified and rejected citations), `error`. |
| `GET` | `/api/repos/{id}/threads/{thread_id}` | The conversation so far, with each answer's citations. |

Try it:

```bash
curl -X POST localhost:8000/api/repos -H 'content-type: application/json' \
  -d '{"url": "https://github.com/pallets/itsdangerous"}'
curl -N localhost:8000/api/repos/<id>/events
curl -N localhost:8000/api/repos/<id>/chat -H 'content-type: application/json' \
  -d '{"message": "How does TimestampSigner decide a signature has expired?"}'
```

Answers cite code as `[path/to/file.py:L10-L24]`. Every citation is checked before it reaches you: the file and lines must exist and the agent must have actually read those lines (in this turn, or cited them earlier in the thread). Ranges it only partly read are narrowed; anything else is reported as rejected.

## Checks

```bash
make check          # backend lint + tests, frontend lint + typecheck + tests + build (same as CI)
```
