"use client";

import { Check, X } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { createRepo, type Repo } from "@/lib/api";
import { describeSkipped, percent, type StageStatus, STAGES, type StepState, stepState } from "@/lib/progress";
import { cn } from "@/lib/utils";

type Props = {
  repo: Repo;
  lastStage: StageStatus | null;
  onRetried: () => void;
};

export function IndexingProgress({ repo, lastStage, onRetried }: Props) {
  return (
    <div className="space-y-6">
      {repo.status === "queued" && (
        <p className="text-muted-foreground">
          Waiting for another repository to finish indexing. This starts automatically.
        </p>
      )}

      <ol className="space-y-1" aria-label="Indexing steps">
        {STAGES.map((stage, i) => {
          const state = stepState(stage.status, repo.status, lastStage);
          return (
            <li
              key={stage.status}
              aria-current={state === "active" ? "step" : undefined}
              className={cn(
                "grid grid-cols-[1.75rem_1fr] gap-x-3 rounded-lg px-3 py-3 transition-colors duration-500 motion-reduce:transition-none",
                state === "active" && "bg-highlight text-highlight-foreground",
              )}
            >
              <StepMarker n={i + 1} state={state} />
              <div className="min-w-0 space-y-2">
                <p className={cn("font-medium leading-7", state === "pending" && "text-muted-foreground")}>
                  {stage.label}
                </p>
                <StepDetail stage={stage.status} state={state} repo={repo} />
              </div>
            </li>
          );
        })}
      </ol>

      {repo.status === "failed" && <FailedNotice repo={repo} onRetried={onRetried} />}
    </div>
  );
}

function StepMarker({ n, state }: { n: number; state: StepState }) {
  const base = "flex size-7 items-center justify-center rounded-full text-sm font-semibold tabular-nums";
  if (state === "done") {
    return (
      <span className={cn(base, "bg-success text-white")} aria-label="Done">
        <Check className="size-4" />
      </span>
    );
  }
  if (state === "failed") {
    return (
      <span className={cn(base, "bg-destructive text-white")} aria-label="Failed">
        <X className="size-4" />
      </span>
    );
  }
  return (
    <span
      className={cn(
        base,
        state === "active" ? "bg-foreground text-background" : "border border-border text-muted-foreground",
      )}
    >
      {n}
    </span>
  );
}

function StepDetail({ stage, state, repo }: { stage: StageStatus; state: StepState; repo: Repo }) {
  if (state === "active") {
    const pct = percent(repo);
    const counts = stage === "chunking" || stage === "embedding";
    return (
      <div className="space-y-2">
        <p className="text-sm">{repo.message}</p>
        {counts && pct !== null && (
          <div className="flex items-center gap-3">
            <Progress value={pct} aria-label={`${stage} progress`} className="flex-1 [&_[data-slot=progress-track]]:h-1.5 [&_[data-slot=progress-track]]:bg-foreground/10 [&_[data-slot=progress-indicator]]:bg-foreground" />
            <span className="shrink-0 text-sm tabular-nums">
              {repo.processed.toLocaleString()} of {repo.total.toLocaleString()}{" "}
              {stage === "chunking" ? "files" : "pieces"}
            </span>
          </div>
        )}
      </div>
    );
  }
  if (state !== "done") return null;

  let text: string | null = null;
  if (stage === "cloning" && repo.commit_sha) text = `Commit ${repo.commit_sha.slice(0, 7)}`;
  if (stage === "scanning" && repo.file_count) {
    text = [`${repo.file_count.toLocaleString()} files to index.`, describeSkipped(repo.skipped)]
      .filter(Boolean)
      .join(" ");
  }
  if (stage === "chunking" && repo.chunk_count) text = `${repo.chunk_count.toLocaleString()} pieces`;
  return text ? <p className="text-sm text-muted-foreground">{text}</p> : null;
}

function FailedNotice({ repo, onRetried }: { repo: Repo; onRetried: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function retry() {
    setBusy(true);
    setError(null);
    try {
      await createRepo(repo.url);
      onRetried();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't restart indexing.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div role="alert" className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4">
      <p className="font-medium text-destructive">Indexing stopped</p>
      <p className="text-sm">{repo.error ?? "Something went wrong while indexing."}</p>
      {error && <p className="text-sm text-destructive">{error}</p>}
      <Button onClick={retry} disabled={busy} variant="outline">
        {busy ? "Starting…" : "Try again"}
      </Button>
    </div>
  );
}
