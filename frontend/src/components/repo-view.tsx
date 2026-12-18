"use client";

import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { use } from "react";

import { IndexingProgress } from "@/components/indexing-progress";
import { RepoWorkspace } from "@/components/repo-workspace";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useRepo } from "@/hooks/use-repo";
import type { Repo } from "@/lib/api";
import { describeSkipped } from "@/lib/progress";
import { cn } from "@/lib/utils";

export function RepoView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [state, reload] = useRepo(id);

  if (state.kind === "loading") return <RepoViewSkeleton />;

  if (state.kind === "not-found") {
    return (
      <Shell>
        <h1 className="text-2xl font-semibold tracking-tight">This repository isn&apos;t indexed</h1>
        <p className="text-muted-foreground">It may have been removed. Index it again from the start page.</p>
      </Shell>
    );
  }

  if (state.kind === "error") {
    return (
      <Shell>
        <h1 className="text-2xl font-semibold tracking-tight">Couldn&apos;t load this repository</h1>
        <p role="alert" className="text-destructive">
          {state.message}
        </p>
        <Button variant="outline" onClick={reload}>
          Try again
        </Button>
      </Shell>
    );
  }

  const { repo, lastStage } = state;
  if (repo.status === "ready") {
    return (
      <Shell wide>
        <div className="max-w-3xl space-y-2">
          <RepoHeader repo={repo} />
          <ReadySummary repo={repo} />
        </div>
        <RepoWorkspace repo={repo} />
      </Shell>
    );
  }
  return (
    <Shell>
      <RepoHeader repo={repo} />
      <IndexingProgress repo={repo} lastStage={lastStage} onRetried={reload} />
    </Shell>
  );
}

function Shell({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <main
      className={cn(
        "mx-auto w-full flex-1 space-y-8 px-4 pt-10 sm:px-6",
        wide ? "max-w-6xl" : "max-w-3xl pb-10",
      )}
    >
      <Link
        href="/"
        className="inline-flex items-center gap-1.5 rounded-sm text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40"
      >
        <ArrowLeft className="size-4" /> All repositories
      </Link>
      {children}
    </main>
  );
}

function RepoHeader({ repo }: { repo: Repo }) {
  const commitUrl = repo.commit_sha
    ? `https://github.com/${repo.owner}/${repo.name}/commit/${repo.commit_sha}`
    : null;
  return (
    <header className="space-y-2">
      <h1 className="break-all font-mono text-2xl font-semibold tracking-tight sm:text-3xl">
        {repo.owner}/{repo.name}
      </h1>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
        <span>{repo.ref ? <>Branch <span className="font-mono">{repo.ref}</span></> : "Default branch"}</span>
        {commitUrl && (
          <a href={commitUrl} target="_blank" rel="noreferrer" className="underline-offset-4 hover:text-foreground hover:underline">
            Commit <span className="font-mono">{repo.commit_sha!.slice(0, 7)}</span>
          </a>
        )}
        <a
          href={repo.html_url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
        >
          Open on GitHub <ExternalLink className="size-3.5" />
        </a>
      </p>
    </header>
  );
}

function ReadySummary({ repo }: { repo: Repo }) {
  const skipped = describeSkipped(repo.skipped);
  return (
    <p className="text-sm text-muted-foreground">
      Indexed {repo.file_count.toLocaleString()} files into {repo.chunk_count.toLocaleString()} searchable
      pieces. {skipped}
    </p>
  );
}

export function RepoViewSkeleton() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 space-y-8 px-4 py-10 sm:px-6" aria-busy>
      <Skeleton className="h-5 w-32" />
      <div className="space-y-2">
        <Skeleton className="h-9 w-72" />
        <Skeleton className="h-4 w-56" />
      </div>
      <div className="space-y-2">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-12 w-full" />
        ))}
      </div>
    </main>
  );
}
