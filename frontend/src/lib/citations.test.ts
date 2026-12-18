import { describe, expect, it } from "vitest";

import type { Citation } from "./chat";
import { citationLabel, linkifyCitations, resolveCitation } from "./citations";

const link = (marker: string, label: string) => `[${label}](cite:${encodeURIComponent(marker)})`;

describe("linkifyCitations", () => {
  it("turns markers into cite: links with short labels", () => {
    expect(linkifyCitations("It checks [src/auth/verify.py:L21-L22] and [a.ts:L7].")).toBe(
      `It checks ${link("[src/auth/verify.py:L21-L22]", "verify.py:21–22")} and ${link("[a.ts:L7]", "a.ts:7")}.`,
    );
  });

  it("leaves code spans and fenced blocks alone", () => {
    const md = "Use `[a.py:L1]` literally.\n\n```\nx = [b.py:L2]\n```\nBut cite [c.py:L3].";
    const out = linkifyCitations(md);
    expect(out).toContain("`[a.py:L1]`");
    expect(out).toContain("x = [b.py:L2]");
    expect(out).toContain(link("[c.py:L3]", "c.py:3"));
  });

  it("leaves an unfinished fence alone while text is still streaming", () => {
    expect(linkifyCitations("```py\nfoo [a.py:L1]")).toBe("```py\nfoo [a.py:L1]");
  });

  it("ignores ordinary links and bracketed text", () => {
    const md = "[docs](https://x.dev) [a.py:3] [not a citation]";
    expect(linkifyCitations(md)).toBe(md);
  });
});

describe("citationLabel", () => {
  it("uses the file name and a range", () => {
    expect(citationLabel("a/b/c.go", 4, 4)).toBe("c.go:4");
    expect(citationLabel("c.go", 4, 9)).toBe("c.go:4–9");
  });
});

describe("resolveCitation", () => {
  const verified: Citation = {
    marker: "[a.py:L1-L2]", path: "a.py", start_line: 1, end_line: 2,
    status: "adjusted", snippet: [], github_url: null,
  }; // prettier-ignore

  it("finds verified, rejected and not-yet-known markers", () => {
    const rejected = [{ marker: "[b.py:L9]", reason: "the agent did not read these lines" }];
    expect(resolveCitation("[a.py:L1-L2]", [verified], rejected)).toEqual({ kind: "adjusted", citation: verified });
    expect(resolveCitation("[b.py:L9]", [verified], rejected)).toEqual({
      kind: "rejected",
      reason: "the agent did not read these lines",
    });
    expect(resolveCitation("[c.py:L1]", [verified], rejected)).toEqual({ kind: "pending" });
  });
});
