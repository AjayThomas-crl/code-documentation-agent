"use client";

import { ExternalLink, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ThemedToken } from "shiki";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { type FileSnippet, getFile } from "@/lib/api";
import { cn } from "@/lib/utils";

export type CodeTarget = { path: string; start: number; end: number };

const CONTEXT_LINES = 12;

// tree-sitter language names that Shiki spells differently.
const SHIKI_LANG: Record<string, string> = { make: "makefile", text: "text", rst: "rst" };

async function highlight(code: string, language: string): Promise<ThemedToken[][] | null> {
  try {
    const shiki = await import("shiki");
    const name = SHIKI_LANG[language] ?? language;
    const lang = name in shiki.bundledLanguages ? name : "text";
    const { tokens } = await shiki.codeToTokens(code, { lang: lang as "text", theme: "github-light" });
    return tokens;
  } catch {
    return null; // plain text is fine
  }
}

type Loaded = { snippet: FileSnippet; tokens: ThemedToken[][] | null; whole: boolean };

export function CodeViewer({
  repoId,
  target,
  onClose,
}: {
  repoId: string;
  target: CodeTarget;
  onClose?: () => void;
}) {
  const [whole, setWhole] = useState(false);
  const [state, setState] = useState<{ key: string; loaded?: Loaded; error?: string } | null>(null);
  const key = `${target.path}:${target.start}-${target.end}:${whole}`;
  const firstHit = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    const start = whole ? 1 : Math.max(1, target.start - CONTEXT_LINES);
    const end = whole ? 100_000 : target.end + CONTEXT_LINES;
    getFile(repoId, target.path, start, end, controller.signal)
      .then(async (snippet) => {
        const tokens = await highlight(snippet.lines.join("\n"), snippet.language);
        if (!controller.signal.aborted) setState({ key, loaded: { snippet, tokens, whole } });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ key, error: err instanceof Error ? err.message : "Couldn't load the file." });
      });
    return () => controller.abort();
  }, [repoId, target.path, target.start, target.end, whole, key]);

  const current = state?.key === key ? state : null;

  useEffect(() => {
    firstHit.current?.scrollIntoView({ block: "center" });
  }, [current?.loaded]);

  return (
    <section aria-label="Cited code" className="flex h-full min-h-0 flex-col rounded-xl border border-border bg-card">
      <header className="flex items-start gap-3 border-b border-border px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-mono text-sm font-medium" title={target.path}>
            {target.path}
          </h2>
          <p className="text-sm text-muted-foreground">
            {target.start === target.end ? `Line ${target.start}` : `Lines ${target.start}–${target.end}`}
            {current?.loaded && ` of ${current.loaded.snippet.total_lines}`}
          </p>
        </div>
        {current?.loaded?.snippet.github_url && (
          <a
            href={githubUrlFor(current.loaded.snippet.github_url, target)}
            target="_blank"
            rel="noreferrer"
            className="mt-0.5 inline-flex shrink-0 items-center gap-1 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
          >
            GitHub <ExternalLink className="size-3.5" />
          </a>
        )}
        {onClose && (
          <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close code view">
            <X />
          </Button>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-auto py-2 font-mono text-[0.8rem] leading-6">
        {!current && (
          <div className="space-y-2 px-4 py-2" aria-busy>
            {[80, 65, 90, 50, 70].map((w, i) => (
              <Skeleton key={i} className="h-4" style={{ width: `${w}%` }} />
            ))}
          </div>
        )}
        {current?.error && (
          <p role="alert" className="px-4 py-2 font-sans text-sm text-destructive">
            {current.error}
          </p>
        )}
        {current?.loaded && (
          <Lines loaded={current.loaded} target={target} firstHit={firstHit} />
        )}
      </div>

      {current?.loaded && !current.loaded.whole && current.loaded.snippet.total_lines > current.loaded.snippet.lines.length && (
        <footer className="border-t border-border px-4 py-2">
          <Button variant="ghost" size="sm" onClick={() => setWhole(true)}>
            Show the whole file
          </Button>
        </footer>
      )}
    </section>
  );
}

function Lines({
  loaded,
  target,
  firstHit,
}: {
  loaded: Loaded;
  target: CodeTarget;
  firstHit: React.RefObject<HTMLDivElement | null>;
}) {
  const { snippet, tokens } = loaded;
  return (
    <div className="min-w-fit">
      {snippet.lines.map((line, i) => {
        const n = snippet.start_line + i;
        const hit = n >= target.start && n <= target.end;
        return (
          <div
            key={n}
            ref={n === target.start ? firstHit : undefined}
            className={cn("flex pr-4", hit && "bg-highlight")}
            data-cited={hit || undefined}
          >
            <span
              aria-hidden
              className={cn(
                "w-14 shrink-0 select-none pr-4 text-right tabular-nums",
                hit ? "text-highlight-foreground" : "text-muted-foreground/70",
              )}
            >
              {n}
            </span>
            <code className="whitespace-pre">
              {tokens?.[i]
                ? tokens[i].map((t, j) => (
                    <span key={j} style={{ color: t.color }}>
                      {t.content}
                    </span>
                  ))
                : line || " "}
            </code>
          </div>
        );
      })}
    </div>
  );
}

/** The snippet's GitHub link covers the fetched context; point it at the cited lines instead. */
function githubUrlFor(url: string, target: CodeTarget): string {
  const base = url.split("#")[0];
  return `${base}#L${target.start}${target.end !== target.start ? `-L${target.end}` : ""}`;
}
