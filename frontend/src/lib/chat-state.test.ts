import { describe, expect, it } from "vitest";

import type { ChatEvent, Citation } from "./chat";
import { type AssistantMessage, chatReducer, type ChatState, describeStep, initialChatState } from "./chat-state";

const citation: Citation = {
  marker: "[a.py:L1-L2]",
  path: "a.py",
  start_line: 1,
  end_line: 2,
  status: "verified",
  snippet: ["x", "y"],
  github_url: null,
};

function run(events: ChatEvent[], state: ChatState = initialChatState): ChatState {
  let s = chatReducer(state, { type: "send", userId: "u1", assistantId: "a1", text: "How?" });
  for (const event of events) s = chatReducer(s, { type: "event", event });
  return s;
}

const assistant = (s: ChatState) => s.messages.at(-1) as AssistantMessage;

describe("chatReducer", () => {
  it("adds the question and a streaming reply", () => {
    const s = run([]);
    expect(s.busy).toBe(true);
    expect(s.messages.map((m) => m.role)).toEqual(["user", "assistant"]);
    expect(assistant(s).status).toBe("streaming");
  });

  it("follows a full answer: thread, tools, tokens, answer", () => {
    const s = run([
      { type: "thread", thread_id: "t1" },
      { type: "token", text: "Let me look. " },
      { type: "tool_start", id: "c1", name: "search_code", args: { query: "x" } },
      { type: "tool_end", id: "c1", name: "search_code", summary: "6 code sections" },
      { type: "token", text: "It " },
      { type: "token", text: "works [a.py:L1-L2]." },
      { type: "answer", content: "It works [a.py:L1-L2].", citations: [citation], rejected_citations: [] },
    ]);

    expect(s.threadId).toBe("t1");
    expect(s.busy).toBe(false);
    const m = assistant(s);
    expect(m.status).toBe("done");
    expect(m.content).toBe("It works [a.py:L1-L2].");
    expect(m.draft).toBe("");
    expect(m.steps).toEqual([{ id: "c1", name: "search_code", args: { query: "x" }, summary: "6 code sections" }]);
    expect(m.citations).toEqual([citation]);
  });

  it("drops preamble text when the model decides to call a tool", () => {
    const s = run([
      { type: "token", text: "I'll search first." },
      { type: "tool_start", id: "c1", name: "grep", args: { pattern: "x" } },
    ]);
    expect(assistant(s).draft).toBe("");
  });

  it("keeps partial text when stopped", () => {
    let s = run([{ type: "token", text: "Partial" }]);
    s = chatReducer(s, { type: "stop" });
    expect(s.busy).toBe(false);
    expect(assistant(s)).toMatchObject({ status: "stopped", content: "Partial" });
  });

  it("records errors", () => {
    const s = run([{ type: "error", message: "boom" }]);
    expect(s.busy).toBe(false);
    expect(assistant(s)).toMatchObject({ status: "error", error: "boom" });
  });

  it("loads and resets conversations", () => {
    const loaded = chatReducer(run([]), {
      type: "load",
      threadId: "t9",
      messages: [{ id: "h0", role: "user", content: "hi" }],
    });
    expect(loaded).toEqual({ threadId: "t9", messages: [{ id: "h0", role: "user", content: "hi" }], busy: false });
    expect(chatReducer(loaded, { type: "reset" })).toEqual(initialChatState);
  });

  it("ignores events when there is no reply in progress", () => {
    const s = chatReducer(initialChatState, { type: "event", event: { type: "token", text: "x" } });
    expect(s).toEqual(initialChatState);
  });
});

describe("describeStep", () => {
  it("describes tool calls in plain words", () => {
    expect(describeStep({ name: "search_code", args: { query: "auth flow" } })).toBe(
      "Searched the code for “auth flow”",
    );
    expect(describeStep({ name: "read_file", args: { path: "a.py", start_line: 3, end_line: 9 } })).toBe(
      "Read a.py, lines 3–9",
    );
    expect(describeStep({ name: "read_file", args: { path: "a.py" } })).toBe("Read a.py");
    expect(describeStep({ name: "grep", args: { pattern: "TODO", path_glob: "*.ts" } })).toBe(
      "Searched for the text “TODO” in *.ts",
    );
    expect(describeStep({ name: "list_files", args: {} })).toBe("Listed the repository’s files");
  });
});
