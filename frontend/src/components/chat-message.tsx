"use client";

import { FileText, FolderTree, Loader2, Search, TextSearch } from "lucide-react";

import type { CodeTarget } from "@/components/code-viewer";
import { MarkdownAnswer } from "@/components/markdown-answer";
import { type AssistantMessage, describeStep, type Message, type ToolStep } from "@/lib/chat-state";

type Props = { message: Message; active: CodeTarget | null; onOpen: (t: CodeTarget) => void };

export function ChatMessage({ message, active, onOpen }: Props) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-2xl rounded-br-md bg-secondary px-4 py-2.5 whitespace-pre-wrap">
          {message.content}
        </p>
      </div>
    );
  }
  return <AssistantReply message={message} active={active} onOpen={onOpen} />;
}

function AssistantReply({
  message: m,
  active,
  onOpen,
}: {
  message: AssistantMessage;
  active: CodeTarget | null;
  onOpen: (t: CodeTarget) => void;
}) {
  const text = m.content ?? m.draft;
  const working = m.status === "streaming";
  return (
    <div className="space-y-3" aria-busy={working}>
      {m.steps.length > 0 && <Steps steps={m.steps} />}

      {working && !text && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin motion-reduce:animate-none" />
          {m.steps.length === 0 ? "Looking at the code…" : "Working on the answer…"}
        </p>
      )}

      {text && (
        <MarkdownAnswer
          text={text}
          citations={m.citations}
          rejected={m.rejected}
          active={active}
          onOpen={onOpen}
        />
      )}

      {m.status === "done" && m.rejected.length > 0 && (
        <p className="text-sm text-muted-foreground">
          {m.rejected.length === 1
            ? "1 reference couldn't be checked against the code the assistant read, so it's struck through."
            : `${m.rejected.length} references couldn't be checked against the code the assistant read, so they're struck through.`}
        </p>
      )}
      {m.status === "stopped" && <p className="text-sm text-muted-foreground">Stopped.</p>}
      {m.status === "error" && (
        <p role="alert" className="text-sm text-destructive">
          {m.error}
        </p>
      )}
    </div>
  );
}

const STEP_ICONS: Record<string, typeof Search> = {
  search_code: Search,
  read_file: FileText,
  grep: TextSearch,
  list_files: FolderTree,
};

function Steps({ steps }: { steps: ToolStep[] }) {
  return (
    <ol className="space-y-1 border-l-2 border-border pl-3 text-sm text-muted-foreground" aria-label="What the assistant looked at">
      {steps.map((s) => {
        const Icon = STEP_ICONS[s.name] ?? Search;
        return (
          <li key={s.id} className="flex items-start gap-2">
            {s.summary === null ? (
              <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin motion-reduce:animate-none" aria-label="Running" />
            ) : (
              <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
            )}
            <span className="min-w-0 break-words">
              {describeStep(s)}
              {s.summary && <span className="text-muted-foreground/70">: {stepResult(s)}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Tool summaries are terse ("6 code sections", "### path (lines 1-140 of 228)"); tidy them. */
function stepResult(step: ToolStep): string {
  const s = step.summary ?? "";
  const read = s.match(/^### .+ \(lines (\d+)-(\d+) of (\d+)\)/);
  if (read) return `${Number(read[2]) - Number(read[1]) + 1} of ${read[3]} lines`;
  if (s.startsWith("No ") || s.startsWith("File not found") || s.startsWith("Invalid")) return s;
  const files = s.match(/^(\d+) files:/);
  if (files) return `${files[1]} files`;
  return s.replace(/^\(.*?\)\s*/, "");
}
