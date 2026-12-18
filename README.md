# Code Documentation Agent

Paste a public GitHub repository URL, then ask questions about its code in a chat, typed or by voice. Answers come from the repository's code and cite the file and line numbers they used. Every citation is checked before you see it, and clicking one opens those exact lines. The app is read-only: it never changes code.

## Running it

Requirements: [uv](https://docs.astral.sh/uv/), Node.js 24 (`mise install` sets it up from `mise.toml`) and `git`.

```bash
make install
cp backend/.env.example backend/.env           # add DEEPSEEK_API_KEY and GEMINI_API_KEY
cp frontend/.env.example frontend/.env.local
```

Then, in two terminals:

```bash
make dev-backend    # http://localhost:8000 (API docs at /docs)
make dev-frontend   # http://localhost:3000
```

**Keys:**
- `DEEPSEEK_API_KEY` is used for the chat model.
- `GEMINI_API_KEY` is used for embeddings (free tier) and as the chat fallback.
- With only a Gemini key, Gemini answers questions too.
- With `EMBEDDING_PROVIDER=local`, indexing needs no key at all. It runs fastembed on the CPU; the model downloads on first use.

Speech-to-text runs locally with faster-whisper. The `base.en` model (~145 MB) downloads on the first voice question.

### Checks

```bash
make check          # backend lint + tests, frontend lint + typecheck + tests + build (same as CI)
```

- **Backend (117 tests):** use a fake embedder, a local "cloner", a scripted chat model and a fake transcriber, so they make no network calls.
- **Frontend (41 tests):** cover URL parsing, progress logic, the SSE parser, the chat state reducer and citation rendering.

## How it works

```
Browser (Next.js) ──REST + server-sent events──► FastAPI
                                                   │
  index:  shallow clone ─► filter files ─► tree-sitter chunks ─► embeddings ─► Chroma + BM25
  ask:    LangGraph agent ⇄ read-only tools ─► answer ─► citation check ─► streamed to the UI
  voice:  recording ─► faster-whisper ─► text in the question box
```

1. **Indexing:**
   - `POST /api/repos` starts a background job: shallow-clone, skip binaries, lockfiles, vendored and minified files, split code into chunks along syntax boundaries, embed, and store.
   - Progress streams to the page over SSE (`/api/repos/{id}/events`).
2. **Asking:**
   - `POST /api/repos/{id}/chat` runs a LangGraph agent with four read-only tools: `search_code` (hybrid search), `read_file`, `grep` and `list_files`.
   - Every tool shows numbered lines and records which lines the agent saw.
   - The answer, tool steps and tokens stream back over SSE.
3. **Citations:**
   - The model cites `[path:L10-L24]`.
   - A citation is accepted only if the file and lines exist and the agent actually read them, in this turn or verified earlier in the thread.
   - Partly read ranges are narrowed; anything else is shown struck through with the reason.
4. **Voice:** the browser records with `MediaRecorder`, and `POST /api/transcribe` returns text. The text goes into the question box rather than being sent straight away, so you can fix a misheard word.

### API

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/repos` `{"url"}` | Start indexing (`202`), or return the existing record (`200`) |
| `GET` | `/api/repos`, `/api/repos/{id}` | List repositories, or get one's status |
| `GET` | `/api/repos/{id}/events` | SSE `progress` events until ready or failed |
| `GET` | `/api/repos/{id}/file?path=&start=&end=` | Lines from the indexed checkout, with a GitHub permalink |
| `DELETE` | `/api/repos/{id}` | Remove the checkout, vectors and record |
| `POST` | `/api/repos/{id}/chat` `{"message", "thread_id"?}` | SSE: `thread`, `tool_start`, `tool_end`, `token`, `answer`, `error` |
| `GET` | `/api/repos/{id}/threads/{thread_id}` | Conversation history with citations |
| `POST` | `/api/transcribe` (multipart `audio`) | `{"text"}` |

## Why each choice

| Area | Choice | Why |
|---|---|---|
| Chat LLM | DeepSeek `deepseek-flash`, falling back to Gemini Flash | Good at tool calling and reading code, and cheap: a whole multi-step answer costs a fraction of a cent, and repeated prompt prefixes are billed at cache rates. Thinking mode is off in the tool loop because it requires replaying reasoning on every step. LangChain's `with_fallbacks` switches to Gemini on errors. |
| Embeddings | Gemini `gemini-embedding-001`, 768 dimensions | Free tier, with a task type made for finding code from natural-language questions (`CODE_RETRIEVAL_QUERY`). The 768-dimension vectors are truncated from the full size and re-normalized. |
| Free-tier pacing | Token-sized batches and a sliding-window limiter | The free tier allows 30k embedding tokens per minute. A naive 100-chunk batch of TSX measured 37.6k tokens and could never succeed. Batches are now sized by estimated tokens, requests wait *before* hitting the quota (the progress bar says why), and a 429 splits the batch. Embeddings are cached by content hash, so re-indexing is free. |
| Vector store | Chroma (embedded) + BM25, merged with reciprocal rank fusion | No server to run. Embeddings miss exact identifiers like `parse_config`; BM25 over identifier-aware tokens (`camelCase` / `snake_case` split) catches them. RRF combines the two rankings without tuning score scales. |
| Chunking | Own walker over tree-sitter grammars | The language pack's built-in chunker packs by bytes and cut functions in half. This one groups whole definitions, splits big classes at their methods, keeps comments and decorators with their code, and records exact line ranges, scope and defined symbols. Unparseable files fall back to overlapping line windows. |
| Agent | Custom LangGraph `StateGraph` | Agent ⇄ tools → finalize, where finalize verifies citations. Tool rounds are capped, then the model must answer from what it read. Earlier turns are resent as plain question/answer pairs, without old tool output, which keeps the context small. The checkpointer is SQLite, so conversations survive restarts. |
| Citation verification | Checked against the lines the tools actually showed | The prompt asks for citations, and the code verifies them. A model can't cite lines it never read, and the UI marks anything unverifiable instead of hiding it. |
| Speech-to-text | faster-whisper, local, `base.en`, int8 on CPU | No key, no cost, and audio never leaves the machine. It works in every browser, unlike the Web Speech API. Set `WHISPER_DEVICE=cuda` for a GPU. |
| Frontend | Next.js 16, TypeScript, Tailwind 4, shadcn/ui | Streaming chat via `fetch` + an SSE parser (`EventSource` can't POST); Shiki for highlighting in the code viewer; the thread id in the URL so reloads and links restore a conversation. |
| Storage | SQLite + files under `backend/data/` | Zero setup for a single-machine app. |

### Read-only and safety

- Only `https://github.com/owner/repo[/tree/ref]` URLs are accepted.
- Clones are shallow, never prompt for credentials, time out, and check out symlinks as plain files.
- File access resolves paths inside the checkout and refuses `..`, absolute paths and `.git`.
- No tool can write anything.
- The system prompt treats repository content as data, not instructions.
- CORS is limited to the frontend's origin.

## What I'd improve

- **Background workers.** Indexing runs as an asyncio task in the API process. A queue (Arq or Celery) would survive restarts and allow more than one job at a time on a paid tier.
- **Retrieval quality.** Add a reranker over the fused candidates. Index a symbol graph (definitions, references, imports) so the agent can follow calls instead of searching for them. Build an eval set of questions with known answer lines to measure changes.
- **Large repositories.** There's a cap at 2,000 files and 500 KB per file, with code kept ahead of docs. Sparse or partial clones and incremental re-indexing by commit diff would handle monorepos.
- **Citations.** Validate citations while the answer streams, not only at the end. Let a click show the whole enclosing function rather than a fixed window.
- **Voice.** Stream audio for live partial transcripts. Use a larger Whisper model on GPU for accents and technical vocabulary.
- **Operations.** Add auth and per-user rate limits before exposing this publicly, plus Docker Compose for one-command setup, structured logs and tracing of agent steps.
- **UI.** Add dark mode, keyboard shortcuts for citations, and a file-tree browser beside the chat.
