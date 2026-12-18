"use client";

import Markdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

import type { CodeTarget } from "@/components/code-viewer";
import type { Citation, RejectedCitation } from "@/lib/chat";
import { CITE_PROTOCOL, linkifyCitations, resolveCitation } from "@/lib/citations";
import { cn } from "@/lib/utils";

type Props = {
  text: string;
  citations: Citation[];
  rejected: RejectedCitation[];
  active: CodeTarget | null;
  onOpen: (target: CodeTarget) => void;
};

export function MarkdownAnswer({ text, citations, rejected, active, onOpen }: Props) {
  return (
    <div className="answer">
      <Markdown
        remarkPlugins={[remarkGfm]}
        // Allow our private cite: links; everything else goes through the safe default.
        urlTransform={(url) => (url.startsWith(CITE_PROTOCOL) ? url : defaultUrlTransform(url))}
        components={{
          a({ href, children }) {
            if (href?.startsWith(CITE_PROTOCOL)) {
              const marker = decodeURIComponent(href.slice(CITE_PROTOCOL.length));
              return (
                <CitationChip
                  marker={marker}
                  label={String(children)}
                  citations={citations}
                  rejected={rejected}
                  active={active}
                  onOpen={onOpen}
                />
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
        }}
      >
        {linkifyCitations(text)}
      </Markdown>
    </div>
  );
}

function CitationChip({
  marker,
  label,
  citations,
  rejected,
  active,
  onOpen,
}: {
  marker: string;
  label: string;
  citations: Citation[];
  rejected: RejectedCitation[];
  active: CodeTarget | null;
  onOpen: (target: CodeTarget) => void;
}) {
  const resolved = resolveCitation(marker, citations, rejected);
  const chip = "mx-0.5 inline-flex items-baseline rounded-md border px-1.5 font-mono text-[0.8em] leading-normal";

  if (resolved.kind === "rejected") {
    return (
      <span
        className={cn(chip, "border-dashed border-border text-muted-foreground line-through")}
        title={`Not verified: ${resolved.reason}`}
      >
        {label}
        <span className="sr-only"> (not verified: {resolved.reason})</span>
      </span>
    );
  }
  if (resolved.kind === "pending") {
    return <span className={cn(chip, "border-border text-muted-foreground")}>{label}</span>;
  }

  const c = resolved.citation;
  const isActive =
    active?.path === c.path && active.start === c.start_line && active.end === c.end_line;
  const lines = c.start_line === c.end_line ? `line ${c.start_line}` : `lines ${c.start_line}–${c.end_line}`;
  return (
    <button
      type="button"
      data-chip
      onClick={() => onOpen({ path: c.path, start: c.start_line, end: c.end_line })}
      aria-pressed={isActive}
      title={
        resolved.kind === "adjusted"
          ? `${c.path}, ${lines} (narrowed to the lines the assistant read)`
          : `${c.path}, ${lines}`
      }
      className={cn(
        chip,
        // A wash of the same yellow the cited lines get in the code viewer, so a reference reads
        // as "a link to highlighted code" rather than as inline code.
        "cursor-pointer border-highlight-foreground/15 bg-highlight/40 text-foreground underline decoration-highlight-foreground/30 underline-offset-2 outline-none hover:bg-highlight focus-visible:ring-3 focus-visible:ring-ring/40",
        isActive && "border-highlight-foreground/30 bg-highlight",
      )}
    >
      {label}
    </button>
  );
}
