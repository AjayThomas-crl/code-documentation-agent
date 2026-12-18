import type { ChatEvent, Citation, RejectedCitation } from "@/lib/chat";

export type ToolStep = {
  id: string;
  name: string;
  args: Record<string, unknown>;
  summary: string | null; // null while running
};

export type UserMessage = { id: string; role: "user"; content: string };

export type AssistantMessage = {
  id: string;
  role: "assistant";
  status: "streaming" | "done" | "stopped" | "error";
  /** Text streamed so far in the current model round. */
  draft: string;
  /** The final answer, once it arrives. */
  content: string | null;
  steps: ToolStep[];
  citations: Citation[];
  rejected: RejectedCitation[];
  error: string | null;
};

export type Message = UserMessage | AssistantMessage;

export type ChatState = { threadId: string | null; messages: Message[]; busy: boolean };

export type ChatAction =
  | { type: "send"; userId: string; assistantId: string; text: string }
  | { type: "event"; event: ChatEvent }
  | { type: "stop" }
  | { type: "load"; threadId: string; messages: Message[] }
  | { type: "reset" };

export const initialChatState: ChatState = { threadId: null, messages: [], busy: false };

export function newAssistantMessage(id: string): AssistantMessage {
  return {
    id, role: "assistant", status: "streaming", draft: "", content: null,
    steps: [], citations: [], rejected: [], error: null,
  }; // prettier-ignore
}

function updateLastAssistant(state: ChatState, update: (m: AssistantMessage) => AssistantMessage): ChatState {
  const i = state.messages.length - 1;
  const last = state.messages[i];
  if (!last || last.role !== "assistant") return state;
  const messages = state.messages.slice();
  messages[i] = update(last);
  return { ...state, messages };
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "send":
      return {
        ...state,
        busy: true,
        messages: [
          ...state.messages,
          { id: action.userId, role: "user", content: action.text },
          newAssistantMessage(action.assistantId),
        ],
      };
    case "load":
      return { threadId: action.threadId, messages: action.messages, busy: false };
    case "reset":
      return initialChatState;
    case "stop":
      return {
        ...updateLastAssistant(state, (m) =>
          m.status === "streaming" ? { ...m, status: "stopped", content: m.draft || null } : m,
        ),
        busy: false,
      };
    case "event":
      return applyEvent(state, action.event);
  }
}

function applyEvent(state: ChatState, event: ChatEvent): ChatState {
  switch (event.type) {
    case "thread":
      return { ...state, threadId: event.thread_id };
    case "token":
      return updateLastAssistant(state, (m) => ({ ...m, draft: m.draft + event.text }));
    case "tool_start":
      // Text the model wrote before deciding to call tools is a preamble, not the answer.
      return updateLastAssistant(state, (m) => ({
        ...m,
        draft: "",
        steps: [...m.steps, { id: event.id, name: event.name, args: event.args, summary: null }],
      }));
    case "tool_end":
      return updateLastAssistant(state, (m) => ({
        ...m,
        steps: m.steps.map((s) => (s.id === event.id ? { ...s, summary: event.summary } : s)),
      }));
    case "answer":
      return {
        ...updateLastAssistant(state, (m) => ({
          ...m,
          status: "done",
          draft: "",
          content: event.content,
          citations: event.citations,
          rejected: event.rejected_citations,
        })),
        busy: false,
      };
    case "error":
      return {
        ...updateLastAssistant(state, (m) => ({ ...m, status: "error", error: event.message })),
        busy: false,
      };
  }
}

/** A short description of a tool call, in user terms. */
export function describeStep(step: Pick<ToolStep, "name" | "args">): string {
  const a = step.args;
  const str = (v: unknown) => (typeof v === "string" ? v : "");
  switch (step.name) {
    case "search_code":
      return `Searched the code for “${str(a.query)}”`;
    case "read_file": {
      const path = str(a.path);
      const start = typeof a.start_line === "number" ? a.start_line : null;
      const end = typeof a.end_line === "number" ? a.end_line : null;
      if (start && end) return `Read ${path}, lines ${start}–${end}`;
      if (start && start > 1) return `Read ${path} from line ${start}`;
      return `Read ${path}`;
    }
    case "grep":
      return `Searched for the text “${str(a.pattern)}”${a.path_glob ? ` in ${str(a.path_glob)}` : ""}`;
    case "list_files":
      return a.path_glob ? `Listed files in ${str(a.path_glob)}` : "Listed the repository’s files";
    default:
      return `Used ${step.name}`;
  }
}
