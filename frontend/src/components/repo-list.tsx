"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DeleteRepoButton } from "@/components/delete-repo-button";
import { Skeleton } from "@/components/ui/skeleton";
import { listRepos, type Repo } from "@/lib/api";
import { isActive, statusLabel, timeAgo } from "@/lib/progress";
import { cn } from "@/lib/utils";

const POLL_MS = 2500;

export function RepoList() {
  const [repos, setRepos] = useState<Repo[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Bumping the version refetches the list (after a delete, or while something is indexing).
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    listRepos(controller.signal).then(
      (list) => {
        setRepos(list);
        setError(null);
      },
      (err: unknown) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Couldn't load repositories.");
      },
    );
    return () => controller.abort();
  }, [version]);

  // Keep rows for repos that are still indexing up to date.
  const anyActive = repos?.some((r) => isActive(r.status)) ?? false;
  useEffect(() => {
    if (!anyActive) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [anyActive, refresh]);

  return (
    <section aria-labelledby="repos-heading" className="space-y-3">
      <h2 id="repos-heading" className="text-lg font-semibold tracking-tight">
        Indexed repositories
      </h2>

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {repos === null && !error && (
        <div className="space-y-2" aria-hidden>
          <Skeleton className="h-11 w-full" />
          <Skeleton className="h-11 w-full" />
        </div>
      )}

      {repos?.length === 0 && (
        <p className="text-muted-foreground">
          Nothing indexed yet. Index a repository above to start asking questions about it.
        </p>
      )}

      {repos && repos.length > 0 && (
        <ul className="divide-y divide-border border-y border-border">
          {repos.map((repo) => (
            <li key={repo.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
              <Link
                href={`/repos/${repo.id}`}
                className="rounded-sm font-mono font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/40"
              >
                {repo.owner}/{repo.name}
                {repo.ref && <span className="text-muted-foreground">@{repo.ref}</span>}
              </Link>
              <RepoSummary repo={repo} />
              <span className="ml-auto text-sm text-muted-foreground">
                <time dateTime={repo.updated_at}>{timeAgo(repo.updated_at)}</time>
              </span>
              <DeleteRepoButton repo={repo} onDeleted={refresh} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RepoSummary({ repo }: { repo: Repo }) {
  if (repo.status === "ready") {
    return (
      <span className="text-sm text-muted-foreground">
        {repo.file_count.toLocaleString()} files, {repo.chunk_count.toLocaleString()} pieces
      </span>
    );
  }
  return (
    <span
      className={cn(
        "rounded px-1.5 py-0.5 text-sm",
        repo.status === "failed" ? "text-destructive" : "bg-highlight text-highlight-foreground",
      )}
    >
      {statusLabel(repo)}
    </span>
  );
}
