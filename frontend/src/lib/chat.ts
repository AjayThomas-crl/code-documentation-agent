import { API_URL } from "@/lib/api";
import { readSSE } from "@/lib/sse";

export type Citation = {
  marker: string;
  path: string;
  start_line: number;
  end_line: number;
  status: "verified" | "adjusted";
  snippet: string[];
  github_url: string | null;
};

export type RejectedCitation = { marker: string; reason: string };

export type ChatEvent =
  | { type: "thread"; thread_id: string }
  | { type: "tool_start"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_end"; id: string; name: string; summary: string }
  | { type: "token"; text: string }
  | { type: "answer"; content: string; citations: Citation[]; rejected_citations: RejectedCitation[] }
  | { type: "error"; message: string };

const KNOWN = new Set(["thread", "tool_start", "tool_end", "token", "answer", "error"]);

/** Ask a question and yield the agent's events as they stream in. Never throws for HTTP errors. */
export async function* streamChat(
  repoId: string,
  message: string,
  threadId: string | null,
  signal: AbortSignal,
): AsyncGenerator<ChatEvent> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/repos/${encodeURIComponent(repoId)}/chat`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: JSON.stringify(threadId ? { message, thread_id: threadId } : { message }),
      signal,
    });
  } catch (err) {
    if (signal.aborted) throw err;
    yield { type: "error", message: `Can't reach the API at ${API_URL}.` };
    return;
  }
  if (!res.ok || !res.body) {
    let detail = `The request failed (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // keep the generic message
    }
    yield { type: "error", message: detail };
    return;
  }
  for await (const msg of readSSE(res.body)) {
    if (!KNOWN.has(msg.event)) continue;
    yield { type: msg.event, ...JSON.parse(msg.data) } as ChatEvent;
  }
}
