import type { Citation, RejectedCitation } from "@/lib/chat";

/** Same pattern as the backend (backend/app/agent/citations.py): [path:L12-L30] or [path:L7]. */
const CITATION_RE = /\[([^[\]\s:]+):L(\d+)(?:-L?(\d+))?\]/g;

export const CITE_PROTOCOL = "cite:";

/** "src/app/main.py:12-30" shortened to "main.py:12–30" for a chip label. */
export function citationLabel(path: string, start: number, end: number): string {
  const name = path.split("/").pop() || path;
  return `${name}:${start}${end !== start ? `–${end}` : ""}`;
}

/**
 * Turn citation markers into Markdown links with a private `cite:` URL, so the Markdown renderer
 * can draw them as chips. Code spans and fenced blocks are left alone.
 */
export function linkifyCitations(markdown: string): string {
  // Odd-indexed parts are code (fenced blocks or inline code spans).
  const parts = markdown.split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g);
  return parts
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part.replace(CITATION_RE, (marker, path: string, s: string, e?: string) => {
            const start = Number(s);
            const end = e ? Number(e) : start;
            const label = citationLabel(path, Math.min(start, end), Math.max(start, end));
            return `[${label}](${CITE_PROTOCOL}${encodeURIComponent(marker)})`;
          }),
    )
    .join("");
}

export type ResolvedCitation =
  | { kind: "verified" | "adjusted"; citation: Citation }
  | { kind: "rejected"; reason: string }
  | { kind: "pending" };

export function resolveCitation(
  marker: string,
  citations: Citation[],
  rejected: RejectedCitation[],
): ResolvedCitation {
  const found = citations.find((c) => c.marker === marker);
  if (found) return { kind: found.status, citation: found };
  const bad = rejected.find((r) => r.marker === marker);
  if (bad) return { kind: "rejected", reason: bad.reason };
  return { kind: "pending" };
}
