/**
 * Minimal server-sent events parser for streams read with fetch(). EventSource only supports
 * GET, and the chat endpoint is a POST, so the stream is parsed here instead.
 * Follows the SSE spec for the parts the API uses: event, data (multi-line), id, comments.
 */

export type SSEMessage = { event: string; data: string; id?: string };

export class SSEParser {
  private buffer = "";

  /** Feed a decoded chunk; returns the messages completed by it. */
  feed(chunk: string): SSEMessage[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const blocks = this.buffer.split("\n\n");
    this.buffer = blocks.pop() ?? "";
    const messages: SSEMessage[] = [];
    for (const block of blocks) {
      const message = parseBlock(block);
      if (message) messages.push(message);
    }
    return messages;
  }
}

function parseBlock(block: string): SSEMessage | null {
  let event = "message";
  let id: string | undefined;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue; // blank or comment (keepalive)
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    else if (field === "id") id = value;
  }
  if (data.length === 0) return null;
  return { event, data: data.join("\n"), ...(id !== undefined ? { id } : {}) };
}

export async function* readSSE(body: ReadableStream<Uint8Array>): AsyncGenerator<SSEMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      yield* parser.feed(decoder.decode(value, { stream: true })); // stream: keeps split UTF-8 intact
    }
    yield* parser.feed(decoder.decode() + "\n\n"); // flush a final message without a blank line
  } finally {
    reader.releaseLock();
  }
}
