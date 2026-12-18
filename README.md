# Code Documentation Agent

Paste a public GitHub repository URL, then ask questions about its code in a chat, typed or by voice. Answers come from the repository's code and cite the file and line numbers they used. The app is read-only: it never changes code.

> **Status:** Phase 0 (scaffolding). Indexing, chat and voice arrive in later phases. The full README (design choices, trade-offs, what I'd improve) comes in Phase 6.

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

## Checks

```bash
make check          # backend lint + tests, frontend lint + typecheck + build (same as CI)
```
