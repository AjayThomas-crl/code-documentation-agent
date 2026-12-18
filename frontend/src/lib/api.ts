export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

export type RepoStatus =
  | "queued"
  | "cloning"
  | "scanning"
  | "chunking"
  | "embedding"
  | "ready"
  | "failed";

export type Repo = {
  id: string;
  url: string;
  owner: string;
  name: string;
  ref: string | null;
  html_url: string;
  commit_sha: string | null;
  status: RepoStatus;
  message: string;
  processed: number;
  total: number;
  file_count: number;
  chunk_count: number;
  skipped: Record<string, number>;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, `Can't reach the API at ${API_URL}. Start the backend with make dev-backend.`);
  }
  if (!res.ok) {
    let detail = res.statusText || `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // Not JSON; keep the status text.
    }
    throw new ApiError(res.status, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export function listRepos(signal?: AbortSignal): Promise<Repo[]> {
  return request<Repo[]>("/api/repos", { signal });
}

export function getRepo(id: string, signal?: AbortSignal): Promise<Repo> {
  return request<Repo>(`/api/repos/${encodeURIComponent(id)}`, { signal });
}

export function createRepo(url: string): Promise<Repo> {
  return request<Repo>("/api/repos", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ url }),
  });
}

export function deleteRepo(id: string): Promise<void> {
  return request<void>(`/api/repos/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function repoEventsUrl(id: string): string {
  return `${API_URL}/api/repos/${encodeURIComponent(id)}/events`;
}

export type FileSnippet = {
  path: string;
  language: string;
  start_line: number;
  end_line: number;
  total_lines: number;
  lines: string[];
  github_url: string | null;
};

export function getFile(
  id: string,
  path: string,
  start: number,
  end: number,
  signal?: AbortSignal,
): Promise<FileSnippet> {
  const q = new URLSearchParams({ path, start: String(start), end: String(end) });
  return request<FileSnippet>(`/api/repos/${encodeURIComponent(id)}/file?${q}`, { signal });
}

export type ThreadMessage = {
  role: "user" | "assistant";
  content: string;
  citations: import("@/lib/chat").Citation[];
  rejected_citations: import("@/lib/chat").RejectedCitation[];
};

export function getThread(
  id: string,
  threadId: string,
  signal?: AbortSignal,
): Promise<{ thread_id: string; messages: ThreadMessage[] }> {
  return request(`/api/repos/${encodeURIComponent(id)}/threads/${encodeURIComponent(threadId)}`, {
    signal,
  });
}

export async function transcribe(audio: Blob): Promise<string> {
  const form = new FormData();
  const ext = audio.type.includes("ogg") ? "ogg" : audio.type.includes("mp4") ? "m4a" : "webm";
  form.append("audio", audio, `question.${ext}`);
  const { text } = await request<{ text: string }>("/api/transcribe", { method: "POST", body: form });
  return text;
}
