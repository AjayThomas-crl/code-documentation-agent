import { describe, expect, it } from "vitest";

import { readSSE, SSEParser } from "./sse";

describe("SSEParser", () => {
  it("parses events split across chunks", () => {
    const p = new SSEParser();
    expect(p.feed('event: token\ndata: {"te')).toEqual([]);
    expect(p.feed('xt":"hi"}\n\nevent: answer\ndata: {}\n')).toEqual([
      { event: "token", data: '{"text":"hi"}' },
    ]);
    expect(p.feed("\n")).toEqual([{ event: "answer", data: "{}" }]);
  });

  it("handles CRLF, multi-line data, ids, comments and default event names", () => {
    const p = new SSEParser();
    const out = p.feed(": keepalive\r\n\r\nid: 7\r\ndata: line one\r\ndata:line two\r\n\r\n");
    expect(out).toEqual([{ event: "message", data: "line one\nline two", id: "7" }]);
  });

  it("skips blocks without data", () => {
    expect(new SSEParser().feed("event: ping\n\n")).toEqual([]);
  });
});

describe("readSSE", () => {
  it("decodes a byte stream, including multi-byte characters split between chunks", async () => {
    const bytes = new TextEncoder().encode('event: token\ndata: {"text":"héllo ✓"}\n\nevent: done\ndata: 1');
    const cut = bytes.indexOf(0xc3) + 1; // split inside "é"
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, cut));
        c.enqueue(bytes.slice(cut));
        c.close();
      },
    });

    const events = [];
    for await (const e of readSSE(stream)) events.push(e);

    expect(events).toEqual([
      { event: "token", data: '{"text":"héllo ✓"}' },
      { event: "done", data: "1" }, // final message without a trailing blank line
    ]);
  });
});
