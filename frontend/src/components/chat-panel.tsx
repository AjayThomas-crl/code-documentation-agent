"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef } from "react";

import { ChatMessage } from "@/components/chat-message";
import type { CodeTarget } from "@/components/code-viewer";
import { Composer } from "@/components/composer";
import { Button } from "@/components/ui/button";
import { getThread, type Repo } from "@/lib/api";
import { streamChat } from "@/lib/chat";
import { chatReducer, initialChatState, type Message, newAssistantMessage } from "@/lib/chat-state";

const STARTERS = [
  "What does this repository do, and how is the code organized?",
  "Where does execution start?",
  "How are errors handled?",
];

type Props = { repo: Repo; active: CodeTarget | null; onOpen: (t: CodeTarget) => void };

export function ChatPanel({ repo, active, onOpen }: Props) {
  const [state, dispatch] = useReducer(chatReducer, initialChatState);
  const controller = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const searchParams = useSearchParams();
  const threadParam = searchParams.get("thread");

  // Restore a conversation from ?thread= (on load, or when the user goes back/forward).
  useEffect(() => {
    if (!threadParam || threadParam === state.threadId) return;
    const abort = new AbortController();
    getThread(repo.id, threadParam, abort.signal).then(
      (thread) => {
        const messages: Message[] = thread.messages.map((m, i) =>
          m.role === "user"
            ? { id: `h${i}`, role: "user", content: m.content }
            : {
                ...newAssistantMessage(`h${i}`),
                status: "done",
                content: m.content,
                citations: m.citations,
                rejected: m.rejected_citations,
              },
        );
        dispatch({ type: "load", threadId: thread.thread_id, messages });
      },
      () => {
        if (!abort.signal.aborted) setThreadInUrl(null); // unknown thread: start fresh
      },
    );
    return () => abort.abort();
  }, [repo.id, threadParam, state.threadId]);

  // Keep the newest message in view while it streams, unless the user scrolled up to read.
  const last = state.messages.at(-1);
  const lastText = last?.role === "assistant" ? (last.content ?? last.draft) + last.steps.length : "";
  useEffect(() => {
    const nearBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 240;
    if (nearBottom) bottom.current?.scrollIntoView({ block: "end" });
  }, [state.messages.length, lastText]);

  const send = useCallback(
    async (text: string) => {
      if (state.busy) return;
      const abort = new AbortController();
      controller.current = abort;
      dispatch({ type: "send", userId: crypto.randomUUID(), assistantId: crypto.randomUUID(), text });
      requestAnimationFrame(() => bottom.current?.scrollIntoView({ block: "end" }));
      try {
        for await (const event of streamChat(repo.id, text, state.threadId, abort.signal)) {
          if (event.type === "thread") setThreadInUrl(event.thread_id);
          dispatch({ type: "event", event });
        }
      } catch {
        if (!abort.signal.aborted) {
          dispatch({ type: "event", event: { type: "error", message: "The connection was interrupted." } });
        }
      } finally {
        if (controller.current === abort) controller.current = null;
      }
    },
    [repo.id, state.busy, state.threadId],
  );

  const stop = useCallback(() => {
    controller.current?.abort();
    dispatch({ type: "stop" });
  }, []);

  const startOver = useCallback(() => {
    controller.current?.abort();
    dispatch({ type: "reset" });
    setThreadInUrl(null);
  }, []);

  useEffect(() => () => controller.current?.abort(), []);

  const slug = `${repo.owner}/${repo.name}`;
  return (
    <section aria-label="Chat" className="flex min-h-[60vh] flex-col">
      {state.messages.length === 0 ? (
        <div className="flex-1 space-y-4 pb-8">
          <h2 className="text-xl font-semibold tracking-tight">Ask anything about {slug}</h2>
          <ul className="flex flex-col items-start gap-2">
            {STARTERS.map((q) => (
              <li key={q}>
                <button
                  type="button"
                  onClick={() => send(q)}
                  className="rounded-lg border border-border bg-card px-3 py-2 text-left text-sm outline-none hover:bg-secondary focus-visible:ring-3 focus-visible:ring-ring/40"
                >
                  {q}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="flex-1 space-y-8 pb-8" aria-live="polite">
          {state.messages.map((m) => (
            <ChatMessage key={m.id} message={m} active={active} onOpen={onOpen} />
          ))}
        </div>
      )}
      <div ref={bottom} />

      <div className="sticky bottom-0 space-y-2 bg-background pt-2 pb-4">
        <Composer placeholder={`Ask about ${slug}`} busy={state.busy} onSend={send} onStop={stop} />
        <div className="flex items-center justify-between px-1 text-xs text-muted-foreground">
          <span>Answers cite the code they come from. Click a reference to see it.</span>
          {state.messages.length > 0 && (
            <Button variant="link" size="xs" onClick={startOver} className="h-auto px-0 text-xs text-muted-foreground">
              New conversation
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}

/** Keep the thread id in the URL so a reload restores the conversation. */
function setThreadInUrl(threadId: string | null) {
  const url = new URL(window.location.href);
  if (threadId) url.searchParams.set("thread", threadId);
  else url.searchParams.delete("thread");
  window.history.replaceState(null, "", url);
}
